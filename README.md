# 7dtd-agent-kit

Tools that let coding agents (Claude Code, Codex, anything that speaks MCP or runs a shell) build and test
7 Days to Die mods and POIs against the game you actually have installed, instead of guessing from memory.

It came out of watching agents mod the game: they hunted for the install every session, re-decompiled the game
into `/tmp`, wrote one-off XML checkers, guessed block rotations, and could not test anything that needed the
game running. AI never ran on a dedicated server with nobody connected, so the human became the test harness.
This kit turns those workarounds into tools.

| Piece | What it gives an agent |
|---|---|
| `7dtd-kit` CLI + MCP server | First-run setup that finds the game, isolated dedicated-server instances, a telnet console that separates command output from log noise, log reading, mod deploy and load checks, offline XML patch checks, vanilla data lookup, cached decompiles, POI tools (tier specs, a build palette and shape catalogue measured from vanilla, design checks, renders), custom block models (scripted Blender models with worn baked textures, packed into a Unity asset bundle) |
| AgentBridge mod | A localhost JSON API inside a running server or client: console, entities and AI state, spawning, blocks, prefab placement, stability, screenshots, reflection (read any member, call any method), activity anchors that make AI run on a server with no players, and client control (load or join a world, press any input action, walk, look, read and press UI) |
| `7dtd-modding` skill | When and how to use all of the above, the test ladder, and engine facts that cost earlier agents hours |

Tested with game V 3.4 (b10) on Linux (native dedicated server, Windows client under Proton, hidden agent client)
and Windows 11 (setup detection, steamcmd server install, load checks, instances, the bridge and AI anchors).
macOS is untested.

## Install

### Let your agent do it

Paste this to Claude Code, Codex or any agent that can run commands:

```text
Install 7dtd-agent-kit for me. Follow https://raw.githubusercontent.com/skint007/7dtd-agent-kit/main/AGENT_INSTALL.md
step by step. Ask me before installing anything system-wide, and confirm the game and server paths with me before
saving them.
```

It installs the CLI, the skill for whichever agent it is, the MCP server, runs first-time setup with you, and
offers the optional extras ([AGENT_INSTALL.md](AGENT_INSTALL.md) is what it follows).

### Or by hand

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/). Optional: a .NET SDK + `ilspycmd`
(`dotnet tool install -g ilspycmd`) for decompiling, `steamcmd` for installing a dedicated server, Blender for renders and block models; Unity (the game's version) and the
Codex CLI for block models.

```sh
uv tool install git+https://github.com/skint007/7dtd-agent-kit
7dtd-kit install-skill claude      # or: codex (also opencode; ~/.agents/skills), dir --dest <folder>
```

MCP (optional; the skill also works through the CLI):

```sh
claude mcp add 7dtd -- 7dtd-kit mcp            # Claude Code
# Codex: add to ~/.codex/config.toml
# [mcp_servers.7dtd]
# command = "7dtd-kit"
# args = ["mcp"]
```

## First run

Ask your agent to do something with the game. The skill makes it run `7dtd-kit status`, then
`7dtd-kit setup detect`, show you what it found (game, dedicated server, the game's data and log folders,
tools), ask you to confirm anything uncertain, and save it with `7dtd-kit setup write`. Or do it yourself:

```sh
7dtd-kit setup detect
7dtd-kit setup write --accept-detected --set server_dir="/path/to/7 Days to Die Dedicated Server"
7dtd-kit status
```

No dedicated server? `7dtd-kit server install --dir ~/7dtd-server` (steamcmd, anonymous login).

Config lives in `~/.config/7dtd-kit/config.toml` (`%APPDATA%\7dtd-kit` on Windows). A repo can add
`.7dtd-kit.toml` with per-mod settings:

```toml
[[mod]]
path = "my-mod"
exclude = ["Harmony", "build.sh"]   # left out when deploying
```

## Updating

Each version is listed in [CHANGELOG.md](CHANGELOG.md). `7dtd-kit version` shows the version you have, the
newest one, what changed in between and the command that updates your install (for a `uv tool install`, that
is `uv tool upgrade 7dtd-agent-kit`). After updating, run `7dtd-kit install-skill <agent>` again so the skill
matches, and start a new agent session so the MCP server reloads.

You don't have to remember to look: `7dtd-kit status`, which the skill runs at the start of every session,
mentions a newer kit when there is one, and flags a skill copy or an AgentBridge mod in the game that is older
than the kit. It reads `CHANGELOG.md` from GitHub at most once a day and nothing else is sent; set
`SDTDKIT_NO_UPDATE_CHECK=1` to turn it off.

## Commands

```sh
7dtd-kit xml-check ./my-mod                    # every patch applies, names exist, Localization.csv sane
7dtd-kit mod load-check ./my-mod               # boot a throwaway server with only this mod, report load errors
7dtd-kit server create t1 [--world RWG --seed x --size 6144] [--set GameDifficulty=3]
7dtd-kit server start t1 --mod ./my-mod --fresh
7dtd-kit server console t1 version "lp"
7dtd-kit server log t1 --problems
7dtd-kit bridge call t1 help
7dtd-kit bridge call t1 anchor_add '{"pos":[-300,67,200]}'
7dtd-kit bridge call t1 spawn '{"class":"zombieBoe","pos":[-300,70,200]}'
7dtd-kit bridge call t1 entity '{"id":171}'
7dtd-kit server stop t1
7dtd-kit mod deploy ./my-mod --to client       # refuses to overwrite copies it did not make
7dtd-kit client log --problems                 # after you play a test session
7dtd-kit vanilla search "lever action"
7dtd-kit vanilla get item gunHandgunT1Pistol   # Extends resolved, plus recipes, loot groups, traders, unlocks
7dtd-kit vanilla loot gunHandgunT1Pistol       # containers that can drop it, via which groups
7dtd-kit decompile type EntityAlive --member 'CheckDespawn|OnUpdateLive'
7dtd-kit decompile search 'Players\.list\.Count'
7dtd-kit poi tier-spec 3                       # what vanilla tier-3 POIs look like (sizes, sleepers, loot...)
7dtd-kit poi info bank_02
7dtd-kit poi lint ./my-poi-mod
7dtd-kit poi edit strip-sleepers bank_02 ./out/bank_02_base
7dtd-kit poi edit blend-terrain ./out/my_poi ./out/repaired  # blend paving edges at ground level
7dtd-kit poi render bank_02 bank.png --from 135 --pitch 35
7dtd-kit poi mesh MyMod/Prefabs/POIs       # distant meshes (.mesh), built by the agent's hidden game client
7dtd-kit poi design ./out/my_poi               # furniture, facing, stairs, traps, loot room, gated doors, paint, wear, plain-cube parts vs vanilla
7dtd-kit poi palette residential               # what vanilla builds each part of a building from (materials, shapes, paints, props)
7dtd-kit poi shape crown --render crown.png    # one of the ~2,500 shapes: geometry, vanilla neighbours, the rotation for each placement
7dtd-kit poi examples windowTrim --render w.png  # vanilla POIs that use a block, and a close-up of one
7dtd-kit poi parts porch                       # the game's ready-made parts, for Builder.stamp
7dtd-kit poi facing cntToilet03 --render t.png # which way a prop faces at rotation 0 (props don't share a front)
7dtd-kit props new ./my-mod/PropGen --mod ./my-mod   # a block-model project with a worked example
7dtd-kit props art ./my-mod/PropGen/art/jobs.tsv ./my-mod/PropGen/art   # panel artwork via Codex image generation
7dtd-kit props build ./my-mod/PropGen --quick  # Blender: geometry, worn materials, baked maps, previews
7dtd-kit props scan ./my-mod/PropGen --quick   # faces players would see from behind (holes in game)
7dtd-kit props build ./my-mod/PropGen          # full bakes (3-5 min each) for icons and the bundle
7dtd-kit props icons ./my-mod/PropGen          # after adding the blocks: 160 px icons into UIAtlases/ItemIconAtlas
7dtd-kit props bundle ./my-mod/PropGen MyProps # Unity: Resources/MyProps.unity3d with the blocks.xml models
```

Every command prints JSON. The MCP server exposes the same functions as tools (`setup_status`, `kit_version`, `server_start`,
`bridge_call`, `vanilla_get`, `poi_tier_spec`, ...).

## AgentBridge

Server instances made by the kit load it automatically. For the game client:
`7dtd-kit bridge install --to client` (then restart the game).

- Listens on `127.0.0.1` only, on a random port, and needs the bearer token from
  `<game user data>/AgentBridge/bridge.json`. Anyone who can read that file can run console commands and call
  game methods, so install it on test setups only.
- Like every DLL mod it needs EasyAntiCheat off in the client. Remove it before joining public servers.
- Anchors (`anchor_add`) patch three player-only engine paths so an area behaves as if a player stood there:
  chunk lighting (which gates collision meshes and entity updates), AI activity, and A* pathing grids.

Build it yourself: `dotnet build bridge/src -c Release -p:GameDir="/path/to/7 Days To Die"` (writes
`bridge/AgentBridge/AgentBridge.dll`).

## Driving the game client

`7dtd-kit client play [--connect <instance>]` starts the agent's own client, loads a world (or joins a kit server
instance), answers the spawn screen and returns when the player can move. On Linux it runs hidden in a headless
[gamescope](https://github.com/ValveSoftware/gamescope) with its own Proton prefix and user data folder, so it
never touches your saves or settings: nothing shows on your screen, and its sound goes to a silent PulseAudio/PipeWire sink (its own volume is set to 0 too). The agent then plays through the bridge:

```sh
7dtd-kit bridge call agent walk_to '{"pos":[-265,61,455]}'
7dtd-kit bridge call agent input '{"action":"Jump"}'
7dtd-kit bridge call agent input '{"action":"Inventory"}'
7dtd-kit bridge call agent ui_tree '{"window":"backpack"}'
7dtd-kit bridge call agent player          # position, health, what the crosshair is on
7dtd-kit client shot shot.png
7dtd-kit client stop
```

Input goes through the game's own action system (the same path as a key press), so a mod's key handling, UI and
client-side code run for real. One Steam account can only run the game once, so the agent client and your own
play session can't overlap. On Windows the client window shows (no hidden mode).

## Limits

- Sound and game feel still need a person.
- Headless anchors make AI think and path, but anything that needs a real player (player targeting, player UI,
  inventory, quests) still does not run without one.
- POI tools read and edit prefabs and check them; building geometry is still the prefab editor's or your
  scripts' job. The detail helpers cover the common assemblies (window trim, baseboards, crown, plinths,
  parapets, gable roofs, sidewalks, entrances and parking rows); the rest is `poi shape` plus `details.put_toward`.
- Block-model bundles carry Direct3D 11, Vulkan and OpenGL shaders: no macOS (Metal). Their shader is opaque, so
  screens and lights don't glow and there is no glass.

## License

MIT
