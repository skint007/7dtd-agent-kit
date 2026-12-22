# Engine facts (checked against v3.4 decompiled code)

Re-check with `7dtd-kit decompile type <Type> --member <name>` on another version.

## Mods and XML

- A mod is a folder with `ModInfo.xml` in V2 form (`<xml><Name value=.../><DisplayName .../><Version .../></xml>`);
  the legacy `<ModInfo>` form is refused. Mods load from `<user data>/Mods`, then `<game>/Mods`, each in folder
  name order. That order is Mono's invariant-culture compare, not plain text order. Case and hyphens only break
  ties, so `0_TFP_Harmony` loads before `0-SCore`, and `A_B` before `A-B`.
- The game reads `ModInfo.xml` as UTF-8 unless it starts with a byte order mark, and ignores the declared
  `encoding`. It must be XML 1.0. A Version is 2 to 4 whole numbers, each at most 2147483647; anything else
  only logs a warning and counts as no version.
- A dedicated server's `UserDataFolder` from the config file is applied before mods load, so `<UserDataFolder>/Mods`
  works for per-server mods.
- XML patches (`Config/<file>.xml`) run in mod load order; ops: append, prepend, insertAfter, insertBefore,
  remove, set, setattribute, removeattribute, csv (op add|remove, delim, wildcards on remove), conditional,
  include. A patch "did not apply" exactly when its xpath matches nothing. Attributes use `removeattribute`, not
  `remove`.
- Localization is `Config/Localization.csv` (a `.txt` is ignored). New items/blocks without a key show their raw name.
- Items and blocks: `<property name="Extends" value="parent" param1="excluded,props"/>` copies the parent's
  properties (never `CreativeMode`); effect groups (stats, triggered effects) are NOT inherited. Entity classes
  `extends="parent"` (with `ignore="..."`) copy properties and effect groups.
- Drops with `Extends`: per event, the child keeps its own drops and also gets every parent drop of that event
  whose item it doesn't list (`Block.CopyDroppedFrom`; `<dropextendsoff/>` stops it). A child's Harvest drop of
  `resourceScrapIron` doesn't stop the parent's Destroy drop of it. Give masters a drop-free base and full lists of
  their own. A `Fall` drop must be a block (`scrapMetalPile`, `terrDestroyedWoodDebris`); an item drops nothing.
- `StabilitySupport false` (vanilla vending machines too) holds nothing above: a block set on top vanishes unless
  a wall beside it gives support. Stability is stored at placement, so re-place the blocks underneath after
  changing it.
- Even-width multi-blocks (`MultiBlockDim 2,1,1`) put the parent at the higher cell: x from parent-1 to parent;
  3 wide is parent-1 to parent+1.
- Custom classes named in XML need their namespace if they have one (`MyMod.MyBlock, MyMod`).
- The shipped Assembly-CSharp is publicized: override protected members as `public override`. Global types
  like `Faction` and `Waypoint` exist; don't reuse those names. `System.ReadOnlySpan` is unavailable to net48 mod builds.
- DLL mods need EasyAntiCheat off in the client. Servers with DLL mods run with `EACEnabled false`.

## World, chunks and AI

- Chunks are lit by `ChunkManager.task_Lighting`, which loops `Players.Count * 2` times: no players, no lighting.
  Collision meshes need lit neighbours, and `Entity.CanUpdateEntity` needs collision meshes, so on an empty
  dedicated server nothing ticks. The AgentBridge anchor counts as a player for this.
- `World.EntityActivityUpdate` sets `EntityAlive.aiActiveScale` only near players (returns early with none); with
  scale 0 the AI never updates.
- A* pathing grids exist ~76x76 around each player plus areas an AI asks for with `AstarManager.AddLocation` /
  `AddLocationLine` (each lasts 4 s). An NPC far from players gets no path unless its task asks.
- A finished path from `PathFinderThread` is applied while any task runs unless a task's `IsPathUsageBlocked`
  refuses it. To stop an NPC for good call `PathFinderThread.Instance.RemovePathsFor(id)` as well as
  `moveHelper.Stop()`.
- Dynamic spawns despawn when no player is near (`EntityAlive.CheckDespawn`); entities in chunks without
  colliders and no player around are unloaded.
- `GameManager.updateTimeOfDay` does nothing on a dedicated server with no players: the clock stops.
- Headless servers never run the lighting pass, so block stability reads 0 everywhere until a stability pass
  runs (`bridge stability`). Compare against the author's own blocks as a control.
- `GameManager.SetBlocksRPC` from a server with no player id runs as the host's local player; on a listen
  server a bed placed that way becomes the host's spawn point.
- Clients are trusted: any client's `NetPackageTileEntity` overwrites a container, `NetPackageModifyCVar` sets
  cvars on any entity. Container locks live in `LockManager`; `TileEntity.IsUserAccessing` is only a local UI flag.
- NPC equipment isn't synced over the network by default; XUi bindings resolve before the local player exists.

## World generation and prefabs

- The generator ignores prefabs with no `Tags`. Wilderness POIs need `wilderness` in Tags; vanilla adds
  `DuplicateRepeatDistance` 2000 and a `RoadExit` POI marker in front of the entrance.
- `rwgmixer.xml` `prefab_spawn_adjust ... min_count` only raises a prefab's score until it has that many; it is
  not a guarantee. Very wide prefabs (over ~150) are refused by most tiles.
- Town lots (`POISpawn` markers in street tiles) take a prefab exactly their size, either way round: the lot sizes
  are `Marker.MarkerSizes`, 25x25, 42x42, 60x60 and 100x100 (v3.5). Only districts with `spawn_custom_size_prefabs`
  in rwgmixer.xml (`rural`, `forest_rural`) take anything from the next lot size down + 1 up to the lot, and
  wilderness POIs go on open ground at any size. So a 48x58 commercial POI is never placed: pad it to 60x60.
  Vanilla pads every town POI that way (330 at 42x42, 204 at 60x60). `poi lint` errors on it.
- A lot whose marker has tags only takes a prefab with one of them in Tags. Every country-town lot is tagged
  `nodiagonal` or `diagonal`, so a country-town POI needs `nodiagonal` (vanilla: "countrytown, nodiagonal");
  residential cul-de-sac lots take `culdesac`. Only the tag `has` keeps a prefab out of untagged lots.
- `YOffset` is minus the number of ground layers at the prefab's border; missing it leaves a POI sitting proud.
- The game's POI list (`GetPOIPrefabs`) only holds prefabs with quest tags; `GetAllPrefabs` has all of them.
- The `.tts` stores only multi-block parents; the game re-adds children on load and overwrites those cells.
  Footprint: x from -(dx/2) to round(dx/2+0.1)-1, same for z, y 0..dy-1, then turned with the block's rotation.
- `new Prefab().Load(location)` then `RotateY(true, rotation)` matches world generation exactly.
- Prefabs must sit in `<mod>/Prefabs/...` (capital P: Linux servers are case-sensitive).
- Block triggers live in the `.tts` tail after the tile entities: int16 count, then per record int16 length,
  int32 x/y/z, and a `BlockTrigger` (uint16 version 5, byte NeedsTriggered, byte-counted TriggersIndices,
  TriggeredByIndices and TriggeredValues, then bools ExcludeIcon, UseOrForMultipleTriggers, Unlock). Channels
  are also fired by `TriggerVolumeTriggers` and heard by `SleeperVolumeTriggeredBy` in the prefab XML.
- Only classes with `AllowBlockTriggers` keep a record: doors (`CompositeTileEntity` with `TEFeatureDoor`,
  `PoweredDoor`), lights, `TrapDoor`, `ActivateSingle` (key racks), `ActivateSwitch` (power switches), `Activate`
  (push buttons), hazards, `TriggerDowngrade`, quest generators. A door fired by a record whose `Unlock` is set
  is unlocked, then toggled open; without `Unlock` it only toggles (a locked door stays locked but swings).
  Vanilla gates doors with `keyRackWood01` / `keyRackBoxMetal01` (single use, activation distance 2) and
  `powerSwitch01/02` (works at once unless something fires it, i.e. a generator powers it); the door is
  locked (meta 4) and the source carries Unlock. Both mount like cabinets: rotation r has the back to S/W/N/E.
- Block rotation 0-3 turns a block clockwise seen from above (south -> west -> north -> east), but models don't
  share a front: each faces its own way at rotation 0 (most north; toilets, ATMs, oldChair1, clocks, beds
  south; booth benches east). blocks.xml `Place` (BlockPlacementTowardsPlacer*) turns a block toward the player
  placing it: TowardsPlacer gives rotation 0 to a player standing south (front south), TowardsPlacerInverted
  rotation 2 (front north), TowardsPlacer90 rotation 1 (front east). Without `Place` the game says nothing; the
  kit measures fronts from vanilla POIs (`poi facing`). Vehicles break both rules: every one is TowardsPlacer,
  yet at rotation 0 cars, vans, trucks and buses face north (the backhoe west), checked by render.

## Rotations (blocks)

Yaw 0-3 are quarter turns clockwise seen from above. Rail-only shapes (`catwalkV2RailOnly`, `railing`): 0 = rail
on the cell's south (-z) edge, 1 west, 2 north, 3 east; a corner piece at rotation r covers edges r-1 and r.
The catwalk plates with rails built in are different pieces, not turns of one: `catwalkV2RailSingle` (one edge,
north at 0), `catwalkV2Rail` (both long edges), `catwalkV2RailCorner` (north and east at 0); `shapes.edges` /
`shapes.rot_edges` read this from the mesh.
`steelShapes:pole` sits in a cell corner: 0 = south-west, then clockwise. Stairs: 0 climbs south, 1 west, 2 north,
3 east. When unsure, render it (`poi render`) or count what vanilla POIs do; don't guess.

## Logs

- Server: `<instance>/logs/server.log`. Client: `<user data>/logs/output_log_client__*.txt` (inside the Proton
  prefix under Linux+Proton).
- `XML patch for "<file>" from mod "<mod>" did not apply: ...`, `[MODS] Failed ...` and `EXC` lines naming the
  mod or something it adds are the ones that matter.
