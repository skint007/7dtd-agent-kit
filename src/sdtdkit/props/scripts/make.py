"""Build one model from a props project: geometry, worn materials, baked textures, mesh, preview.

    blender -b --factory-startup --python-exit-code 1 -P make.py -- <models dir> <module[:variant]> --out <dir>
        [--art <dir>] [--size N] [--samples N] [--gpu] [--no-preview] [--blend]

`7dtd-kit props build` runs this. <models dir> is a package of modules, each with a build() (or
build(variant)) that returns a propkit.build.Builder. The bake lands in <out>/<builder name>/.
"""
import argparse
import importlib
import json
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)

import bpy  # noqa: E402

from propkit import bake  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("models")
ap.add_argument("model")
ap.add_argument("--art", default=None)
ap.add_argument("--out", required=True)
ap.add_argument("--size", type=int, default=0, help="colour map size; 0 takes the model's block['texture'] or 2048")
ap.add_argument("--samples", type=int, default=16)
ap.add_argument("--gpu", action="store_true")
ap.add_argument("--no-preview", action="store_true")
ap.add_argument("--blend", action="store_true", help="also save the .blend for a look by hand")
args = ap.parse_args(sys.argv[sys.argv.index("--") + 1:])

models = os.path.abspath(args.models)
sys.path.insert(0, os.path.dirname(models))
package = os.path.basename(models)

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)

modname, _, variant = args.model.partition(":")
mod = importlib.import_module(f"{package}.{modname}")
b = mod.build(variant) if variant else mod.build()
if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", b.name):
    # the game drops everything after the last dot when it looks a model up, and pools models by that name
    sys.exit(f"Model name {b.name!r}: use letters, digits and _ only, starting with a letter.")
size = args.size or int(b.block.get("texture", 2048))
out = os.path.join(args.out, b.name)
info = bake.process(b, out, args.art or os.path.join(os.path.dirname(models), "art"), size=size, samples=args.samples,
                    wear=b.block.get("wear", 1.0), gpu=args.gpu, do_preview=not args.no_preview,
                    views=getattr(mod, "VIEWS", None))
if args.blend:
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(out, f"{b.name}.blend"))
info["id"] = args.model
info["dir"] = out
info["texture"] = size
info["previews"] = [] if args.no_preview else [os.path.join(out, f"{b.name}_preview_{i}.png")
                                               for i in range(len(getattr(mod, "VIEWS", None) or (0, 0)))]
print("PROPKIT_DONE " + json.dumps(info, default=list), flush=True)
