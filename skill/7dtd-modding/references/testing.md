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
rendering. Say so in your report.

## The game client

- `client status`: running, newest log, mods it loaded, mods in its Mods folder.
- `client log --problems | --grep`: read after the user plays a test session. Ask them to note the time or do a
  specific action; with the bridge in the client, `log_marker` and `screenshot` work too.
- Under Linux the client may be the Windows build under Proton; its data and logs are inside the Proton prefix
  (setup found them).
