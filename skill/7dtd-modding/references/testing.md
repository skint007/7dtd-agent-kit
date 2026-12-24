# Testing with server instances and the AgentBridge

## Instances

`7dtd-kit server create <name> [--world Navezgane|Pregen06k01|RWG --seed s --size 6144] [--set Prop=value ...]`
makes an isolated server: own ports, saves, generated worlds and `data/Mods`. It shares the server install and
also loads every mod in the install's own `Mods` folder (`server status` lists them as
`shared_mods_loaded_by_every_instance`); account for those when reading results.

- `server start <name> --mod <folder> [--fresh]` deploys the mods (and the AgentBridge), boots, and returns when
  the world is up (`StartGame done`), with loaded mods and deduplicated log problems. `--fresh` deletes the save:
  use it whenever leftovers from an earlier run could change the result (placed prefabs, moved entities).
- `server console <name> "cmd" ...` returns each command's own output separate from log lines. `acknowledged:
  false` means the server never ran it: still loading, or the command was dropped (retry).
- `server log <name> --problems` / `--grep <regex>`; known harmless noise (telnet disconnects, shader errors on
  a GPU-less server, EOS warnings) is filtered.
- `server stop <name>` shuts down cleanly. Stop what you start.
- RWG worlds take minutes to generate the first time; the default timeout is 900 s.

## AgentBridge

Every instance loads the AgentBridge mod (unless created with bridge off). `7dtd-kit bridge call <instance>
<method> '<json params>'`; `help` lists methods. Useful ones:

- `info`, `players`, `entities {class, near, radius}`, `entity {id}` (AI tasks running, attack target, path,
  buffs, cvars, held item, `can_update`, `ai_active_scale`)
- `console {command}`: any console command, including a mod's own. Works in the client too (it has no telnet).
- `spawn {class, pos, count}` (held: never despawns), `remove`, `teleport`, `hold`
- `anchor_add {pos, view_dim, radius}`: see below
- `clock {run: true}` or `clock {set: "3 21:30"}`
- `blocks_get {min, max}`, `blocks_set {changes}`, `stability {min, max}`
- `prefab_place {name, x, z, rotation}`, `prefabs_near {pos}`
- `inspect {path}` / `call {path, args}`: read any member or call any method by path, e.g.
  `GameManager.Instance.World.worldTime` or
  `GameManager.Instance.World.Entities.dict[171].SetInvestigatePosition` with `[[x,y,z], 1200, true]`.
  Prefer this over writing a throwaway console command.
- `log_marker {text}`: put a marker in the log before a step, then grep the log from it.
- `bridge wait <instance> <method> '<params>' --path <dotted> --op <op> --value <json>` polls until a condition
  holds (an NPC reached a spot, a block changed).

## Headless servers and AI

With nobody connected, vanilla does not light chunks, so no collision meshes are built, `CanUpdateEntity` is
false and AI never runs; `aiActiveScale` stays 0, pathing grids only exist near players, the clock stops and
dynamic spawns despawn. An anchor fixes all of that for an area:

```
7dtd-kit bridge call t1 anchor_add '{"pos":[-300,67,200]}'
# wait ~10 s for chunks to load and light, then:
7dtd-kit bridge call t1 spawn '{"class":"zombieBoe","pos":[-300,70,200]}'
7dtd-kit bridge call t1 entity '{"id":171}'     # can_update true, ai_tasks_running ["EAIWander"]
```

Get ground height with `call {path: "GameManager.Instance.World.GetHeightAt", args: [x, z]}`. Still not covered
headless: anything that needs a real player (targeting players, player UI, inventory, quests), and client-side
rendering. Use the agent client for those (below), or say so in your report.

## The agent client (driving the game yourself)

`7dtd-kit client play [--fresh] [--connect <instance>|host:port]` starts the agent's own game client, gets into a
world and returns once the player has spawned with input working (~60 s cold, ~30 s to join a running instance).
On Linux it runs hidden in a headless gamescope, with its own Proton prefix and user data folder: its saves,
settings and the AgentBridge never touch the player's own game. On Windows the window shows. It loads the mods in
the game's own `Mods` folder, so deploy the mod under test there (or into an instance it joins). A local game runs
offline, so no lobby shows on the player's Steam account; to test with several players, join an instance.

Drive it with `7dtd-kit bridge call agent <method>`:

- `client_state` (in world, open windows, `player_input_enabled`, player position, health, held item, and
  `looking_at`: the block or entity under the crosshair)
- `walk_to {pos, run?}` walks with real movement and reports `walk_result` on `player`; `look_at {pos}`,
  `look {yaw, pitch}`, `player_teleport`, `glide` (scripted straight move, no collisions), `player_mode {god, fly}`
- `input {action, frames|seconds|hold}` presses any action as a key would (`input_actions` lists them: `Jump`,
  `Primary` (attack/use item), `Secondary`, `Activate` (E), `Reload`, `Inventory`, `InventorySlot1`..., GUI ones as
  `GUI.<name>`, `Permanent.Cancel` = Esc). With a window open the GUI set is active, so close windows with
  `Permanent.Cancel`, not `Inventory`.
- `ui_windows`, `ui_tree {window}` (elements with paths, text, `pressable`, `disabled`), `ui_press {window, path}`,
  `ui_set {window, path, value}` (scrollbars, text boxes, toggles), `ui_open {window, close?}`
- `7dtd-kit client shot <png>` then read the PNG to see the game. `7dtd-kit client stop` when done.

Recipes that held up when checking block models in the agent client:

- Turn off controller input right after spawning, or a pad the user is using for another game walks and punches
  the test player: `call {path: "InControl.InputManager.set_Enabled", args: [false]}`.
- Build test floors on the ground (a slab in the air collapses). In one `blocks_set` call, air set on cells a
  multi-block in the same call occupies removes that block: clear in one call, place in a second.
- Check colliders without aiming: `call {path: "UnityEngine.Physics.Linecast", args: [[a], [b]]}` returns whether
  anything is hit, with both points in physics space (world minus `inspect Origin.position`). Over concrete set on
  terrain a stale grass collider sits a few cm above the floor; end vertical rays ~0.35 m up.
- `bridge call agent screenshot {}` works where `client shot` to some folders fails; it returns the file to copy.
- `player_teleport`'s `look` takes yaw/pitch; aim at a point with `look_at`.
- Creative menu: `console cm`, `ui_open backpack`, `ui_press windowpaging windowPagingHeader/Creative`, then
  `ui_set creative windowCreative2/content/searchControls/rect/searchInput` to search.
- A mod copied into the agent client's own `data/Mods` loads ahead of the game's `Mods` copy for every session
  that uses the agent client. Check `client status` and running instances first, and remove the copy when done.

Joining a test server gives both sides at once: the server instance's bridge spawns and inspects entities while
the client sees and acts on them (no anchor needed: the joined player keeps the area active).

A fresh agent profile shows the game's EULA once; `client play` stops and says so. The player has accepted it for
their own copy: ask them, then scroll and accept it with `ui_set`/`ui_press` as the error message shows.

## The player's game client

- `client status`: running, newest log, mods it loaded, mods in its Mods folder.
- `client log --problems | --grep`: read after the user plays a test session. Ask them to note the time or do a
  specific action; with the bridge in the client, `log_marker` and `screenshot` work too.
- Under Linux the client may be the Windows build under Proton; its data and logs are inside the Proton prefix
  (setup found them).
