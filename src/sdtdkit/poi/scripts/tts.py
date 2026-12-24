"""Reader/writer for 7 Days to Die prefab block data (.tts v17-19; v12-16, which a third of the game's parts still
are, read-only) and block id maps (.blocks.nim).

Layout follows Prefab.readBlockData / writeBlockData in Assembly-CSharp (v3.4):
  'tts\\0', uint32 version, int16 sx, sy, sz
  uint32 blocks[n]            offset = x + y*sx + z*sx*sy
  sbyte  density[n]
  uint16 damage[n]
  bitstream(textures set) + int64 per set bit
  bitstream(water set)    + uint16 mass per set bit   (WaterValue)
  tile entities, trigger data (opaque except for targeted edits)
"""
import struct
import numpy as np

TYPE_MASK = 0xFFFF
ROT_SHIFT, ROT_MASK = 16, 0x1F << 16
META3_MASK = 1 << 21
META1_SHIFT, META2_SHIFT = 22, 26
CHILD_MASK = 1 << 30
DECAL_MASK = 1 << 31


def read_nim(path):
    data = open(path, "rb").read()
    version, count = struct.unpack_from("<ii", data, 0)
    pos = 8
    mapping = {}
    for _ in range(count):
        (bid,) = struct.unpack_from("<i", data, pos)
        pos += 4
        length = 0
        shift = 0
        while True:
            b = data[pos]
            pos += 1
            length |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        mapping[bid] = data[pos:pos + length].decode("utf-8")
        pos += length
    assert pos <= len(data), (pos, len(data))     # the game reads `count` entries; some files keep a stale tail
    return version, mapping


# TileEntityComposite stores the block ID again, and TEFeatureCanvas stores the sign library and GUID.
CANVAS = 0xC873F08D  # GetStableHashCode("TEFeatureCanvas")


def encode_string(text):
    raw = text.encode("utf-8")
    n = len(raw)
    prefix = bytearray()
    while n >= 128:
        prefix.append((n & 127) | 128)
        n >>= 7
    return bytes(prefix) + bytes([n]) + raw


def write_nim(path, version, mapping):
    out = bytearray(struct.pack("<ii", version, len(mapping)))
    for bid, name in mapping.items():
        out += struct.pack("<i", bid) + encode_string(name)
    open(path, "wb").write(out)


class Prefab:
    def __init__(self, path):
        data = open(path, "rb").read()
        assert data[:4] == b"tts\0"
        (self.version,) = struct.unpack_from("<I", data, 4)
        assert 12 <= self.version <= 19, self.version      # 12-16: no water section; 12-17: read-only here
        self.sx, self.sy, self.sz = struct.unpack_from("<hhh", data, 8)
        n = self.n = self.sx * self.sy * self.sz
        pos = 14
        # index as [z, y, x]
        shape = (self.sz, self.sy, self.sx)
        self.blocks = np.frombuffer(data, "<u4", n, pos).reshape(shape).copy()
        if self.version < 18:
            # BlockValueV3.ConvertOldRawData: 15-bit type, rotation at 15, meta at 20, meta2 at 24.
            # Read-only use: such prefabs are never written back.
            old = self.blocks
            child = (old & CHILD_MASK) != 0
            new = (old & 0x7FFF) | (((old >> 15) & 0x1F) << 16) | (((old >> 20) & 0xF) << 22) | (((old >> 24) & 0xF) << 26)
            new = np.where(child, (old & 0x7FFF) | CHILD_MASK, new) | (old & DECAL_MASK)
            self.blocks = np.where(old == 0, 0, new).astype("<u4")
        pos += 4 * n
        self.density_offset = pos
        self.density = np.frombuffer(data, "i1", n, pos).reshape(shape).copy()
        pos += n
        self.damage = np.frombuffer(data, "<u2", n, pos).reshape(shape).copy()
        pos += 2 * n

        bits, pos = self._read_bits(data, pos, n)
        count = int(bits.sum())
        self.textures = np.zeros(n, "<i8")
        self.textures[bits] = np.frombuffer(data, "<i8", count, pos)
        self.textures = self.textures.reshape(shape)
        pos += 8 * count

        self.water = np.zeros(n, "<u2")
        if self.version >= 17:                          # older files keep water as blocks
            bits, pos = self._read_bits(data, pos, n)
            count = int(bits.sum())
            self.water[bits] = np.frombuffer(data, "<u2", count, pos)
            pos += 2 * count
        self.water = self.water.reshape(shape)

        self.tail = data[pos:]
        self.raw = data

    @staticmethod
    def _read_bits(data, pos, n):
        (length,) = struct.unpack_from("<i", data, pos)
        pos += 4
        raw = np.frombuffer(data, "u1", length, pos)
        bits = np.unpackbits(raw, bitorder="little")
        full = np.zeros(n, bool)
        m = min(n, bits.size)
        full[:m] = bits[:m].astype(bool)
        assert not bits[m:].any()
        return full, pos + length

    @staticmethod
    def _write_bits(flags):
        # SimpleBitStream.Write: full bytes, plus a last partial byte only when bits remain.
        raw = np.packbits(flags.astype("u1"), bitorder="little")
        return struct.pack("<i", raw.size) + raw.tobytes()

    def canvas_records(self):
        """Yield the position, record and feature offsets, and TEFeatureCanvas payload for each canvas."""
        if self.version < 19 or not self.tail:
            return
        marker = struct.pack("<BI", 1, CANVAS)
        pos = 2
        for _ in range(struct.unpack_from("<h", self.tail)[0]):
            start = pos
            length, kind = struct.unpack_from("<hB", self.tail, pos)
            pos += 3 + length
            if kind != 25:  # TileEntityComposite
                continue
            # Signs, decals and flags all save a single canvas feature after a variable-length owner.
            # Match the feature count, type and size instead of guessing from the block name.
            match = self.tail.find(marker, start + 3, pos)
            if match < 0:
                continue
            feature = match + 1
            if feature + 8 > pos or feature + 4 + struct.unpack_from("<I", self.tail, feature + 4)[0] != pos:
                continue
            cell = struct.unpack_from("<iii", self.tail, start + 5)
            payload = self.tail[feature + 8:pos]
            version = struct.unpack_from("<H", self.tail, start + 3)[0]
            if version < 18:  # older features used their tile entity's version, without a local prefix
                payload = struct.pack("<H", version) + payload
            yield cell, start, feature, payload

    def rename_sign_library(self, old, new):
        """Retarget local canvases after an edit. Keep every unrelated byte of the source file."""
        before, after = encode_string(old), encode_string(new)
        delta = len(after) - len(before)
        tail = bytearray(self.tail)
        for _, start, feature, payload in reversed(list(self.canvas_records())):
            if not payload[2:].startswith(before):
                continue
            # Tile entity versions have different headers. All three lengths include the library name.
            version = struct.unpack_from("<H", tail, start + 3)[0]
            header = start + 25 + (4 if version <= 18 else 0) + (2 if version >= 18 else 0)
            library = feature + 8 + (2 if version >= 18 else 0)
            for fmt, offset in (("<h", start), ("<I", header), ("<I", feature + 4)):
                size = struct.unpack_from(fmt, tail, offset)[0]
                struct.pack_into(fmt, tail, offset, size + delta)
            tail[library:library + len(before)] = after
        return self.raw[:len(self.raw) - len(self.tail)] + tail

    def tobytes(self):
        # under 18 the blocks were unpacked from another layout (see __init__), which this would write back wrong
        assert self.version >= 18, f"a version {self.version} prefab is read-only here (the game re-saves it as 19)"
        out = bytearray(b"tts\0")
        out += struct.pack("<I", self.version)
        out += struct.pack("<hhh", self.sx, self.sy, self.sz)
        out += self.blocks.astype("<u4").tobytes()
        out += self.density.astype("i1").tobytes()
        out += self.damage.astype("<u2").tobytes()
        tex = self.textures.reshape(-1)
        out += self._write_bits(tex != 0)
        out += tex[tex != 0].astype("<i8").tobytes()
        water = self.water.reshape(-1)
        out += self._write_bits(water != 0)
        out += water[water != 0].astype("<u2").tobytes()
        out += self.tail
        return bytes(out)

    def save(self, path):
        data = self.tobytes()                              # first: an old version can't be written, and must not empty the file
        open(path, "wb").write(data)

    # helpers, all in prefab-local x, y, z
    def type(self, x, y, z):
        return int(self.blocks[z, y, x]) & TYPE_MASK

    def rot(self, x, y, z):
        return (int(self.blocks[z, y, x]) & ROT_MASK) >> ROT_SHIFT

    @property
    def types(self):
        return self.blocks & TYPE_MASK
