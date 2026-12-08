"""Unlocks every locked door in a prefab. Doors that were open stay open, shut ones stay shut.

Usage: python3 -I unlock_doors.py <source prefab base path> <output prefab base path>

A prefab saved before doors kept their own tile entity stores door state in the block's
metadata: bit 1 = open, bit 4 = locked (TileEntityLegacyUtils.MigrateLegacyMetadata reads
exactly these when the block is placed). This clears the locked bit. A newer prefab saves a
record per door (TileEntityComposite) and the lock is a byte in its TEFeatureLockable part;
that byte is cleared instead. Lock-picked loot containers such as safes are a different
feature and are not touched.
"""
import os
import struct
import sys
from collections import Counter

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from tts import Prefab, read_nim
from gamedata import GameData

SRC, OUT = sys.argv[1], sys.argv[2]
META_SHIFT = 22
OPEN, LOCKED = 1, 4

prefab = Prefab(SRC + ".tts")
_, names = read_nim(SRC + ".blocks.nim")
game = GameData()


def is_door(name):
    """Has the door feature, its own or inherited through Extends."""
    seen = set()
    while name and name not in seen and name in game.blocks:
        seen.add(name)
        node = game.blocks[name]
        for group in node.findall("property"):
            if group.get("class") == "CompositeFeatures":
                return any(f.get("class") == "TEFeatureDoor" for f in group.findall("property"))
        parent = [p.get("value") for p in node.findall("property") if p.get("name") == "Extends"]
        name = parent[0] if parent else None
    return False


door_ids = [bid for bid, name in names.items() if is_door(name)]
doors = np.isin(prefab.types, door_ids)



def stable_hash(text):
    """Extensions.GetStableHashCode, which names the parts of a composite tile entity."""
    a = b = 5381
    for i in range(0, len(text), 2):
        a = (((a << 5) + a) ^ ord(text[i])) & 0xFFFFFFFF
        if i + 1 < len(text):
            b = (((b << 5) + b) ^ ord(text[i + 1])) & 0xFFFFFFFF
    return (a + b * 1566083941) & 0xFFFFFFFF


COMPOSITE = 25
LOCKABLE, DOOR = stable_hash("TEFeatureLockable"), stable_hash("TEFeatureDoor")

# A door with a tile entity saved in the prefab keeps its state there, not in the metadata.
# Record: uint16 version (19), cell, uint64, uint16, uint32 size, int32 block, owner (1 byte when
# none), byte part count, then per part: uint32 name hash, uint32 size (counting itself), payload.
# TEFeatureLockable's payload is uint16 version, bool locked, ...; TEFeatureDoor's is uint16, bool open.
tail = bytearray(prefab.tail)
pos = 0
(count,) = struct.unpack_from("<h", tail, pos); pos += 2
saved = {}        # door cell -> [open, locked]
for _ in range(count):
    length, kind = struct.unpack_from("<hB", tail, pos); pos += 3
    x, y, z = struct.unpack_from("<Hiii", tail, pos)[1:]
    if doors[z, y, x]:
        assert kind == COMPOSITE and struct.unpack_from("<H", tail, pos)[0] == 19, f"door record at {(x, y, z)} is a kind this script doesn't know"
        q = pos + 2 + 12 + 8 + 2 + 4 + 4
        assert tail[q] == 0, "door record has an owner"
        parts = tail[q + 1]; q += 2
        state = [None, None]
        for _part in range(parts):
            name, size = struct.unpack_from("<II", tail, q)
            if name == DOOR:
                state[0] = bool(tail[q + 10])
            elif name == LOCKABLE:
                state[1] = bool(tail[q + 10])
                tail[q + 10] = 0
            q += 4 + size
        assert q == pos + length and None not in state, f"door record at {(x, y, z)} didn't parse"
        saved[(x, y, z)] = state
    pos += length
prefab.tail = bytes(tail)

meta = (prefab.blocks >> META_SHIFT) & 0xF
locked = doors & ((meta & LOCKED) != 0)
report = Counter()
unlocked = 0
for z, y, x in np.argwhere(doors):
    m = int(meta[z, y, x])
    is_open, is_locked = saved.get((int(x), int(y), int(z)), (bool(m & OPEN), bool(m & LOCKED)))
    unlocked += is_locked
    report[(names[int(prefab.types[z, y, x])], "open" if is_open else "shut", "locked" if is_locked else "unlocked")] += 1
for (name, state, lock), n in sorted(report.items()):
    print(f"  {n:3d} x {name}: {state}, {lock}{' -> unlocked' if lock == 'locked' else ''}")

# The metadata bit is cleared on doors with a saved record too, so the two can't disagree.
prefab.blocks[locked] &= ~np.uint32(LOCKED << META_SHIFT)
print(f"{int(doors.sum())} doors ({len(saved)} with a saved record), unlocked {unlocked}")
assert not (doors & (((prefab.blocks >> META_SHIFT) & LOCKED) != 0)).any()
prefab.save(OUT + ".tts")
print("wrote", OUT + ".tts")
