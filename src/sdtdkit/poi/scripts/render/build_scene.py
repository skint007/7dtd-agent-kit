"""Turns a prefab into a textured triangle scene, using the game's own block models and textures.

Usage (needs UnityPy, so run it through uv):
  uv run -q --no-project --python 3.12 --with UnityPy==1.25.4 --with numpy --with pillow python -I build_scene.py <prefab base> <out dir> [--ymax N]

Writes <out dir>/scene.npz (triangles per material) and scene.json (materials, bounds). render_blender.py
turns that into a picture. --ymax drops every layer above N, to look inside.

What it follows from the game (Assembly-CSharp v3.4):
  BlockShapeNew        shape models are <Model>.fbx with a LOD0 child holding one mesh per face letter
                       (T B N W S E M); a vertex ends up at rot * (v - 0.5) + cell + 0.5. A mod's own model
                       ("#@modfolder:Resources/X.unity3d?Prefab") has the same layout and comes from its bundle
  BlockShapeModelEntity  prefab models sit at cell + (0.5, 0, 0.5) + rot * offset
  TextureAtlasBlocks   texture id -> slice of the ta_opaque texture array, tiled over blockw x blockh cells
  BlockShapeNew.isRenderFace  a face's letter (F P A C Y O H) says which neighbours hide it: the end caps of crown
                       moulding (Y) go next to anything, a window sill's (P) next to another sill turned the same way
Not followed: terrain smoothing (terrain is drawn as cubes),
light sources, damage, and the tint on colour variants of model blocks.
"""
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

import numpy as np
import UnityPy
from PIL import Image
from UnityPy.helpers.MeshHelper import MeshHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))  # run with python -I
from tts import Prefab, read_nim
from gamedata import GameData, GAME

ADDR = GAME + "/Data/Addressables/Standalone"
CACHE = os.environ.get("POI_RENDER_CACHE", os.path.join(HERE, "cache"))
FACE_LETTERS = {"T": 0, "B": 1, "N": 2, "W": 3, "S": 4, "E": 5, "M": 6}
FACE_DIR = np.array([(0, 1, 0), (0, -1, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1), (1, 0, 0)], float)
FILLER_COLOUR = (0.30, 0.33, 0.17)      # terrainFiller takes the biome's ground; drawn as forest grass
TILE = 256


# ---------------------------------------------------------------- maths
def quat(angle, axis):
    s = math.sin(math.radians(angle) / 2)
    return np.array([axis[0] * s, axis[1] * s, axis[2] * s, math.cos(math.radians(angle) / 2)])


def qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def qmat(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


UP, RIGHT, FWD = (0, 1, 0), (1, 0, 0), (0, 0, 1)
# BlockShapeNew.rotationsToQuats
ROT = ([qmat(quat(a, UP)) for a in (0, 90, 180, 270)]
       + [qmat(qmul(quat(180, RIGHT), quat(a, UP))) for a in (180, 270, 360, 450)]
       + [qmat(qmul(quat(90, RIGHT), quat(a, UP))) for a in (180, 270, 360, 450)]
       + [qmat(qmul(quat(90, FWD), quat(a, UP))) for a in (0, 90, 180, 270)]
       + [qmat(qmul(quat(270, RIGHT), quat(a, UP))) for a in (0, 90, 180, 270)]
       + [qmat(qmul(quat(270, FWD), quat(a, UP))) for a in (0, 90, 180, 270)]
       + [qmat(quat(a, UP)) for a in (45, 135, 225, 315)]
       + [np.eye(3)] * 4)


def local_matrix(t):
    m = np.eye(4)
    r = t.m_LocalRotation
    s = t.m_LocalScale
    m[:3, :3] = qmat((r.x, r.y, r.z, r.w)) * np.array([s.x, s.y, s.z])
    m[:3, 3] = (t.m_LocalPosition.x, t.m_LocalPosition.y, t.m_LocalPosition.z)
    return m


# ---------------------------------------------------------------- unity assets
_envs = {}
_current_env = None


def bundle(rel):
    global _current_env
    if rel not in _envs:
        env = UnityPy.load(f"{ADDR}/{rel}")
        roots = {}
        for path, obj in env.container.items():
            if obj.type.name == "GameObject":
                roots.setdefault(path.lower(), []).append(obj)
        _envs[rel] = (env, roots)
    _current_env = _envs[rel][0]
    return _envs[rel][1]


def cab_index():
    """Which bundle file holds each internal file (bundles refer to each other by those names).
    Reads only each bundle's directory: UnityFS header, then the LZ4-packed block and node lists."""
    path = f"{CACHE}/cab_index.json"
    if os.path.exists(path):
        return json.load(open(path))
    import struct
    import lz4.block
    index = {}
    for folder, _dirs, files in os.walk(ADDR):
        for name in files:
            if not name.endswith(".bundle"):
                continue
            with open(f"{folder}/{name}", "rb") as f:
                head = f.read(4096)
                if not head.startswith(b"UnityFS\0"):
                    continue
                pos = 8
                (version,) = struct.unpack_from(">I", head, pos); pos += 4
                for _ in range(2):
                    pos = head.index(b"\0", pos) + 1
                size, packed, unpacked, flags = struct.unpack_from(">qIII", head, pos); pos += 20
                if version >= 7:
                    pos = (pos + 15) // 16 * 16
                f.seek(size - packed if flags & 0x80 else pos)
                raw = f.read(packed)
                kind = flags & 0x3F
                info = lz4.block.decompress(raw, uncompressed_size=unpacked) if kind in (2, 3) else raw
                q = 16
                (blocks,) = struct.unpack_from(">i", info, q); q += 4 + blocks * 10
                (nodes,) = struct.unpack_from(">i", info, q); q += 4
                for _ in range(nodes):
                    q += 20
                    end = info.index(b"\0", q)
                    index[info[q:end].decode().lower()] = os.path.relpath(f"{folder}/{name}", ADDR)
                    q = end + 1
    os.makedirs(CACHE, exist_ok=True)
    json.dump(index, open(path, "w"))
    return index


def with_dependencies(read):
    """Runs read(); when it needs a bundle that isn't loaded yet, loads that one and tries again."""
    for _ in range(6):
        try:
            return read()
        except Exception as ex:
            m = re.search(r"(cab-[0-9a-f]{32})", str(ex), re.I)
            rel = cab_index().get(m.group(1).lower()) if m else None
            if not rel or rel in _loaded_extra:
                raise
            _loaded_extra.add(rel)
            _current_env.load_file(f"{ADDR}/{rel}")
    return read()


_loaded_extra = set()


def components(go):
    out = {}
    for c in go.m_Component:
        try:
            comp = c.component.read()
        except Exception:
            continue
        out.setdefault(type(comp).__name__, comp)
    return out


def root_transform(objs):
    for obj in objs:
        tr = components(obj.read()).get("Transform")
        if tr is not None and tr.m_Father.path_id == 0:
            return tr
    return None


def read_mesh(mesh):
    h = MeshHandler(mesh)
    h.process()
    v = np.array(h.m_Vertices, float).reshape(-1, 3)
    uv = np.array(h.m_UV0, float).reshape(len(v), -1)[:, :2] if h.m_UV0 else np.zeros((len(v), 2))
    subs = [np.array(t, int).reshape(-1, 3) for t in h.get_triangles()]
    return v, uv, subs


_shapes = {}


def shape_model(model, offset=(1.0, 0.0, 1.0), mod=None):
    """-> (solid cube?, [(face index, occlusion letters, verts, uvs, triangles)])
    offset is the block's ModelOffset; the models are authored one cell west and south of the origin.
    mod: (bundle file, prefab name) from GameData.mod_model for a "#@modfolder:" model; the game loads those from
    the mod's bundle and "@:Shapes/X.fbx" from the shapes bundle (DataLoader.ParseDataPathIdentifier)."""
    if (model, offset, mod) in _shapes:   # one Model string names a different bundle in each mod
        return _shapes[model, offset, mod]
    if mod:
        objs = mod_bundle(mod[0]).get(mod[1].lower()) if os.path.isfile(mod[0]) else None
    else:
        objs = bundle("shapes_assets_all.bundle").get("assets/assetbundles/" + model[2:].lower())
    result = (False, [])
    if objs:
        root = root_transform(objs)
        solid, faces = False, []
        for child in root.m_Children:
            ct = child.read()
            name = ct.m_GameObject.read().m_Name
            if name == "Solid":
                solid = True
            if name != "LOD0":
                continue
            base = local_matrix(root) @ local_matrix(ct)
            for sub in ct.m_Children:
                st = sub.read()
                go = st.m_GameObject.read()
                face = FACE_LETTERS.get(go.m_Name[:1])
                mf = components(go).get("MeshFilter")
                if face is None or mf is None or not mf.m_Mesh:
                    continue
                v, uv, subs = read_mesh(mf.m_Mesh.read())
                m = base @ local_matrix(st)
                v = v @ m[:3, :3].T + m[:3, 3] + np.array(offset)
                faces.append((face, go.m_Name[2:], v, uv, np.concatenate(subs)))
        result = (solid, faces)
    else:
        print("  no model for", model)
    _shapes[model, offset, mod] = result
    return result


_textures = {}


def save_texture(pptr):
    """Texture2D -> cached png path (None when it lives in a bundle that isn't loaded)."""
    try:
        tex = with_dependencies(pptr.read)
        key = f"{tex.m_Name}_{abs(pptr.path_id):x}"
        if key not in _textures:
            path = f"{CACHE}/entity/{re.sub(r'[^A-Za-z0-9_.-]', '_', key)}.png"
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                img = tex.image.convert("RGBA")
                img.thumbnail((512, 512))
                img.save(path)
            _textures[key] = path
        return _textures[key]
    except Exception:
        return None


def material_key(pptr):
    try:
        mat = with_dependencies(pptr.read)
    except Exception:
        return ("flat", 0.5, 0.5, 0.5, 1.0)
    props = mat.m_SavedProperties
    texs = {(k if isinstance(k, str) else getattr(k, "name", str(k))): v for k, v in props.m_TexEnvs}
    cols = {(k if isinstance(k, str) else getattr(k, "name", str(k))): v for k, v in props.m_Colors}
    colour = (1.0, 1.0, 1.0)
    for name in ("_Color", "_BaseColor", "_TintColor"):
        if name in cols:
            colour = (cols[name].r, cols[name].g, cols[name].b)
            break
    for name in ("_MainTex", "_BaseMap", "_BaseColorMap", "_Albedo", "_Diffuse", "_AlbedoMap", "_MainTexture"):
        if name in texs and texs[name].m_Texture:
            path = save_texture(texs[name].m_Texture)
            if path:
                return ("img", path) + tuple(round(c, 3) for c in colour)
    if colour == (1.0, 1.0, 1.0):
        colour = (0.5, 0.5, 0.5)
    return ("flat",) + tuple(round(c, 3) for c in colour) + (1.0,)


_entities = {}


def mod_bundle(path):
    """A mod's own asset bundle (#@modfolder:Resources/X.unity3d): {prefab name (lower case): [GameObjects]}."""
    global _current_env
    if path not in _envs:
        env = UnityPy.load(path)
        roots = {}
        for key, obj in env.container.items():
            if obj.type.name == "GameObject":
                roots.setdefault(os.path.splitext(os.path.basename(key))[0].lower(), []).append(obj)
        _envs[path] = (env, roots)
    _current_env = _envs[path][0]
    return _envs[path][1]


def entity_model(model, mod=None):
    """-> [(material key, verts in model space, uvs, triangles)]. mod: (bundle file, prefab name) for a mod's model."""
    if (model, mod) in _entities:         # one Model string names a different bundle in each mod
        return _entities[model, mod]
    out = []
    if mod:
        objs = mod_bundle(mod[0]).get(mod[1].lower()) if os.path.isfile(mod[0]) else None
    else:
        parts = model[2:].split("/")
        rel = f"automatic_assets_entities/{parts[1].lower()}.bundle"
        objs = bundle(rel).get("assets/assetbundles/automatic/" + model[2:].lower()) if os.path.exists(f"{ADDR}/{rel}") else None
    if objs:
        root = root_transform(objs)
        skip = set()

        def lods(t):
            comps = components(t.m_GameObject.read())
            group = comps.get("LODGroup")
            if group is not None:
                for level in group.m_LODs[1:]:
                    for r in level.renderers:
                        skip.add(r.renderer.path_id)
            for ch in t.m_Children:
                lods(ch.read())

        def walk(t, m):
            go = t.m_GameObject.read()
            if not go.m_IsActive:
                return
            comps = components(go)
            for kind in ("MeshRenderer", "SkinnedMeshRenderer"):
                rend = comps.get(kind)
                if rend is None or not rend.m_Enabled or rend.object_reader.path_id in skip:
                    continue
                mesh = rend.m_Mesh if kind == "SkinnedMeshRenderer" else (comps["MeshFilter"].m_Mesh if "MeshFilter" in comps else None)
                if not mesh:
                    continue
                try:
                    v, uv, subs = read_mesh(with_dependencies(mesh.read))
                except Exception as ex:
                    print("  unreadable mesh in", model, ex)
                    continue
                v = v @ m[:3, :3].T + m[:3, 3]
                for i, tris in enumerate(subs):
                    mats = rend.m_Materials
                    key = material_key(mats[min(i, len(mats) - 1)]) if mats else ("flat", 0.5, 0.5, 0.5, 1.0)
                    out.append((key, v, uv, tris))
            for ch in t.m_Children:
                ct = ch.read()
                walk(ct, m @ local_matrix(ct))

        lods(root)
        walk(root, np.eye(4))       # the game resets the root's own position, rotation and scale
    else:
        print("  no model for", model)
    _entities[model, mod] = out
    return out


def opaque_slices():
    folder = f"{CACHE}/ta_opaque"
    if not os.path.exists(f"{folder}/done"):
        os.makedirs(folder, exist_ok=True)
        # The array's pixels sit in the bundle's resource file: per slice, every mip level one after
        # another, DXT1. Only the top level of each slice is decoded.
        import texture2ddecoder
        from UnityPy.helpers.ResourceReader import get_resource_data
        env = UnityPy.load(f"{ADDR}/blocktextureatlases_assets_all.bundle")
        for obj in env.objects:
            if obj.type.name == "Texture2DArray":
                d = obj.read()
                if d.m_Name == "ta_opaque_1":
                    assert (d.m_Width, d.m_Height, d.m_Format) == (TILE, TILE, 96), (d.m_Width, d.m_Height, d.m_Format)
                    raw = bytes(get_resource_data(d.m_StreamData.path, obj.assets_file, d.m_StreamData.offset, d.m_StreamData.size))
                    per, top_level = len(raw) // d.m_Depth, TILE * TILE // 2
                    for i in range(d.m_Depth):
                        pixels = texture2ddecoder.decode_bc1(raw[i * per:i * per + top_level], TILE, TILE)
                        Image.frombytes("RGBA", (TILE, TILE), pixels, "raw", "BGRA").convert("RGB").save(f"{folder}/{i:03d}.png")
        open(f"{folder}/done", "w").close()
    return folder


def uv_tables():
    folder = f"{CACHE}/meta"
    if not os.path.exists(f"{folder}/done"):
        os.makedirs(folder, exist_ok=True)
        env = UnityPy.load(f"{ADDR}/meshdescriptions_assets_all.bundle")
        for obj in env.objects:
            if obj.type.name == "TextAsset":
                d = obj.read()
                open(f"{folder}/{d.m_Name}.xml", "w", encoding="utf-8").write(d.m_Script.lstrip("﻿"))
        open(f"{folder}/done", "w").close()
    tables = {}
    for name in ("opaque", "terrain", "transparent", "grass", "decals"):
        table = {}
        for uv in ET.parse(f"{folder}/ta_{name}xml.xml").getroot().iter("uv"):
            table[int(uv.get("id"))] = uv.attrib
        tables[name] = table
    return tables


# ---------------------------------------------------------------- scene
def model_offset(pr):
    return tuple(float(c) for c in pr["ModelOffset"].split(",")) if "ModelOffset" in pr else (1.0, 0.0, 1.0)


class Scene:
    def __init__(self):
        self.mats = {}

    def add(self, key, verts, uvs):
        """verts: (n*3, 3) triangle corners in game space; uvs: (n*3, 2)"""
        v, u = self.mats.setdefault(key, ([], []))
        v.append(np.asarray(verts, np.float32))
        u.append(np.asarray(uvs, np.float32))


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    base, out = args[0], args[1]
    ymax = int(sys.argv[sys.argv.index("--ymax") + 1]) if "--ymax" in sys.argv else None
    os.makedirs(out, exist_ok=True)

    p = Prefab(base + ".tts")
    _, names = read_nim(base + ".blocks.nim")
    game = GameData()
    tables = uv_tables()
    slices = None
    paints = game.paint_texture

    props = {bid: game.props(n) if n != "air" else {} for bid, n in names.items()}
    kind = {}       # block id -> "new" / "entity" / "terrain" / None
    mods = {}       # "new" block id -> its mod's (bundle, prefab), or None for a vanilla shape
    solid = {}
    for bid, pr in props.items():
        shape = pr.get("Shape", "")
        if names[bid] == "air" or pr.get("Class") == "Sleeper":
            kind[bid] = None
        elif shape == "New" and pr.get("Model"):
            kind[bid] = "new"
            mods[bid] = game.mod_model(names[bid])
        elif shape == "ModelEntity" and pr.get("Model"):
            kind[bid] = "entity"
        elif shape == "Terrain":
            kind[bid] = "terrain"
        else:
            kind[bid] = None
            print("  not drawn:", names[bid], shape)
        solid[bid] = kind[bid] == "terrain"

    types = p.types
    top = p.sy if ymax is None else min(p.sy, ymax + 1)

    def shape_of(bid):
        return shape_model(props[bid]["Model"], model_offset(props[bid]), mods[bid])

    for bid in set(types[:, :top, :].reshape(-1).tolist()):
        if kind[bid] == "new":
            solid[bid] = shape_of(bid)[0] and props[bid].get("Mesh", "opaque") == "opaque"

    def is_solid(x, y, z):
        return 0 <= x < p.sx and 0 <= y < top and 0 <= z < p.sz and solid[int(types[z, y, x])]

    face_kind = {}      # block id -> {face index: its occlusion letter} (BlockShapeNew: the last letter of the mesh name)

    def face_info(nb, face):
        if nb not in face_kind:
            faces = shape_of(nb)[1] if kind[nb] == "new" else []
            face_kind[nb] = {f: next((c for c in reversed(occ) if c in "FPACYOHT"), "") for f, occ, *_ in faces if f < 6}
        return face_kind[nb].get(face, "")

    def hidden(bid, rot, letter, d, x, y, z):
        """BlockShapeNew.isRenderFace: a shape's face is dropped next to certain neighbours, so a run of crown
        moulding or window sills shows no end caps between its pieces. d: the face's direction in the world."""
        nx, ny, nz = x + d[0], y + d[1], z + d[2]
        if not (0 <= nx < p.sx and 0 <= ny < top and 0 <= nz < p.sz):
            return False
        raw = int(p.blocks[nz, ny, nx])
        nb = int(types[nz, ny, nx])
        if nb == 0 or raw & (1 << 30):                  # air, or the other half of a multi-block
            return False
        if letter == "Y":                               # RemoveIfAny
            return True
        nrot = (raw >> 16) & 0x1F
        if letter == "O":                               # OwnFaces
            return nb == bid
        if letter == "H":                               # HideIfSame
            return nb == bid and nrot == rot
        if kind[nb] != "new" or nrot >= len(ROT):
            return False
        back = np.rint(ROT[nrot].T @ (-np.asarray(d, float))).astype(int)      # the neighbour's own face that looks back
        theirs = face_info(nb, int(np.argmax((FACE_DIR == back).all(1))))
        if letter == "A":                               # Remove
            return theirs == "A"
        if props[nb].get("Mesh", "opaque") != props[bid].get("Mesh", "opaque"):
            return False
        if letter == "P":                               # Part
            return theirs == "F" or (theirs == "P" and nrot == rot and props[nb]["Model"] == props[bid]["Model"])
        if letter == "C":                               # Continuous
            return theirs == "F"
        return False

    scene = Scene()
    tiles = {}
    drawn = 0
    for z, y, x in np.argwhere(types[:, :top, :] != 0):
        x, y, z = int(x), int(y), int(z)
        bid = int(types[z, y, x])
        pr, k = props[bid], kind[bid]
        cell = np.array([x, y, z], float)
        rot = p.rot(x, y, z)
        R = ROT[rot]
        if k == "terrain":
            table = tables["terrain"].get(int(pr.get("Texture", "0").split(",")[0] or 0))
            colour = FILLER_COLOUR if names[bid] == "terrainFiller" or table is None else tuple(float(c) for c in table["color"].split(","))
            _, faces = shape_model("@:Shapes/Cube.fbx")
            for face, _occ, v, _uv, tris in faces:
                d = FACE_DIR[face].astype(int)
                if is_solid(x + d[0], y + d[1], z + d[2]):
                    continue
                w = v + cell
                scene.add(("flat",) + colour + (1.0,), w[tris].reshape(-1, 3), np.zeros((len(tris) * 3, 2)))
            drawn += 1
        elif k == "new":
            _, faces = shape_of(bid)
            mesh_name = pr.get("Mesh", "opaque")
            tex_ids = [int(t) for t in pr.get("Texture", "0").split(",") if t.strip()]
            if "ShapeAltTexture" in pr and len(tex_ids) == 1:
                # ShapesFromXml.FixTextureId: a per-face list where a number replaces the block's own texture
                tex_ids = [int(t) if t.strip().isdigit() else tex_ids[0] for t in pr["ShapeAltTexture"].split(",")]
            paint = int(p.textures[z, y, x])
            for face, occ, v, uv, tris in faces:
                if face < 6:
                    d = np.rint(R @ FACE_DIR[face]).astype(int)
                    if ("F" in occ or "P" in occ) and is_solid(x + d[0], y + d[1], z + d[2]):
                        continue
                    if hidden(bid, rot, face_info(bid, face), d, x, y, z):
                        continue
                w = (v - 0.5) @ R.T + cell + 0.5
                tid = paints.get((paint >> (8 * face)) & 0xFF, 0) if face < 6 and mesh_name == "opaque" else 0
                if not tid:
                    tid = tex_ids[face] if len(tex_ids) > 1 and face < len(tex_ids) else (tex_ids[0] if tex_ids else 0)
                table = tables["opaque" if mesh_name == "opaque" else mesh_name].get(tid) if mesh_name in tables else None
                corners = w[tris]                                   # (n, 3, 3)
                if mesh_name != "opaque" or table is None:
                    info = table or tables["opaque"].get(tid)
                    colour = tuple(float(c) for c in info["color"].split(",")) if info else (0.5, 0.5, 0.5)
                    alpha = 0.35 if mesh_name == "transparent" else 1.0
                    scene.add(("flat",) + colour + (alpha,), corners.reshape(-1, 3), np.zeros((len(tris) * 3, 2)))
                    continue
                sw, sh = max(1, int(float(table["w"]))), max(1, int(float(table["h"])))
                bw, bh = max(int(table["blockw"]), sw), max(int(table["blockh"]), sh)
                tiles[tid] = (int(table["index"]), sw, sh)
                uv_mode = pr.get("UVMode", "")
                use_global = table.get("globaluv", "False").lower() == "true"
                if uv_mode[:1] == "G":
                    use_global = True
                elif uv_mode[:1] == "L":
                    use_global = False
                if use_global:
                    normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
                    axis = np.abs(normal).argmax(axis=1)
                    flat = corners.reshape(-1, 3)
                    ax = np.repeat(axis, 3)
                    u = np.where(ax == 0, flat[:, 2], flat[:, 0])
                    vv = np.where(ax == 1, flat[:, 2], flat[:, 1])
                    uvs = np.stack([u / bw, vv / bh], axis=1)
                else:
                    uvs = uv[tris].reshape(-1, 2) / np.array([sw, sh]) + np.array([0, (sh - 1) / sh])
                scene.add(("tile", tid), corners.reshape(-1, 3), uvs)
            drawn += 1
        elif k == "entity":
            dim = game.multidim(names[bid])
            offset = np.array([float(c) for c in pr.get("ModelOffset", "0,0.5,0").split(",")])
            zero = np.array([-0.5 if dim and dim[0] % 2 == 0 else 0.0, -0.5, -0.5 if dim and dim[2] % 2 == 0 else 0.0])
            origin = cell + R @ offset + R @ zero + np.array([0.5, 0.5, 0.5])
            for key, v, uv, tris in entity_model(pr["Model"], game.mod_model(names[bid])):
                w = v @ R.T + origin
                scene.add(key, w[tris].reshape(-1, 3), uv[tris].reshape(-1, 2))
            drawn += 1

    # ---- write
    materials, arrays = [], {}
    if tiles:
        slices = opaque_slices()
    for i, (key, (v, u)) in enumerate(scene.mats.items()):
        arrays[f"v{i}"] = np.concatenate(v)
        arrays[f"uv{i}"] = np.concatenate(u)
        if key[0] == "tile":
            index, sw, sh = tiles[key[1]]
            path = f"{CACHE}/tiles/{key[1]}.png"
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                img = Image.new("RGB", (sw * TILE, sh * TILE))
                for j in range(sh):
                    for c in range(sw):
                        img.paste(Image.open(f"{slices}/{index + c + j * sw:03d}.png"), (c * TILE, j * TILE))
                img.save(path)
            materials.append({"image": path, "colour": [1, 1, 1], "alpha": 1.0})
        elif key[0] == "img":
            materials.append({"image": key[1], "colour": list(key[2:5]), "alpha": 1.0})
        else:
            materials.append({"image": None, "colour": list(key[1:4]), "alpha": key[4]})
    np.savez(f"{out}/scene.npz", **arrays)
    json.dump({"materials": materials, "size": [p.sx, top, p.sz]}, open(f"{out}/scene.json", "w"))
    print(f"{drawn} blocks, {sum(len(a) for k, a in arrays.items() if k[0] == 'v' ) // 3} triangles, {len(materials)} materials -> {out}")


if __name__ == "__main__":
    main()
