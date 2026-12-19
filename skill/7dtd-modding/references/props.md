# Custom block models (props)

How to make new placeable models (arcade machines, casino tables, any furniture or equipment the game lacks)
that look like they belong in 7 Days to Die: built by script in Blender, worn down by a material stack, baked
to the same texture layout as the game's props, and packed into a Unity asset bundle the game loads the normal
way. The method comes from two sets that shipped in Contested Ground (15 arcade machines, 13 casino pieces)
and the defects their review rounds found. `7dtd-kit props --help` has the commands; this file has the order,
the bar and the traps.

Tools: Blender 4.2+ (bakes run on the CPU), the Unity editor at the game's exact version (`props bundle` reads
it from the game files, 2022.3.62f2 for V3.x) with Windows Build Support (Mono) and a signed-in Unity Hub, and
the Codex CLI signed in with ChatGPT for artwork. Ask the user before installing any of them.

## The bar

What the user asked for, and what made the sets pass:

- **Worn, not clean.** Chipped edges down to particle board or steel, scratches, peeling prints, rust, grime in
  crevices, drip streaks, dust on what faces up, dirt near the floor. Vary the `wear` level per model
  (0.9 to 1.4 was used) so a room of them isn't uniform. The first arcade pass was too dusty, the next too
  clean, and dust buried a glass top and a felt; look at every preview and tune.
- **Variety.** Ten or more distinct styles for a set, covering the common types (casino: reel slots, video
  slots, video poker, roulette, poker, blackjack, craps, a money wheel, plus a stool and a jackpot sign as
  dressing). Variants of one model differ in art and wear, not only colour.
- **Original.** Every game, brand and character is made up. Generated art drifts toward famous designs (a
  fighter came back looking like an existing game's character): look and regenerate.
- **Dead.** The shader is opaque with no emission: screens are dead dark glass, sometimes with a faint burned-in
  image; glass is left out or smashed (shards in the frame). Lights don't glow.
- **Game scale and layout.** One block is one metre; the front faces whoever places it; the model sits centred
  on its footprint, 300 to 4,100 triangles, one 2048 colour map (1024 for small things).

## Steps

### 1. Scope the set

Read the mod: its block naming, its `Config/blocks.xml` masters, whether it already has a props project (a
folder with `props.toml`). Check vanilla for anything close (`7dtd-kit vanilla search`). List every model with
its footprint in blocks (w x h x d), and agree the list with the user when it isn't obvious. Note extras you
plan that they didn't ask for (the casino set made slots drop the game's casino tokens) and say so in your
report. Done when every model has a name, a footprint and a one-line look.

### 2. Start the project

`7dtd-kit props new <mod>/PropGen --mod <mod>` writes `props.toml`, a `models/` package with a worked example
(`example.py`: front, recess, colliders, variants, block hints) and `art/jobs.tsv`. Read `example.py` before
writing a model. If the mod has a C# project, exclude the props folder from its compile list (the Unity editor
scripts are not mod code). Big bakes go to the work folder (`props models` prints it), not the repo.

### 3. Artwork

Write one prompt line per flat panel in `art/jobs.tsv` (name, aspect, description), then
`7dtd-kit props art art/jobs.tsv art/`. The kit adds the rules every prompt needs: flat, front-on, edge to edge,
freshly printed (the wear comes from the materials; weathered art gets worn twice), original. Codex runs in the
output folder, so keep private names out of its path. About 1-2 minutes per image, four at a time.

- Look at every image. Text came out legible on pay tables and the craps layout, but check the spelling.
- Where the model shows something through the art (slot reels behind a glass), ask for a plain black band and
  measure where it landed in the image; each glass put it somewhere else.
- Draw anything that must be exact with a script (Pillow, `uv run --with pillow`): roulette numbers and layout,
  wheel segments, playing cards, LED digits, score displays. Generated art gets these wrong.
- Keep the art in the repo as JPEG; no two runs draw the same picture.

Done when every panel a model names exists and you have looked at each one.

### 4. Models, quick bakes, scan

Write one module per model or family in `models/`. `build()` (or `build(variant)` with a `VARIANTS` list or
dict) returns a `propkit.build.Builder`. Then loop:

1. `7dtd-kit props build <project> <id> --quick` (1024 px, 8 samples, about a minute) and look at both previews.
2. `7dtd-kit props scan <project> --quick`. Fix every cluster in `largest`, rebuild, scan again. Check each
   `open_panels` entry too: a single face seen from both sides is invisible from one of them in game.

Done when each model reads right from both preview angles and the scan passes. Then
`7dtd-kit props build <project>` for full bakes (3 to 5 minutes each; run it in the background), and scan the
full bakes once more.

Model rules (`propkit/build.py` has the primitives: box, extrude, lathe, cyl, tube, rbox, bulge, surface):

- Name models (the Builder name) with letters, digits and `_` only (the game cuts a name at its last dot) and
  the mod's own prefix: the game pools block models by prefab name across
  every loaded mod, so two mods with an `exampleBox` would both get whichever loaded first.
- Metres; origin at the centre of the footprint on the floor; front faces -Y; +Z up. For an even-width
  multi-block keep the origin centred; the game centres the model (checked in game for 2- and 3-wide pieces).
- Faces are counter-clockwise seen from outside. The walls of an opening (screen recess, coin slot, chute)
  face into the opening, and something closes its back. This was the most common defect in both sets: inverted
  recess walls on seven arcade machines, pinball slingshot plates facing down, an open reel recess, a slit
  under a table rail. The scan finds all of them; your eye on the preview finds few.
- Art faces need art UVs (`art=` on quad/box/face, `cap_art` on extrude). A craps felt with none showed no art.
  Use `texel` > 1 on art faces and < 1 on undersides so the atlas spends pixels where players look.
- Image materials clamp at their edges. Set `wrap=True` for art that repeats (a reel strip that goes round);
  clamped reels smeared their edge symbol into a band.
- Colliders: one box per solid part, so shots don't stop in open air (a whack-a-mole with one tall box blocked
  shots across its deck). Covering a small open space (under a table, a claw machine's prize bay) is an
  accepted approximation.
- `b.block`: `dim` (MultiBlockDim), `title`, `wear`, `texture` (colour map size), `icon` (azimuth, elevation;
  raise elevation to ~38 for tables). Module-level `VIEWS` sets the preview angles.

Materials (`propkit/mats.py`): `b.material(key, kind=<preset>, ...)`. Presets: laminate, print, plexi,
paint_metal, metal, chrome, plastic, rubber, vinyl, felt, wood, screen. Overrides: `color`, `image` (file in
`art/`), `wrap`, `under` (what chips reveal: "board", "steel", a colour, or None), `chips`, `scratch`, `peel`,
`rust`, `dust`, `grime`, `fade`, `streaks`, `rough`, `metal`, `burn` (a faint image in a dead screen), `wear`
(this material relative to the model). Felt wants low dust and grime; dust hides whatever it covers.

### 5. Blocks, names, icons

Add blocks to `Config/blocks.xml` (template below), names to `Config/Localization.csv` with a shared prefix so
a creative-menu search finds the whole set ("Casino Slot Machine (...)"), then `7dtd-kit props icons <project>`
(160 px icons into `UIAtlases/ItemIconAtlas`, named by each block's CustomIcon) and look at them. Run
`7dtd-kit xml-check <mod>`. Done when the check is clean and every block has an icon you have seen.

```xml
<!-- hidden base: shared properties, no drops (children inherit each parent drop whose event and item they don't list) -->
<block name="myPropBase">
  <property name="CreativeMode" value="None"/>          <!-- never inherited: repeat it on every master -->
  <property name="DisplayType" value="blockMulti"/>
  <property name="Material" value="Mmetal_weak"/>
  <property name="Shape" value="ModelEntity"/>
  <property name="Model" value="@:Entities/Misc/block_missingPrefab.prefab"/>  <!-- a ModelEntity needs one -->
  <property name="ImposterDontBlock" value="true"/>
  <property name="ModelOffset" value="0,0,0"/>
  <property name="Place" value="TowardsPlacerInverted"/>  <!-- front (-Y in Blender) faces the placer -->
  <property name="OnlySimpleRotations" value="true"/>
  <property name="Path" value="solid"/>
  <property name="StabilitySupport" value="false"/>       <!-- true on anything that must hold a block on top -->
  <property name="WaterFlow" value="permitted"/>
  <property name="Group" value="Decor/Miscellaneous"/>
  <property name="FilterTags" value="MC_building,SC_decor"/>
</block>
<!-- one master per family: own drops and repair costs -->
<block name="myPropMachineMaster">
  <property name="Extends" value="myPropBase"/>
  <property name="CreativeMode" value="None"/>
  <property class="RepairItems"><property name="resourceScrapIron" value="10"/></property>
  <drop event="Harvest" name="terrStone" count="0" tool_category="Disassemble"/>
  <drop event="Harvest" name="resourceScrapIron" count="4,10" tag="salvageHarvest"/>
  <drop event="Destroy" name="resourceScrapIron" count="1,6"/>
  <drop event="Fall" name="scrapMetalPile" count="1" prob="0.75" stick_chance="1"/>  <!-- a block, not an item -->
</block>
<block name="myPropSlotRed">
  <property name="Extends" value="myPropMachineMaster"/>
  <property name="CreativeMode" value="Player"/>
  <property name="CustomIcon" value="myPropSlotRed"/>
  <property name="Model" value="#@modfolder:Resources/MyProps.unity3d?propSlotRed"/>  <!-- ?<Builder name> -->
  <property name="MultiBlockDim" value="1,2,1"/>
</block>
```

Put `Model` on the block element itself: `props bundle` and `props icons` only read a `Model` written directly
in a `<block>` in the mod's blocks.xml, not one set by a `<set>` patch or inherited through `Extends`.

Wooden things fall into `terrDestroyedWoodDebris`, metal ones into `scrapMetalPile`; a `Fall` drop of an item
(wood) drops nothing.

### 6. Bundle

`7dtd-kit props bundle <project> <BundleName>` packs exactly the models blocks.xml asks that bundle for and
refuses if any lacks a full bake. Give each set its own bundle so changing one set doesn't rebuild and
re-commit the other (the arcade bundle is 42 MB, the casino one 34 MB). The first build in a new work folder
imports everything and can take over ten minutes; later ones take about twenty seconds. Rebuilds from the same
bakes are not byte-identical, so keep the bundle you tested.

### 7. Test

At each level in `references/testing.md`, and report each:

1. `xml-check`, then `mod load-check`. A dedicated server looks each `Shape="New"` model up by name but doesn't
   draw it, so this proves the XML, the bundle path and the prefab names, not how the models look.
2. Place every block on a test server (`bridge call <inst> blocks_set`) and read the footprints back.
3. The agent client, every block, against a vanilla prop (a vending machine) beside it:
   - it renders with its art, faces the player who placed it, and the art isn't mirrored;
   - it is centred: vertical `Physics.Linecast` rays hit across the footprint and miss just past each edge;
   - each collider resolves to the block (`client_state` `looking_at`) and a hit damages it;
   - in a sealed room it darkens like the vanilla prop beside it;
   - a creative-menu search for the set's prefix shows each block once, with its icon, and no blank entries
     (those are masters missing `CreativeMode None`);
   - anything meant to stack (a sign on a row of machines) stays up on a free-standing row.

   Take screenshots of the set for the PR.
4. Review rounds find what the screenshots miss (both sets needed three to five). Tell each reviewer which
   approximations and design choices are deliberate, and get that brief right: a wrong brief produces false
   findings.

Not covered: macOS players (the bundle has Direct3D 11, Vulkan and OpenGL shaders, no Metal), and sound.

## How the bundle works

`props bundle` copies the kit's Unity project (`sdtdkit/props/unity`) into the work folder and runs
`PropBundle.Build` in batch mode. Each prefab copies the game's own prop layout: layer 16 (TerrainCollision),
tag `T_Block` (prefabs store the tag as an index, so `TagManager.asset` lists the game's tags in the game's
order), box colliders, one LOD, and `UpdateLightOnAllMaterials`. A model with several colliders puts each on a
child carrying `RootTransformRefParent` pointing at the root; without it, hits on those children never reached
the block. The `Assets/Game` classes are empty stand-ins: a component in a bundle resolves by class name, so
the game supplies its real one.

The game's prop shader can't go in a mod bundle, so the bundle carries its own (`Prop.shader`, named by
`shader` in props.toml). The game sets `_MacroAO` on each block model from its block's sunlight; the shader
scales ambient and reflections by it, with `_IndoorLight` 0.12 left at zero sunlight, which matched the vanilla
vending machine indoors (1.34x vs 1.36x brightening between the same two light levels). Textures: colour DXT1,
normal BC5, roughness/metallic/occlusion packed in one BC7 map.

On Linux with Unity Hub as a Flatpak, the licence lives inside its sandbox, so the kit starts the editor there
(work folders under /tmp are invisible to it) and stops waiting once the log says the editor exited; the
`unity` CLI's own sign-in fails on KWallet. `tools.unity` replaces all of that and is run as given: an editor
path, or a whole command (`flatpak run --command=<editor> com.unity.UnityHub`).
