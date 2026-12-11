"""Render a block icon from a baked model: the .cgm mesh that goes into the bundle plus its baked
maps. Reading the mesh back from the .cgm also proves that file is whole.

    blender -b --factory-startup --python-exit-code 1 -P icon.py -- <work_dir>/<name> <out.png>
        [--az -35] [--el 18] [--size 160]

Writes a square transparent PNG of --size pixels (160 for UIAtlases/ItemIconAtlas), rendered at three
times that and averaged down. --az / --el default to the model's block['icon'], else -35 / 18 (raise
--el to ~38 for tables so their tops show).
"""
import argparse
import json
import math
import os
import struct
import sys

import bpy
import numpy as np
from mathutils import Vector

ap = argparse.ArgumentParser()
ap.add_argument("src")
ap.add_argument("out")
ap.add_argument("--az", type=float, default=None)
ap.add_argument("--el", type=float, default=None)
ap.add_argument("--size", type=int, default=160)
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])
name = os.path.basename(os.path.normpath(args.src))
hint = (None, None)
try:
    with open(os.path.join(args.src, name + ".json")) as f:
        hint = tuple(json.load(f).get("block", {}).get("icon") or (None, None))
except FileNotFoundError:
    pass
az = args.az if args.az is not None else (hint[0] if hint[0] is not None else -35.0)
el = args.el if args.el is not None else (hint[1] if hint[1] is not None else 18.0)
args.res = args.size * 3

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)

with open(os.path.join(args.src, name + ".cgm"), "rb") as f:
    assert f.read(4) == b"CGM1"
    nv, ni, nb = struct.unpack("<III", f.read(12))
    raw = struct.unpack(f"<{nv * 12}f", f.read(nv * 48))
    idx = struct.unpack(f"<{ni}I", f.read(ni * 4))
# back from Unity space: (x, y, z) -> (-x, -z, y), and the winding flips again
verts = [(-raw[i * 12], -raw[i * 12 + 2], raw[i * 12 + 1]) for i in range(nv)]
uvs = [(raw[i * 12 + 10], raw[i * 12 + 11]) for i in range(nv)]
normals = [(-raw[i * 12 + 3], -raw[i * 12 + 5], raw[i * 12 + 4]) for i in range(nv)]
faces = [(idx[i], idx[i + 2], idx[i + 1]) for i in range(0, ni, 3)]
me = bpy.data.meshes.new(name)
me.from_pydata(verts, [], faces)
uv = me.uv_layers.new(name="atlas")
for poly in me.polygons:
    for li in poly.loop_indices:
        uv.data[li].uv = uvs[me.loops[li].vertex_index]
me.normals_split_custom_set_from_vertices(normals)
obj = bpy.data.objects.new(name, me)
scene = bpy.context.scene
scene.collection.objects.link(obj)

m = bpy.data.materials.new("icon")
m.use_nodes = True
nt = m.node_tree
bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")


def tex(ch, srgb=False):
    n = nt.nodes.new("ShaderNodeTexImage")
    n.image = bpy.data.images.load(os.path.join(args.src, f"{name}_{ch}.png"))
    n.image.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
    return n


nt.links.new(tex("color", True).outputs[0], bsdf.inputs["Base Color"])
nt.links.new(tex("rough").outputs[0], bsdf.inputs["Roughness"])
nt.links.new(tex("metal").outputs[0], bsdf.inputs["Metallic"])
nm = nt.nodes.new("ShaderNodeNormalMap")
nm.uv_map = "atlas"
nt.links.new(tex("normal").outputs[0], nm.inputs["Color"])
nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
me.materials.append(m)

scene.render.engine = "CYCLES"
scene.cycles.samples = 48
scene.cycles.use_denoising = True
scene.render.film_transparent = True
scene.render.resolution_x = scene.render.resolution_y = args.res
scene.view_settings.view_transform = "Standard"
world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
bg.inputs[0].default_value = (0.8, 0.82, 0.85, 1)
bg.inputs[1].default_value = 0.5

lo = Vector([min(v[i] for v in verts) for i in range(3)])
hi = Vector([max(v[i] for v in verts) for i in range(3)])
centre = (lo + hi) / 2
a, e = math.radians(az), math.radians(el)
d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
cam_d = bpy.data.cameras.new("cam")
cam_d.type = "ORTHO"
cam = bpy.data.objects.new("cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam
cam.location = centre + d * 10
cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
# fit: project the bounding box corners onto the camera plane
right = Vector((d.y, -d.x, 0)).normalized()
up = d.cross(right) * -1
ext = 0.0
for cx in (lo.x, hi.x):
    for cy in (lo.y, hi.y):
        for cz in (lo.z, hi.z):
            p = Vector((cx, cy, cz)) - centre
            ext = max(ext, abs(p.dot(right)), abs(p.dot(up)))
cam_d.ortho_scale = ext * 2 * 1.06

for loc, energy in ((d * 3 + right * 2.5 + Vector((0, 0, 3)), 230), (d * 3 - right * 3, 70)):
    ld = bpy.data.lights.new("l", "AREA")
    ld.energy, ld.size = energy * max(1.0, ext), 3.0
    lo_ = bpy.data.objects.new("l", ld)
    scene.collection.objects.link(lo_)
    lo_.location = centre + loc
    lo_.rotation_euler = (-loc).to_track_quat("-Z", "Y").to_euler()

bpy.ops.render.render()
big = bpy.data.images["Render Result"]
tmp = os.path.abspath(args.out) + ".full.png"
big.save_render(tmp)
img = bpy.data.images.load(tmp)
px = np.array(img.pixels[:], dtype=np.float32).reshape(args.res, args.res, 4)
# average 3 x 3 blocks with premultiplied alpha, so edges don't pick up a dark fringe
rgb = px[..., :3] * px[..., 3:4]
s3 = args.size
rgb = rgb.reshape(s3, 3, s3, 3, 3).mean(axis=(1, 3))
alpha = px[..., 3].reshape(s3, 3, s3, 3).mean(axis=(1, 3))[..., None]
small = np.concatenate([np.where(alpha > 1e-6, rgb / np.maximum(alpha, 1e-6), 0), alpha], axis=2)
out = bpy.data.images.new("icon_small", s3, s3, alpha=True)
out.pixels[:] = small.ravel()
out.filepath_raw = os.path.abspath(args.out)
out.file_format = "PNG"
out.save()
os.remove(tmp)
print("PROPKIT_ICON " + json.dumps({"out": os.path.abspath(args.out), "verts": nv, "tris": ni // 3, "colliders": nb,
                                    "az": az, "el": el, "size": s3}), flush=True)
