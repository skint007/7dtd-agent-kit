"""Unwrap a built model into one atlas, bake its worn materials to textures, write the mesh the
Unity step reads (.cgm) and render a preview from the baked result."""
import json
import math
import os
import struct

import bmesh
import bpy
import numpy as np
from bpy_extras import bmesh_utils
from mathutils import Vector

from . import mats

CHANNELS = ("color", "rough", "metal", "normal", "ao")


def setup_cycles(gpu=False):
    scene = bpy.context.scene
    try:
        scene.render.engine = "CYCLES"
    except TypeError as e:  # the enum under-reports; the message lists what exists
        raise RuntimeError(f"Cycles is not available: {e}")
    scene.cycles.device = "CPU"
    if gpu:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        try:
            prefs.compute_device_type = "HIP"
            prefs.get_devices()
            for d in prefs.devices:
                d.use = d.type == "HIP"
            scene.cycles.device = "GPU"
        except Exception as e:  # noqa: BLE001
            print("GPU not usable, baking on CPU:", e)
    scene.render.threads_mode = "AUTO"
    return scene


def assign_materials(obj, builder, wear, art_dir):
    made = {}
    for key in builder.slots:
        m = mats.make(key, builder.specs[key], builder.name, wear=wear, art_dir=art_dir)
        obj.data.materials.append(m)
        made[key] = m
    return made


def unwrap(obj, margin=0.0035):
    me = obj.data
    atlas = me.uv_layers.new(name="atlas")
    me.uv_layers.active = atlas
    atlas.active_render = True
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(66), island_margin=0.0, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    # give visible art more texels than undersides and insides
    bm = bmesh.from_edit_mesh(me)
    uv = bm.loops.layers.uv["atlas"]
    tex = bm.faces.layers.float.get("texel")
    for island in bmesh_utils.bmesh_linked_uv_islands(bm, uv):
        k = sum(f[tex] for f in island) / len(island) if tex else 1.0
        if abs(k - 1.0) < 1e-3:
            continue
        loops = [l for f in island for l in f.loops]
        c = sum((l[uv].uv for l in loops), Vector((0, 0))) / len(loops)
        for l in loops:
            l[uv].uv = c + (l[uv].uv - c) * k
    bmesh.update_edit_mesh(me)
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")


def _bake_nodes(made, image):
    for m in made.values():
        nt = m.node_tree
        n = nt.nodes.get("PK_target") or nt.nodes.new("ShaderNodeTexImage")
        n.name = "PK_target"
        n.image = image
        for other in nt.nodes:
            other.select = False
        n.select = True
        nt.nodes.active = n


def _route(made, channel):
    """Wire the material output to the BSDF (channel None) or to one value as emission."""
    for m in made.values():
        nt = m.node_tree
        out = nt.nodes["PK_out"]
        for l in list(out.inputs["Surface"].links):
            nt.links.remove(l)
        if channel is None:
            nt.links.new(nt.nodes["PK_bsdf"].outputs[0], out.inputs["Surface"])
            continue
        em = nt.nodes.get("PK_emit") or nt.nodes.new("ShaderNodeEmission")
        em.name = "PK_emit"
        for l in list(em.inputs["Color"].links):
            nt.links.remove(l)
        nt.links.new(nt.nodes[f"PK_{channel}"].outputs[0], em.inputs["Color"])
        nt.links.new(em.outputs[0], out.inputs["Surface"])


def bake(obj, made, out_dir, size=2048, samples=24):
    scene = bpy.context.scene
    scene.render.bake.margin = max(4, size // 256)
    scene.render.bake.use_selected_to_active = False
    scene.render.bake.use_clear = True
    if scene.world is None:
        scene.world = bpy.data.worlds.new("bake")
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    paths = {}
    for ch in CHANNELS:
        px = size if ch == "color" else max(512, size // 2)
        scene.render.bake.margin = max(4, px // 256)
        img = bpy.data.images.new(f"{obj.name}_{ch}", px, px, alpha=False)
        img.colorspace_settings.name = "sRGB" if ch == "color" else "Non-Color"
        _bake_nodes(made, img)
        if ch in ("color", "rough", "metal"):
            _route(made, ch)
            scene.cycles.samples = samples if ch == "color" else max(8, samples // 2)
            bpy.ops.object.bake(type="EMIT")
        elif ch == "normal":
            _route(made, None)
            scene.cycles.samples = samples * 2
            bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT")
        else:
            _route(made, None)
            scene.cycles.samples = samples * 3
            bpy.ops.object.bake(type="AO")
        path = os.path.join(out_dir, f"{obj.name}_{ch}.png")
        img.filepath_raw = path
        img.file_format = "PNG"
        img.save()
        paths[ch] = path
        print("baked", ch, flush=True)
    _route(made, None)
    return paths


def export_mesh(obj, builder, path):
    """Write the mesh as .cgm, in Unity space (y up, left-handed, front +z):
    b"CGM1", uint32 vertex count, index count, box count; per vertex 12 floats (position, normal,
    tangent xyzw, uv); uint32 indices; per collider box 6 floats (centre, size)."""
    me = obj.data.copy()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.calc_tangents(uvmap="atlas")
    uvl = me.uv_layers["atlas"].data
    verts = {}
    out_v, idx = [], []
    for poly in me.polygons:
        tri = []
        for li in poly.loop_indices:
            lp = me.loops[li]
            co = me.vertices[lp.vertex_index].co
            n, t, s, uv = lp.normal, lp.tangent, lp.bitangent_sign, uvl[li].uv
            rec = (-co.x, co.z, -co.y, -n.x, n.z, -n.y, -t.x, t.z, -t.y, -s, uv.x, uv.y)
            key = tuple(round(v, 5) for v in rec)
            i = verts.get(key)
            if i is None:
                i = verts[key] = len(out_v)
                out_v.append(rec)
            tri.append(i)
        idx += [tri[0], tri[2], tri[1]]  # the mirror into Unity space flips the winding
    bpy.data.meshes.remove(me)
    v = np.array(out_v, dtype="<f4")
    with open(path, "wb") as f:
        f.write(b"CGM1")
        f.write(struct.pack("<III", len(out_v), len(idx), len(builder.colliders)))
        f.write(v.tobytes())
        f.write(np.array(idx, dtype="<u4").tobytes())
        for lo, hi in builder.colliders:
            c = [(a + b) / 2 for a, b in zip(lo, hi)]
            s = [abs(b - a) for a, b in zip(lo, hi)]
            f.write(struct.pack("<6f", -c[0], c[2], -c[1], s[0], s[2], s[1]))
    return len(out_v), len(idx) // 3


def preview(obj, paths, out_png, views=((-38, 9), (142, 14)), res=900, samples=64):
    """Render the model with only its baked textures, the way the game will draw it."""
    scene = bpy.context.scene
    m = bpy.data.materials.new("preview")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")

    def tex(ch, srgb=False):
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = bpy.data.images.load(paths[ch], check_existing=False)
        n.image.colorspace_settings.name = "sRGB" if srgb else "Non-Color"
        return n

    col, ao = tex("color", True), tex("ao")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mats.G.by_id(mix.inputs, "Factor_Float").default_value = 0.8
    nt.links.new(col.outputs[0], mats.G.by_id(mix.inputs, "A_Color"))
    nt.links.new(ao.outputs[0], mats.G.by_id(mix.inputs, "B_Color"))
    nt.links.new(mats.G.by_id(mix.outputs, "Result_Color"), bsdf.inputs["Base Color"])
    nt.links.new(tex("rough").outputs[0], bsdf.inputs["Roughness"])
    nt.links.new(tex("metal").outputs[0], bsdf.inputs["Metallic"])
    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.uv_map = "atlas"
    nt.links.new(tex("normal").outputs[0], nm.inputs["Color"])
    nt.links.new(nm.outputs[0], bsdf.inputs["Normal"])
    obj.data.materials.clear()
    obj.data.materials.append(m)
    for p in obj.data.polygons:
        p.material_index = 0

    bb = [Vector(c) for c in obj.bound_box]
    lo = Vector((min(c.x for c in bb), min(c.y for c in bb), min(c.z for c in bb)))
    hi = Vector((max(c.x for c in bb), max(c.y for c in bb), max(c.z for c in bb)))
    centre, radius = (lo + hi) / 2, (hi - lo).length / 2

    def plane(name, size, loc, rot, color, rough):
        bpy.ops.mesh.primitive_plane_add(size=size, location=loc, rotation=rot)
        o = bpy.context.object
        pm = bpy.data.materials.new(name)
        pm.use_nodes = True
        b = next(n for n in pm.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        b.inputs["Base Color"].default_value = (*color, 1)
        b.inputs["Roughness"].default_value = rough
        o.data.materials.append(pm)
        return o

    plane("floor", 30, (0, 0, 0), (0, 0, 0), (0.16, 0.15, 0.14), 0.75)

    world = scene.world or bpy.data.worlds.new("w")
    scene.world = world
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.55, 0.6, 0.68, 1)
    bg.inputs[1].default_value = 0.3

    def light(kind, loc, energy, size, color=(1, 1, 1)):
        d = bpy.data.lights.new(kind, "AREA")
        d.energy, d.size, d.color = energy, size, color
        o = bpy.data.objects.new(kind, d)
        scene.collection.objects.link(o)
        o.location = loc
        o.rotation_euler = (centre - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        return o

    cam_d = bpy.data.cameras.new("cam")
    cam_d.lens = 50
    cam = bpy.data.objects.new("cam", cam_d)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.resolution_x = scene.render.resolution_y = res
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.view_settings.view_transform = "Standard"
    shots = []
    dist = radius / math.tan(cam_d.angle / 2) * 1.08
    for i, (az, el) in enumerate(views):
        a, e = math.radians(az), math.radians(el)
        d = Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
        cam.location = centre + d * dist
        cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
        side = Vector((d.y, -d.x, 0)).normalized()
        lamps = [light("key", centre + d * 2.2 + side * 2.4 + Vector((0, 0, 2.6)), 420 * radius, 2.5, (1.0, 0.93, 0.82)),
                 light("fill", centre + d * 2.0 - side * 2.6 + Vector((0, 0, 0.6)), 110 * radius, 3.0, (0.75, 0.85, 1.0))]
        scene.render.filepath = out_png.replace(".png", f"_{i}.png")
        bpy.ops.render.render(write_still=True)
        shots.append(scene.render.filepath)
        for l in lamps:
            bpy.data.objects.remove(l)
    return shots


def process(builder, out_dir, art_dir, size=2048, samples=24, wear=1.0, gpu=False, do_preview=True, views=None):
    os.makedirs(out_dir, exist_ok=True)
    # The mesh is written last and marks a finished bake (`props bundle` looks for it), so a bake that
    # stops half way never leaves an old mesh beside new maps.
    mesh_path = os.path.join(out_dir, f"{builder.name}.cgm")
    if os.path.exists(mesh_path):
        os.remove(mesh_path)
    setup_cycles(gpu)
    obj = builder.finish()
    made = assign_materials(obj, builder, wear, art_dir)
    unwrap(obj)
    paths = bake(obj, made, out_dir, size=size, samples=samples)
    # written under a temporary name and renamed last, after the previews, so it only exists for a finished bake
    partial = mesh_path + ".partial"
    nv, nt = export_mesh(obj, builder, partial)
    lo = [min(c[i] for c in obj.bound_box) for i in range(3)]
    hi = [max(c[i] for c in obj.bound_box) for i in range(3)]
    info = dict(name=builder.name, verts=nv, tris=nt, size=[round(h - l, 3) for l, h in zip(lo, hi)],
                lo=[round(x, 3) for x in lo], hi=[round(x, 3) for x in hi], block=builder.block,
                materials=builder.slots)
    with open(os.path.join(out_dir, f"{builder.name}.json"), "w") as f:
        json.dump(info, f, indent=1)
    print("mesh", info, flush=True)
    if do_preview:
        kw = {"views": views} if views else {}
        preview(obj, paths, os.path.join(out_dir, f"{builder.name}_preview.png"), **kw)
    os.replace(partial, mesh_path)
    return info
