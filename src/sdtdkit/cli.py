"""`7dtd-kit` command line. Every command prints JSON so agents can read it directly."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from . import config as cfgmod


def _out(obj, code: int = 0):
    print(json.dumps(obj, indent=2, default=str))
    sys.exit(code)


def _kv(pairs: list[str] | None) -> dict:
    out = {}
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"Expected key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k.strip()] = v.strip()
    return out


# --- handlers ---------------------------------------------------------------------------------

def cmd_status(a):
    from . import setup
    _out(setup.status())


def cmd_version(a):
    from . import versions
    _out(versions.report(cfgmod.load(), force=True))


def cmd_setup_detect(a):
    from . import detect
    _out(detect.detect(deep=not a.quick, project_dir=Path(a.project).resolve() if a.project else Path.cwd()))


def cmd_setup_write(a):
    from . import setup
    _out(setup.write(_kv(a.set), from_detect=a.accept_detected))


def cmd_server(a):
    from . import server
    cfg = cfgmod.load()
    sub = a.server_cmd
    if sub == "list":
        _out(server.list_instances(cfg))
    if sub == "create":
        _out(server.create(cfg, a.name, world=a.world, seed=a.seed, size=a.size, settings=_kv(a.set),
                           eos=False if a.no_eos else None))
    if sub == "configure":
        _out(server.configure(cfg, a.name, _kv(a.set)))
    if sub == "start":
        _out(server.start(cfg, a.name, a.mod, fresh=a.fresh, wait=not a.no_wait, timeout=a.timeout))
    if sub == "wait":
        _out(server.wait_ready(cfg, a.name, a.timeout))
    if sub == "stop":
        _out(server.stop(cfg, a.name))
    if sub == "status":
        _out(server.status(cfg, a.name))
    if sub == "delete":
        _out(server.delete(cfg, a.name))
    if sub == "console":
        _out(server.console(cfg, a.name, a.commands, quiet=a.quiet, max_wait=a.max_wait, min_wait=a.min_wait))
    if sub == "log":
        _out(server.log(cfg, a.name, tail=a.tail, problems_only=a.problems, grep=a.grep, include_noise=a.noise,
                        previous=a.previous))
    if sub == "install":
        _out(server.install(Path(a.dir), branch=a.branch, steamcmd=cfg.tool("steamcmd"), work_dir=cfg.work_dir))


def cmd_mod(a):
    from . import mods
    cfg = cfgmod.load()
    if a.mod_cmd == "info":
        _out(mods.mod_info(Path(a.path)))
    if a.mod_cmd == "deploy":
        if a.to == "client":
            _out(mods.deploy_to_client(cfg, Path(a.path), force=a.force))
        from . import server
        inst = server.Instance(cfg, a.to)
        inst.state()
        _out(mods.deploy(cfg, Path(a.path), inst.mods_dir, force=a.force))
    if a.mod_cmd == "load-check":
        _out(mods.load_check(cfg, [Path(p) for p in a.paths], instance=a.instance, world=a.world,
                             timeout=a.timeout, keep_running=a.keep_running))


def cmd_client(a):
    from . import agentclient, client
    cfg = cfgmod.load()
    if a.client_cmd == "status":
        _out({**client.status(cfg), "agent_client": agentclient.status(cfg)})
    if a.client_cmd == "launch":
        w, h = (int(x) for x in a.size.lower().split("x"))
        _out(agentclient.launch(cfg, hidden=not a.visible, width=w, height=h, sound=a.sound))
    if a.client_cmd == "play":
        _out(agentclient.play(cfg, world=a.world, name=a.name, fresh=a.fresh, connect=a.connect, hidden=not a.visible))
    if a.client_cmd == "shot":
        _out(agentclient.screenshot(cfg, a.out))
    if a.client_cmd == "stop":
        _out(agentclient.stop(cfg))
    if a.client_cmd == "log":
        _out(client.log(cfg, tail=a.tail, problems_only=a.problems, grep=a.grep, include_noise=a.noise))


def cmd_xml(a):
    from . import xmlcheck
    cfg = cfgmod.load()
    res = xmlcheck.check_mod(cfg, Path(a.path))
    _out(res, 0 if res["ok"] else 1)


def cmd_vanilla(a):
    from . import vanilla
    cfg = cfgmod.load()
    if a.vanilla_cmd == "get":
        _out(vanilla.get(cfg, a.kind, a.name, resolved=not a.raw, mods=a.mod))
    if a.vanilla_cmd == "search":
        _out(vanilla.search(cfg, a.query, kind=a.kind, limit=a.limit, mods=a.mod))
    if a.vanilla_cmd == "where-used":
        _out(vanilla.where_used(cfg, a.name, limit=a.limit))
    if a.vanilla_cmd == "loot":
        _out(vanilla.loot_sources(cfg, a.name, limit=a.limit))
    if a.vanilla_cmd == "files":
        _out(vanilla.files(cfg))


def cmd_decompile(a):
    from . import decompile
    cfg = cfgmod.load()
    if a.dec_cmd == "type":
        _out(decompile.type_source(cfg, a.type, assembly=a.assembly, member=a.member))
    if a.dec_cmd == "search":
        _out(decompile.search(cfg, a.pattern, assembly=a.assembly, limit=a.limit))
    if a.dec_cmd == "all":
        _out(decompile.decompile_all(cfg, assembly=a.assembly))
    if a.dec_cmd == "path":
        _out(decompile.cache_path(cfg, a.assembly))


def _params(args: list[str] | None) -> dict:
    """Bridge params as one JSON object, or key=value pairs (values parsed as JSON when they parse:
    pos=[1,2,3] count=2 class=zombieBoe). Pairs survive shells that mangle quotes, like Windows PowerShell 5.1."""
    if not args:
        return {}
    if len(args) == 1 and args[0].lstrip().startswith("{"):
        return json.loads(args[0])
    out = {}
    for a in args:
        if "=" not in a:
            raise SystemExit(f"Expected key=value or one JSON object, got {a!r}")
        k, v = a.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def cmd_bridge(a):
    from . import bridge
    cfg = cfgmod.load()
    if a.bridge_cmd == "call":
        params = _params(a.params)
        _out(bridge.call(cfg, a.target, a.method, params, timeout=a.timeout))
    if a.bridge_cmd == "install":
        _out(bridge.install(cfg, a.to, force=a.force))
    if a.bridge_cmd == "wait":
        params = _params(a.params)
        value = json.loads(a.value) if a.value is not None else None
        _out(bridge.wait_until(cfg, a.target, a.method, params, a.path, a.op, value, timeout=a.timeout))


def cmd_poi(a):
    from . import poi
    from .poi import catalog
    cfg = cfgmod.load()
    if a.poi_cmd == "info":
        _out(poi.info(cfg, a.prefab, with_census=not a.no_census))
    if a.poi_cmd == "tier-spec":
        _out(poi.tier_spec(cfg, a.tier, refresh=a.refresh))
    if a.poi_cmd == "compare":
        _out(poi.compare(cfg, a.prefab, a.tier))
    if a.poi_cmd == "lint":
        res = poi.lint(cfg, a.path)
        _out(res, 0 if res["ok"] else 1)
    if a.poi_cmd == "edit":
        _out(poi.edit(cfg, a.operation, a.src, a.out, a.extra))
    if a.poi_cmd == "render":
        _out(poi.render(cfg, a.prefab, a.out, a.options))
    if a.poi_cmd == "mesh":
        from .poi import mesh
        import signal

        def stopped(*_):                # a job runner's timeout: leave through mesh.make's clean-up, once
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
            sys.exit(143)
        signal.signal(signal.SIGTERM, stopped)
        res = mesh.make(cfg, a.prefabs, a.out, timeout=a.timeout)
        _out(res, 0 if res["ok"] else 1)
    if a.poi_cmd == "design":
        res = poi.design(cfg, a.prefab, a.tier, refresh=a.refresh)
        _out(res, 1 if any(f["severity"] == "error" for f in res["findings"]) else 0)
    if a.poi_cmd == "shape":
        _out(catalog.shape_report(cfg, a.shape, a.render))
    if a.poi_cmd == "shapes":
        if a.rebuild:
            _out(catalog.build(cfg))
        else:
            _out(catalog.shape_list(cfg, a.search, a.category, a.where, a.limit))
    if a.poi_cmd == "palette":
        _out(catalog.palette(cfg, a.theme, a.part))
    if a.poi_cmd == "schemes":
        _out(catalog.schemes(cfg, a.theme, a.material, a.limit))
    if a.poi_cmd == "pack":
        from .poi import pack
        res = pack.compare(cfg, a.prefabs)
        _out(res)
    if a.poi_cmd == "examples":
        _out(catalog.examples(cfg, a.block, a.render, pick=a.pick))
    if a.poi_cmd == "parts":
        _out(catalog.parts(cfg, a.search))
    if a.poi_cmd == "config":
        _out(poi.config(cfg))
    if a.poi_cmd == "facing":
        from .poi import facing
        if a.rebuild:
            _out(facing.build(cfg))
        elif a.block:
            _out(facing.report(cfg, a.block, a.render))
        else:
            raise SystemExit("Give a block name, or --rebuild to re-measure the table from vanilla.")


def cmd_props(a):
    from . import props
    cfg = cfgmod.load()
    c = a.props_cmd
    if c == "new":
        _out(props.new(a.dir, a.mod, a.shader))
    if c == "models":
        proj = props.project(a.project)
        _out({"models": props.models(proj), "blocks": props.blocks(proj), "work": str(props._work(cfg, proj, a.work))})
    if c == "build":
        res = props.build(cfg, a.project, a.models or None, work=a.work, quick=a.quick, samples=a.samples, size=a.size,
                          gpu=a.gpu)
        _out(res, 0 if res["ok"] else 1)
    if c == "scan":
        res = props.scan(cfg, a.path, a.models or None, work=a.work, quick=a.quick, max_cm2=a.max_cm2)
        _out(res, 0 if res["ok"] else 1)
    if c == "icons":
        res = props.icons(cfg, a.project, a.models or None, work=a.work, az=a.az, el=a.el, out=a.out)
        _out(res, 0 if res["ok"] else 1)
    if c == "bundle":
        res = props.bundle(cfg, a.project, a.name, work=a.work, timeout=a.timeout)
        _out(res, 0 if res["ok"] else 1)
    if c == "art":
        res = props.art(cfg, a.jobs, a.out, parallel=a.parallel, only=a.only, force=a.force)
        _out(res, 0 if res["ok"] else 1)


def cmd_mcp(a):
    from . import mcp_server
    mcp_server.main()


def cmd_skill(a):
    from . import setup
    _out(setup.install_skill(a.target, a.dest))


# --- parser -----------------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="7dtd-kit", description="Agent tooling for 7 Days to Die modding.")
    p.add_argument("--version", action="version", version=__version__)
    sp = p.add_subparsers(dest="cmd", required=True)

    sp.add_parser("status", help="Is setup done and does the config still point at real folders?").set_defaults(fn=cmd_status)
    sp.add_parser("version", help="This kit's version, whether a newer one is out (checks GitHub now), what changed, "
                  "and whether the installed skill or bridge mod is behind").set_defaults(fn=cmd_version)

    s = sp.add_parser("setup", help="Find the game automatically, then save confirmed paths").add_subparsers(dest="setup_cmd", required=True)
    d = s.add_parser("detect", help="Print what was found, with evidence and confidence. Writes nothing.")
    d.add_argument("--quick", action="store_true", help="Skip the disk search for a steamcmd server install")
    d.add_argument("--project", help="Folder to search for mod folders (default: current folder)")
    d.set_defaults(fn=cmd_setup_detect)
    w = s.add_parser("write", help="Save config. Use --accept-detected and/or --set key=value overrides.")
    w.add_argument("--set", nargs="*", metavar="KEY=VALUE", help=f"Keys: {', '.join(cfgmod.PATH_KEYS + ['client_kind'] + ['tools.' + t for t in cfgmod.TOOL_KEYS])}")
    w.add_argument("--accept-detected", action="store_true", help="Start from what detect finds")
    w.set_defaults(fn=cmd_setup_write)

    srv = sp.add_parser("server", help="Throwaway dedicated-server instances").add_subparsers(dest="server_cmd", required=True)
    srv.add_parser("list").set_defaults(fn=cmd_server)
    c = srv.add_parser("create", help="New instance with its own ports, saves and Mods folder")
    c.add_argument("name")
    c.add_argument("--world", default="Navezgane", help="Navezgane, a Pregen world, a generated world's name, or RWG")
    c.add_argument("--seed")
    c.add_argument("--size", type=int)
    c.add_argument("--set", nargs="*", metavar="Property=value", help="Any serverconfig.xml property")
    c.add_argument("--no-eos", action="store_true", help="Start without Epic Online Services (default on Windows)")
    c.set_defaults(fn=cmd_server)
    c = srv.add_parser("configure", help="Change serverconfig properties of a stopped instance")
    c.add_argument("name")
    c.add_argument("--set", nargs="+", metavar="Property=value", required=True)
    c.set_defaults(fn=cmd_server)
    c = srv.add_parser("start")
    c.add_argument("name")
    c.add_argument("--mod", action="append", default=[], help="Mod folder to deploy into this instance first (repeatable)")
    c.add_argument("--fresh", action="store_true", help="Delete this instance's save first")
    c.add_argument("--no-wait", action="store_true")
    c.add_argument("--timeout", type=float, default=900)
    c.set_defaults(fn=cmd_server)
    c = srv.add_parser("wait")
    c.add_argument("name")
    c.add_argument("--timeout", type=float, default=900)
    c.set_defaults(fn=cmd_server)
    for n in ("stop", "status", "delete"):
        c = srv.add_parser(n)
        c.add_argument("name")
        c.set_defaults(fn=cmd_server)
    c = srv.add_parser("console", help="Run console commands over telnet")
    c.add_argument("name")
    c.add_argument("commands", nargs="+")
    c.add_argument("--quiet", type=float, default=0.8, help="Seconds of silence that end a command's output")
    c.add_argument("--max-wait", type=float, default=30)
    c.add_argument("--min-wait", type=float, default=0.0)
    c.set_defaults(fn=cmd_server)
    c = srv.add_parser("log")
    c.add_argument("name")
    c.add_argument("--tail", type=int, default=80)
    c.add_argument("--problems", action="store_true", help="Only warnings and errors, deduplicated")
    c.add_argument("--grep")
    c.add_argument("--noise", action="store_true", help="Keep known harmless lines")
    c.add_argument("--previous", action="store_true", help="The log of the run before this one")
    c.set_defaults(fn=cmd_server)
    c = srv.add_parser("install", help="Install/update the dedicated server with steamcmd")
    c.add_argument("--dir", required=True)
    c.add_argument("--branch", help="Steam beta branch, to match an experimental client")
    c.set_defaults(fn=cmd_server)

    m = sp.add_parser("mod", help="Mod folders").add_subparsers(dest="mod_cmd", required=True)
    c = m.add_parser("info")
    c.add_argument("path")
    c.set_defaults(fn=cmd_mod)
    c = m.add_parser("deploy", help="Copy a mod into the game client's Mods (--to client) or an instance (--to <name>)")
    c.add_argument("path")
    c.add_argument("--to", required=True)
    c.add_argument("--force", action="store_true", help="Replace a copy the kit did not deploy or that changed since")
    c.set_defaults(fn=cmd_mod)
    c = m.add_parser("load-check", help="Boot a throwaway server with these mods and report load errors")
    c.add_argument("paths", nargs="+")
    c.add_argument("--instance", help="Keep using this instance name (default: a new throwaway one)")
    c.add_argument("--world", default="Navezgane")
    c.add_argument("--timeout", type=float, default=900)
    c.add_argument("--keep-running", action="store_true")
    c.set_defaults(fn=cmd_mod)

    cl = sp.add_parser("client", help="The game client: running state and logs").add_subparsers(dest="client_cmd", required=True)
    cl.add_parser("status", help="The player's game and the agent client").set_defaults(fn=cmd_client)
    c = cl.add_parser("launch", help="Start the agent's own client (hidden by default; own saves and settings)")
    c.add_argument("--visible", action="store_true", help="Show the window instead of a headless gamescope")
    c.add_argument("--sound", action="store_true", help="Let it play sound (muted by default)")
    c.add_argument("--size", default="1280x720")
    c.set_defaults(fn=cmd_client)
    c = cl.add_parser("play", help="Agent client: launch if needed, load a world or join a server, spawn")
    c.add_argument("--world", default="Navezgane")
    c.add_argument("--name", default="AgentTest", help="Save name")
    c.add_argument("--fresh", action="store_true", help="Delete that save first")
    c.add_argument("--connect", help="An instance name or host:port to join instead of a local game")
    c.add_argument("--visible", action="store_true")
    c.set_defaults(fn=cmd_client)
    c = cl.add_parser("shot", help="Screenshot the agent client to a PNG")
    c.add_argument("out", nargs="?")
    c.set_defaults(fn=cmd_client)
    cl.add_parser("stop", help="Quit the agent client").set_defaults(fn=cmd_client)
    c = cl.add_parser("log")
    c.add_argument("--tail", type=int, default=80)
    c.add_argument("--problems", action="store_true")
    c.add_argument("--grep")
    c.add_argument("--noise", action="store_true")
    c.set_defaults(fn=cmd_client)

    c = sp.add_parser("xml-check", help="Check a mod's XML patches against the game's own config files")
    c.add_argument("path")
    c.set_defaults(fn=cmd_xml)

    v = sp.add_parser("vanilla", help="Look up the game's XML data (items, blocks, loot, recipes...)").add_subparsers(dest="vanilla_cmd", required=True)
    c = v.add_parser("get", help="One entry, with Extends inheritance resolved")
    c.add_argument("kind", help="item, block, entity, buff, recipe, loot, quest, ... or a config file name")
    c.add_argument("name")
    c.add_argument("--raw", action="store_true", help="Do not resolve Extends")
    c.add_argument("--mod", action="append", default=[], help="Apply this mod's XML patches first (repeatable)")
    c.set_defaults(fn=cmd_vanilla)
    c = v.add_parser("search", help="Find entries whose name or properties match a regex")
    c.add_argument("query")
    c.add_argument("--kind")
    c.add_argument("--limit", type=int, default=40)
    c.add_argument("--mod", action="append", default=[])
    c.set_defaults(fn=cmd_vanilla)
    c = v.add_parser("where-used", help="Every config element that mentions a name")
    c.add_argument("name")
    c.add_argument("--limit", type=int, default=60)
    c.set_defaults(fn=cmd_vanilla)
    c = v.add_parser("loot", help="Which loot groups and containers can drop an item, with weights")
    c.add_argument("name")
    c.add_argument("--limit", type=int, default=40)
    c.set_defaults(fn=cmd_vanilla)
    v.add_parser("files", help="List the game's config files").set_defaults(fn=cmd_vanilla)

    dc = sp.add_parser("decompile", help="Decompiled game source, cached per game build").add_subparsers(dest="dec_cmd", required=True)
    c = dc.add_parser("type", help="Source of one type (nested types work: Outer+Inner or Outer.Inner)")
    c.add_argument("type")
    c.add_argument("--member", help="Only members whose name matches this regex")
    c.add_argument("--assembly", default="Assembly-CSharp")
    c.set_defaults(fn=cmd_decompile)
    c = dc.add_parser("search", help="Regex search over the whole decompiled assembly")
    c.add_argument("pattern")
    c.add_argument("--assembly", default="Assembly-CSharp")
    c.add_argument("--limit", type=int, default=60)
    c.set_defaults(fn=cmd_decompile)
    c = dc.add_parser("all", help="Decompile the whole assembly into the cache now (takes a few minutes)")
    c.add_argument("--assembly", default="Assembly-CSharp")
    c.set_defaults(fn=cmd_decompile)
    c = dc.add_parser("path", help="Where the decompiled project for this game build lives")
    c.add_argument("--assembly", default="Assembly-CSharp")
    c.set_defaults(fn=cmd_decompile)

    br = sp.add_parser("bridge", help="The AgentBridge mod inside a running game").add_subparsers(dest="bridge_cmd", required=True)
    c = br.add_parser("call", help="Call a bridge method: target is an instance name or 'client'")
    c.add_argument("target")
    c.add_argument("method", help="help, info, console, entities, entity, spawn, anchor_add, blocks_get, inspect, ...")
    c.add_argument("params", nargs="*", help='JSON object (\'{"command": "lp"}\') or key=value pairs (command=lp pos=[1,2,3])')
    c.add_argument("--timeout", type=float, default=30)
    c.set_defaults(fn=cmd_bridge)
    c = br.add_parser("install", help="Install the bridge into the client (--to client) or an instance")
    c.add_argument("--to", required=True)
    c.add_argument("--force", action="store_true")
    c.set_defaults(fn=cmd_bridge)
    c = br.add_parser("wait", help="Poll a method until result[path] <op> value")
    c.add_argument("target")
    c.add_argument("method")
    c.add_argument("params", nargs="*")
    c.add_argument("--path", required=True)
    c.add_argument("--op", default="truthy", choices=["==", "!=", ">", "<", "contains", "truthy", "falsy"])
    c.add_argument("--value", help="JSON value to compare with")
    c.add_argument("--timeout", type=float, default=60)
    c.set_defaults(fn=cmd_bridge)

    po = sp.add_parser("poi", help="Prefabs: inspect, tier specs and build palettes from vanilla, shapes, parts, lint, design checks, edit passes, renders").add_subparsers(dest="poi_cmd", required=True)
    c = po.add_parser("info", help="Properties and block census of a prefab (path or name)")
    c.add_argument("prefab")
    c.add_argument("--no-census", action="store_true")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("tier-spec", help="What vanilla POIs of a DifficultyTier look like")
    c.add_argument("tier", type=int)
    c.add_argument("--refresh", action="store_true")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("compare", help="A prefab against vanilla POIs of its tier")
    c.add_argument("prefab")
    c.add_argument("--tier", type=int)
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("lint", help="Check a POI mod folder or prefab")
    c.add_argument("path")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("edit", help="Run an edit pass: strip-sleepers, unlock-doors, remove-traps, remove-loot, rebalance-sleepers, blend-terrain, weather")
    c.add_argument("operation")
    c.add_argument("src")
    c.add_argument("out", help="Fresh output base path (no extension)")
    c.add_argument("extra", nargs=argparse.REMAINDER)
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("design", help="Design checks against vanilla: chairs/desks, wall furniture, stairs, false floors, "
                                     "banded paint on columns, loot room enclosure, gated doors, props facing the wall, "
                                     "seats facing away from tables, fridge access, bathroom stalls, medicine cabinet height, "
                                     "props, doors, windows and sinks that miss a wall or counter that isn't a full block, "
                                     "indoor park benches, duplicate appliances, picture density, stair landings, fence gaps, sleeper pacing, "
                                     "terrain seams, raised parking stripes, exterior wear, and detail (share of plain cubes per part of the "
                                     "building, shapes in use, window trim)")
    c.add_argument("prefab")
    c.add_argument("--tier", type=int)
    c.add_argument("--refresh", action="store_true", help="Re-measure the vanilla band (cached per game build and measuring code)")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("palette", help="What vanilla builds each part of a building from (materials, shapes, paints, props), "
                                      "by theme: outside walls and their top and bottom courses, inside walls, floors, "
                                      "ceilings, roofs, the lot")
    c.add_argument("theme", nargs="?", default="all", help="residential, commercial, industrial, downtown, rural ... (default all)")
    c.add_argument("--part", help="One part only: wall_out, wall_out_top, wall_out_base, wall_in, wall_in_top, "
                                  "wall_in_base, floor, ceiling, roof, lot")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("schemes", help="How vanilla finishes the outside of a theme's buildings: wall materials and "
                                      "paints per POI, with the bottom course and roof, and how much is bare concrete")
    c.add_argument("theme", nargs="?", default="all", help="residential, commercial, industrial, downtown, rural ... (default all)")
    c.add_argument("--material", help="Only POIs whose main or second wall finish is this material (wood, brick, corrugatedMetal...)")
    c.add_argument("--limit", type=int, default=40)
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("pack", help="A pack of POIs side by side: their outside finishes, and whether they look alike "
                                   "from the street, against random packs of vanilla POIs of the same themes")
    c.add_argument("prefabs", nargs="+", help="Prefab names, paths, or folders (every *.tts under them)")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("shape", help="One block shape: its size and where it sits in its cell, how vanilla uses it (what "
                                    "stands on each side, which part of a building, which POIs), and the rotation for "
                                    "each usual placement")
    c.add_argument("shape", help="A shape (crown) or a block (woodShapes:crown)")
    c.add_argument("--render", metavar="PNG", help="Render it at rotations 0-3 in front of a wall")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("shapes", help="List the game's ~2,500 block shapes by how often vanilla POIs use them")
    c.add_argument("--search", help="Text in the shape's name")
    c.add_argument("--category", help="The game's shape category: Trim, Wedge, Windows, Round, Deco, Square, Poles, "
                                      "Catwalks, Stairs, Destruction ...")
    c.add_argument("--where", help="Shapes vanilla uses in one part of a building (see palette --part)")
    c.add_argument("--limit", type=int, default=60)
    c.add_argument("--rebuild", action="store_true", help="Re-measure shape geometry from the installed game (needs uv)")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("examples", help="Vanilla POIs that use a block or shape, where in each, and a close-up render")
    c.add_argument("block")
    c.add_argument("--render", metavar="PNG", help="Render the place in the POI that uses it most (needs uv + blender)")
    c.add_argument("--pick", type=int, default=0, help="Render example N instead of the first")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("parts", help="The game's ready-made parts (porches, sheds, rooftop clutter, signs, fences, "
                                    "doorways) that Builder.stamp copies into a prefab")
    c.add_argument("search", nargs="?")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("facing", help="Which way a prop faces at rotation 0 (props don't share a front), the rotation "
                                     "for each side, and a render of rotations 0-3")
    c.add_argument("block", nargs="?")
    c.add_argument("--render", metavar="PNG", help="Render the block at rotations 0-3, seen from the south")
    c.add_argument("--rebuild", action="store_true", help="Re-measure the fronts table from the installed game's POIs")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("config", help="The folder holding blocks.xml, shapes.xml and painting.xml as the game builds "
                                     "them with the mods in SDTDKIT_MODS (what the POI scripts read)")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("mesh", help="Build the distant mesh (<name>.mesh, what the game shows from far away) with the "
                                   "agent's hidden game client, and put it beside the prefab")
    c.add_argument("prefabs", nargs="+", help="Prefab names, paths, or folders (every *.tts under them)")
    c.add_argument("--out", metavar="DIR", help="Put the .mesh files here instead (needed for the game's own prefabs)")
    c.add_argument("--timeout", type=float, default=120, help="Seconds to wait for each prefab")
    c.set_defaults(fn=cmd_poi)
    c = po.add_parser("render", help="Textured PNG render with the game's models (needs uv + blender)")
    c.add_argument("prefab")
    c.add_argument("out")
    c.add_argument("options", nargs=argparse.REMAINDER, help="--ymax N --from deg --pitch deg --zoom f --size WxH ...")
    c.set_defaults(fn=cmd_poi)

    pr = sp.add_parser("props", help="Custom block models: Blender build + worn bakes, culled-face scan, icons, Unity "
                                     "bundle, generated artwork (see the skill's references/props.md)").add_subparsers(
        dest="props_cmd", required=True)
    c = pr.add_parser("new", help="Start a props project for a mod (props.toml, models package, art prompts)")
    c.add_argument("dir")
    c.add_argument("--mod", required=True, help="The mod folder (has ModInfo.xml)")
    c.add_argument("--shader", help="Shader name inside the bundles (default <Mod>/Prop)")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("models", help="Models the project defines and the blocks that use bundle models")
    c.add_argument("project")
    c.add_argument("--work")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("build", help="Bake models with Blender (all, or the ids given)")
    c.add_argument("project")
    c.add_argument("models", nargs="*", help="module or module:variant ids (`props models` lists them)")
    c.add_argument("--quick", action="store_true", help="1024 px, 8 samples, into <work>/quick: for looking, not shipping")
    c.add_argument("--samples", type=int)
    c.add_argument("--size", type=int, help="Colour map size (default: the model's block['texture'] or 2048)")
    c.add_argument("--gpu", action="store_true", help="Try the GPU (HIP crashed on the bevel/AO nodes; CPU is the default)")
    c.add_argument("--work", help="Work folder for bakes (default from props.toml, else the kit's work_dir/props/...)")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("scan", help="Faces players would see from behind (holes in game) in finished bakes")
    c.add_argument("path", help="A props project, or a bake folder")
    c.add_argument("models", nargs="*", help="Bake folder names (Builder names) to scan; default all")
    c.add_argument("--quick", action="store_true", help="Scan the quick bakes")
    c.add_argument("--max-cm2", type=float, default=4.0, help="Fail a model with this much flagged area (default 4 cm2)")
    c.add_argument("--work")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("icons", help="160 px block icons from full bakes into the mod's UIAtlases/ItemIconAtlas")
    c.add_argument("project")
    c.add_argument("models", nargs="*", help="Bake folder names; default every model blocks.xml uses")
    c.add_argument("--az", type=float, help="Camera azimuth (default the model's block['icon'] or -35)")
    c.add_argument("--el", type=float, help="Camera elevation (default the model's block['icon'] or 18)")
    c.add_argument("--out", help="Write one icon here instead of the atlas")
    c.add_argument("--work")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("bundle", help="Pack full bakes into <mod>/Resources/<name>.unity3d with the game's Unity version")
    c.add_argument("project")
    c.add_argument("name", help="Bundle name as blocks.xml uses it (#@modfolder:Resources/<name>.unity3d?<model>)")
    c.add_argument("--timeout", type=float, default=2400)
    c.add_argument("--work")
    c.set_defaults(fn=cmd_props)
    c = pr.add_parser("art", help="Generate panel artwork with Codex image generation from a TSV of prompts")
    c.add_argument("jobs", help="TSV: name<TAB>aspect<TAB>description per line")
    c.add_argument("out", help="Folder for the images (its path is sent to the image service)")
    c.add_argument("--only", nargs="+", help="Only these names")
    c.add_argument("--force", action="store_true", help="Remake images that exist")
    c.add_argument("--parallel", type=int, default=4)
    c.set_defaults(fn=cmd_props)

    sk = sp.add_parser("install-skill", help="Copy the agent skill into Claude Code / Codex / a folder")
    sk.add_argument("target", choices=["claude", "codex", "opencode", "agents", "dir"],
                    help="claude: $CLAUDE_CONFIG_DIR/skills or ~/.claude/skills; codex/opencode/agents: ~/.agents/skills")
    sk.add_argument("--dest", help="Folder when target is dir")
    sk.set_defaults(fn=cmd_skill)

    sp.add_parser("mcp", help="Run as an MCP server over stdio").set_defaults(fn=cmd_mcp)
    return p


def main(argv: list[str] | None = None):
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
    except cfgmod.NotConfigured as e:
        _out({"error": "not_configured", "message": str(e)}, 2)
    except Exception as e:  # every module raises plain-language errors; show them as JSON
        if type(e).__name__ in ("ServerError", "ModError", "ConsoleError", "KitError", "DecompileError", "VanillaError", "BridgeError", "PrefabError", "ClientError", "PropsError"):
            _out({"error": type(e).__name__, "message": str(e)}, 1)
        raise


if __name__ == "__main__":
    main()
