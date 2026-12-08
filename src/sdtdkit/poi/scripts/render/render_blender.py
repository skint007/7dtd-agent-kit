"""Renders a scene written by build_scene.py.

Usage: blender -b --factory-startup -P render_blender.py -- <scene dir> <out.png> [options]
  --from <deg>     compass bearing the camera stands at, seen from the prefab (0 = north, 90 = east; default 225)
  --pitch <deg>    how far above the horizon the camera is (default 35)
  --zoom <f>       >1 moves closer (default 1)
  --target x,y,z   point to look at, in prefab cells (default: the middle of the prefab)
  --span <cells>   how many cells across the view should cover (default: the whole prefab)
  --size WxH       picture size (default 1600x1000)
  --samples <n>    default 64
Game space is x east, y up, z north; Blender gets (x, z, y).
"""
import json
import math
import sys

import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
scene_dir, out = argv[0], argv[1]


def opt(name, default):
    return argv[argv.index(name) + 1] if name in argv else default


bearing = float(opt("--from", 225))
pitch = float(opt("--pitch", 35))
zoom = float(opt("--zoom", 1))
width, height = (int(v) for v in opt("--size", "1600x1000").split("x"))
samples = int(opt("--samples", 64))

meta = json.load(open(f"{scene_dir}/scene.json"))
data = np.load(f"{scene_dir}/scene.npz")
sx, sy, sz = meta["size"]

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

lo = np.array([1e9] * 3)
hi = np.array([-1e9] * 3)
for i, mat_info in enumerate(meta["materials"]):
    v = data[f"v{i}"][:, [0, 2, 1]].astype(np.float32)        # game (x, y, z) -> blender (x, z, y)
    uv = data[f"uv{i}"].astype(np.float32)
    n = len(v)
    lo, hi = np.minimum(lo, v.min(axis=0)), np.maximum(hi, v.max(axis=0))
    mesh = bpy.data.meshes.new(f"m{i}")
    mesh.vertices.add(n)
    mesh.vertices.foreach_set("co", v.reshape(-1))
    mesh.loops.add(n)
    mesh.loops.foreach_set("vertex_index", np.arange(n, dtype=np.int32))
    mesh.polygons.add(n // 3)
    mesh.polygons.foreach_set("loop_start", np.arange(0, n, 3, dtype=np.int32))
    mesh.polygons.foreach_set("loop_total", np.full(n // 3, 3, dtype=np.int32))
    layer = mesh.uv_layers.new(name="uv")
    layer.data.foreach_set("uv", uv.reshape(-1))
    mesh.update()
    mesh.validate()

    mat = bpy.data.materials.new(f"mat{i}")
    mat.use_nodes = True
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    bsdf = next(nd for nd in nodes if nd.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Roughness"].default_value = 0.85
    colour = list(mat_info["colour"]) + [1.0]
    if mat_info["image"]:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(mat_info["image"])
        tex.extension = "REPEAT"
        if colour[:3] == [1, 1, 1]:
            links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        else:
            mix = nodes.new("ShaderNodeMix")
            mix.data_type = "RGBA"
            mix.blend_type = "MULTIPLY"
            mix.inputs["Factor"].default_value = 1.0
            links.new(tex.outputs["Color"], mix.inputs["A"])
            mix.inputs["B"].default_value = colour
            links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = colour
    if mat_info["alpha"] < 1:
        bsdf.inputs["Alpha"].default_value = mat_info["alpha"]
    obj = bpy.data.objects.new(f"o{i}", mesh)
    obj.data.materials.append(mat)
    scene.collection.objects.link(obj)

# ---- camera
target_arg = opt("--target", None)
if target_arg:
    tx, ty, tz = (float(c) for c in target_arg.split(","))
    target = Vector((tx, tz, ty))
else:
    target = Vector(((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2))
span = float(opt("--span", float(np.linalg.norm(hi - lo)) * 0.95))
cam_data = bpy.data.cameras.new("cam")
cam_data.lens = 50
cam = bpy.data.objects.new("cam", cam_data)
scene.collection.objects.link(cam)
half_fov = math.atan(cam_data.sensor_width / 2 / cam_data.lens)
dist = span / 2 / math.tan(half_fov) / zoom
b, e = math.radians(bearing), math.radians(pitch)
cam.location = target + Vector((math.sin(b) * math.cos(e), math.cos(b) * math.cos(e), math.sin(e))) * dist
cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
cam_data.clip_end = dist * 4
scene.camera = cam

# ---- light: a sun from the camera's left, soft sky fill
sun_data = bpy.data.lights.new("sun", "SUN")
sun_data.energy = 4.0
sun_data.angle = math.radians(3)
sun = bpy.data.objects.new("sun", sun_data)
scene.collection.objects.link(sun)
sb = b - math.radians(50)
sun.rotation_euler = (Vector((0, 0, 0)) - Vector((math.sin(sb) * 0.6, math.cos(sb) * 0.6, 0.75))).to_track_quat("-Z", "Y").to_euler()

world = bpy.data.worlds.new("world")
world.use_nodes = True
bg = next(nd for nd in world.node_tree.nodes if nd.type == "BACKGROUND")
bg.inputs["Color"].default_value = (0.38, 0.43, 0.42, 1)
bg.inputs["Strength"].default_value = 1.1
scene.world = world

# ---- render
engines = [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
scene.render.engine = "CYCLES"
scene.cycles.samples = samples
scene.cycles.use_denoising = True
scene.cycles.device = "CPU"
scene.render.resolution_x, scene.render.resolution_y = width, height
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out
scene.view_settings.view_transform = "Standard"
try:
    bpy.ops.render.render(write_still=True)
except RuntimeError as ex:
    if "denois" not in str(ex).lower():
        raise
    scene.cycles.use_denoising = False
    bpy.ops.render.render(write_still=True)
print("wrote", out)
