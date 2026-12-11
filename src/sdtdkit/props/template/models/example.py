"""A worked example: a steel parcel drop box, 1 x 1 x 1 block. Copy it to start a model.

Conventions (propkit.build): metres, origin at the centre of the block footprint on the floor, front faces -Y,
+Z up. Faces are counter-clockwise seen from outside; the walls of an opening face INTO the opening. Give
every model a wear level and a texture size in b.block, colliders that follow the shape (one box per
solid part, none over open space a player would shoot through), and art only where a picture belongs.
"""
from propkit import parts
from propkit.build import Builder

VARIANTS = ["blue", "green"]  # one model per entry: ids example:blue, example:green

COLOURS = {"blue": (0.05, 0.12, 0.30), "green": (0.06, 0.20, 0.10)}


def build(variant="blue"):
    # the bake folder and the model name in blocks.xml. The game pools block models by this name across every
    # loaded mod, so start it with the mod's own prefix.
    b = Builder(f"__PREFIX__DropBox{variant.title()}")
    # dim: blocks.xml MultiBlockDim; wear scales every wear layer (0.9 tidy .. 1.4 wrecked; vary it per model);
    # texture: colour map size; icon: (azimuth, elevation) of the icon camera
    b.block = dict(dim=(1, 1, 1), title="Parcel Drop Box", wear=1.15 if variant == "blue" else 1.3,
                   texture=1024, icon=(-35, 18))

    # Materials: a preset `kind` from propkit.mats.PRESETS plus overrides. Wear layers (chips down to the `under`
    # layer, scratches, rust, grime, dust, floor dirt) come from the preset and are scaled by b.block["wear"].
    b.material("body", kind="paint_metal", color=COLOURS[variant])
    b.material("dark", kind="paint_metal", color=(0.03, 0.03, 0.03), rust=0.7)
    b.material("steel", kind="metal")
    # without art yet, the label is plain paper; after `props art`, use: kind="print", image="example_label.png"
    b.material("label", kind="print", color=(0.85, 0.82, 0.72), under="board")

    w, d = 0.46, 0.46  # half width x, half depth y
    # body: extruded side outline, front lower than back so the lid slopes toward the player. Edge i runs from
    # point i to i+1; edge 3 is the front, left out here and built below with an opening in it.
    profile = [(-d, 0.12), (d, 0.12), (d, 1.0), (-d, 0.9)]  # (y, z), counter-clockwise seen from +x
    b.extrude(profile, -w, w, "body", skip_edges=(3,))
    for x in (-w + 0.05, w - 0.05):
        for y in (-d + 0.05, d - 0.05):
            b.box((x - 0.03, y - 0.03, 0.0), (x + 0.03, y + 0.03, 0.12), "dark", skip="T")

    # The front panel in its own frame: x across, y up the panel, z out of it toward the player.
    with b.surface((-d, 0.12), (-d, 0.9)) as h:
        x0, x1, y0, y1, depth = -0.3, 0.3, 0.5, 0.62, 0.12  # the chute opening
        parts.frame(b, (-w, 0), (w, h), (x0, y0), (x1, y1), "body")
        # the chute's walls face INTO the opening and its back closes it, so it is solid from every angle
        b.quad((x0, y1, 0), (x0, y0, 0), (x0, y0, -depth), (x0, y1, -depth), "dark", texel=0.5)  # left wall, faces +x
        b.quad((x1, y0, 0), (x1, y1, 0), (x1, y1, -depth), (x1, y0, -depth), "dark", texel=0.5)  # right wall, faces -x
        b.quad((x0, y0, 0), (x1, y0, 0), (x1, y0, -depth), (x0, y0, -depth), "dark", texel=0.5)  # floor, faces up
        b.quad((x1, y1, 0), (x0, y1, 0), (x0, y1, -depth), (x1, y1, -depth), "dark", texel=0.5)  # roof, faces down
        b.quad((x0, y0, -depth), (x1, y0, -depth), (x1, y1, -depth), (x0, y1, -depth), "dark", texel=0.5)  # back
        # a steel flap over the chute, and a label below it. art=True maps the whole image onto the quad;
        # texel > 1 gives visible art more of the texture atlas than plain paint gets.
        b.box((x0 - 0.02, y1, 0.0), (x1 + 0.02, y1 + 0.04, 0.02), "steel", skip="D")
        b.quad((-0.2, 0.18, 0.001), (0.2, 0.18, 0.001), (0.2, 0.38, 0.001), (-0.2, 0.38, 0.001), "label", art=True,
               texel=2.0)

    # one box for the whole thing, legs included: the 12 cm gap under the body is too low to shoot through
    b.collider((-w, -d, 0.0), (w, d, 1.0))
    return b
