"""Custom block models ("props"): scripted Blender models with baked, worn textures, packed into a Unity asset
bundle the game loads like its own props. A props project is a folder with `props.toml`, a package of model
modules and its panel artwork; `new` writes one. See the skill's references/props.md."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..config import Config

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE / "scripts"
UNITY_TEMPLATE = HERE / "unity"
TEMPLATE = HERE / "template"
PROJECT_FILE = "props.toml"
MODEL_RE = re.compile(r"^#@modfolder:Resources/([^/?]+)\.unity3d\?(.+?)(?:\.prefab)?$")  # the game drops .prefab
FLATPAK_HUB = "com.unity.UnityHub"
UNITY_VERSION = r"(\d{4}\.\d+\.\d+[abfp]\d+)"  # 2022.3.62f2, 6000.7.0f1
ART_PROMPT = (
    "$imagegen Create one image and save it as ./{name}.png in the current directory (copy it there from wherever "
    "the tool writes it). Aspect ratio: {aspect}. {desc} Flat, front-on, print-ready 2D artwork only: no cabinet, "
    "no machine, no frame, no border, no perspective, no mockup, no drop shadow around the art; the artwork fills "
    "the entire image edge to edge. Clean freshly printed look, not weathered. Original fictional design: no real "
    "brands, logos or characters from existing games. Reply only with the saved path and pixel size.")


class PropsError(Exception):
    """A props command could not run; the message says what to do."""


# --- project --------------------------------------------------------------------------------------

def project(path: str | Path) -> dict:
    """Read a props project: props.toml in `path` (or `path` itself), with paths resolved."""
    p = Path(path).expanduser().resolve()
    f = p if p.is_file() else p / PROJECT_FILE
    if not f.is_file():
        raise PropsError(f"No {PROJECT_FILE} in {p}. Start one with `7dtd-kit props new <folder> --mod <mod folder>`.")
    with open(f, "rb") as fh:
        data = tomllib.load(fh)
    root = f.parent
    out = {"root": root, "file": f}
    for key, default in (("mod", ".."), ("models", "models"), ("art", "art")):
        out[key] = (root / data.get(key, default)).resolve()
    out["shader"] = data.get("shader") or "SdtdKitProps/Prop"
    out["work"] = (root / data["work"]).resolve() if data.get("work") else None
    if not (out["models"] / "__init__.py").is_file():
        raise PropsError(f"{out['models']} is not a package (no __init__.py).")
    return out


def _work(cfg: Config, proj: dict, work: str | None) -> Path:
    if work:
        w = Path(work).expanduser().resolve()
    elif proj["work"]:
        w = proj["work"]
    else:
        # the path hash keeps two checkouts of one mod (worktrees) from sharing, and shipping, each other's bakes
        tag = hashlib.sha1(str(proj["root"]).encode()).hexdigest()[:8]
        slug = re.sub(r"[^A-Za-z0-9]+", "-", f"{proj['mod'].name}-{proj['root'].name}").strip("-")
        w = cfg.work_dir / "props" / f"{slug}-{tag}"
    w.mkdir(parents=True, exist_ok=True)
    return w


def models(proj: dict) -> list[dict]:
    """Every model the project defines, read without Blender: each module in the models package with a build()
    gives one model, or one per entry of its VARIANTS list (`module:variant`)."""
    out = []
    for f in sorted(proj["models"].glob("*.py")):
        if f.name.startswith("_"):
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"), str(f))
        has_build = any(isinstance(n, ast.FunctionDef) and n.name == "build" for n in tree.body)
        if not has_build:
            continue
        variants = None
        for n in tree.body:
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
            if getattr(n, "value", None) is not None and any(isinstance(t, ast.Name) and t.id == "VARIANTS" for t in targets):
                try:
                    # a list of names, or a dict whose keys are the names (its values can be anything)
                    variants = ([ast.literal_eval(k) for k in n.value.keys] if isinstance(n.value, ast.Dict)
                                else list(ast.literal_eval(n.value)))
                except (ValueError, TypeError, SyntaxError):
                    raise PropsError(f"{f.name}: VARIANTS must be a literal list of names or a dict with literal "
                                     f"string keys (line {n.lineno}).") from None
        if variants:
            out += [{"id": f"{f.stem}:{v}", "module": f.stem, "variant": v} for v in variants]
        else:
            out.append({"id": f.stem, "module": f.stem, "variant": None})
    return out


def blocks(proj: dict, every: bool = False) -> list[dict]:
    """Blocks in the mod's Config/blocks.xml whose Model points into one of its bundles. every: all blocks, with
    `model` the resolved Model value (vanilla or none) where it isn't one of the mod's bundle models."""
    from lxml import etree
    xml = proj["mod"] / "Config" / "blocks.xml"
    if not xml.is_file():
        return []
    defs = []  # every <block> element: a name can be defined twice (conditional patches), both count
    found, excluded = {}, {}
    for b in etree.parse(str(xml)).iter("block"):
        props = {p.get("name"): p.get("value") for p in b.findall("property") if p.get("name")}
        defs.append((b.get("name"), props))
        found[b.get("name")] = props
        ext = next((p for p in b.findall("property") if p.get("name") == "Extends"), None)
        excluded[b.get("name")] = {x.strip() for x in (ext.get("param1") or "").split(",")} if ext is not None else set()

    def inherited(name, key, props=None, seen=()):
        """(value, resolved): Extends copies a parent's properties except those in its param1. resolved is False
        when the chain reaches a parent outside this file (a vanilla block), whose value the kit can't see."""
        props = props if props is not None else found.get(name)
        if props is None:
            return None, False
        if key in props or "Extends" not in props or name in seen or key in excluded.get(name, ()):
            return props.get(key), True
        return inherited(props["Extends"], key, None, (*seen, name))

    out = []
    for name, props in defs:
        m = MODEL_RE.match(props.get("Model") or "")
        if not m and every:
            out.append({"block": name, "bundle": None, "model": inherited(name, "Model", props)[0] or "",
                        "icon": inherited(name, "CustomIcon", props)[0] or name})
        if m:
            icon, sure = inherited(name, "CustomIcon", props)
            icon = icon or name
            # a name that would leave the icon folder; checked by `icons` for the blocks it renders
            safe = not re.search(r"[/\\:]", icon) and icon.strip(". ") != ""
            out.append({"block": name, "bundle": m.group(1), "model": m.group(2), "icon": icon, "icon_known": sure,
                        "icon_safe": safe,
                        "dim": inherited(name, "MultiBlockDim", props)[0]})
    return out


# --- tools ----------------------------------------------------------------------------------------

def _blender(cfg: Config) -> str:
    b = cfg.tool("blender") or shutil.which("blender")
    if not b:
        raise PropsError("Blender 4.2 or newer is needed (on PATH, or `7dtd-kit setup write --set tools.blender=<path>`).")
    return b


def _run_blender(cfg: Config, script: str, args: list[str], log: Path | None = None, timeout: float = 3600) -> tuple[int, str]:
    cmd = [_blender(cfg), "-b", "--factory-startup", "--python-exit-code", "1", "-P", str(SCRIPTS / script), "--", *args]
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    text = p.stdout + p.stderr
    if log:
        log.write_text(text, encoding="utf-8")
    return p.returncode, text


def _tagged(text: str, tag: str) -> list[dict]:
    return [json.loads(line[len(tag) + 1:]) for line in text.splitlines() if line.startswith(tag + " ")]


def _errors(text: str) -> list[str]:
    keep = [l for l in text.splitlines() if re.search(r"Error|Traceback|^\s+File |Exception", l)]
    return (keep or text.splitlines())[-15:]


def build(cfg: Config, path: str, names: list[str] | None = None, work: str | None = None, quick: bool = False,
          samples: int | None = None, size: int | None = None, gpu: bool = False) -> dict:
    """Bake models (all, or the ids given) into the work folder. quick: 1024 px, 8 samples (about a minute each)
    for checking shape and art; full bakes take 3-5 minutes each on the CPU."""
    proj = project(path)
    w = _work(cfg, proj, work)
    known = {m["id"]: m for m in models(proj)}
    want = list(dict.fromkeys(names or known))  # an id named twice is built once
    if not want:
        raise PropsError(f"No models in {proj['models']}: add a module with a build() function.")
    # a module with VARIANTS takes only its listed ids; one without may still take module:<anything> if its build()
    # accepts a variant (the kit can't see which names it knows)
    modules = {m["module"] for m in known.values()}
    with_variants = {m["module"] for m in known.values() if m["variant"] is not None}

    def selectable(n):
        mod, _, variant = n.partition(":")
        return n in known or (bool(variant) and mod in modules and mod not in with_variants)

    unknown = [n for n in want if not selectable(n)]
    if unknown:
        raise PropsError(f"Unknown model(s) {unknown}. Known: {sorted(known)}")
    out_dir = w / "quick" if quick else w
    done, failed, clashed = [], [], set()
    for mid in want:
        log = out_dir / (re.sub(r"[^A-Za-z0-9_.-]", "_", mid) + ".log")
        out_dir.mkdir(parents=True, exist_ok=True)
        args = [str(proj["models"]), mid, "--out", str(out_dir), "--art", str(proj["art"]),
                "--samples", str(samples or (8 if quick else 16))]
        if quick or size:
            args += ["--size", str(size or 1024)]
        if gpu:
            args.append("--gpu")
        code, text = _run_blender(cfg, "make.py", args, log)
        res = _tagged(text, "PROPKIT_DONE")
        clash = next((d for d in done if res and d["name"] == res[-1]["name"]), None)
        if code == 0 and res and res[-1]["name"] in clashed:
            (out_dir / res[-1]["name"] / f"{res[-1]['name']}.cgm").unlink(missing_ok=True)
            failed.append({"id": mid, "log": str(log), "errors": [f"Another id in this run also builds "
                                                                  f"{res[-1]['name']!r}; its mesh was removed."]})
        elif code == 0 and res and clash:
            clashed.add(clash["name"])
            # the second bake replaced the first one's files: neither is good, and the mesh goes so it can't ship
            (out_dir / clash["name"] / f"{clash['name']}.cgm").unlink(missing_ok=True)
            done.remove(clash)
            why = (f"{mid} and {clash['id']} both build a model named {clash['name']!r}, so one bake replaced the "
                   f"other and its mesh was removed. Give each its own Builder name and build both again.")
            failed += [{"id": clash["id"], "log": str(log), "errors": [why]}, {"id": mid, "log": str(log), "errors": [why]}]
        elif code == 0 and res:
            r = res[-1]
            done.append({k: r.get(k) for k in ("id", "name", "dir", "tris", "size", "texture", "previews", "block")})
        else:
            failed.append({"id": mid, "log": str(log), "errors": _errors(text)})
    for d in [d for d in done if not (Path(d["dir"]) / f"{d['name']}.cgm").is_file()]:
        done.remove(d)
        failed.append({"id": d["id"], "errors": [f"Its mesh is gone: a later bake in this run used the same name "
                                                 f"{d['name']!r} and failed. Give each its own Builder name."]})
    return {"ok": not failed, "work": str(w), "quick": quick, "built": done, "failed": failed,
            "next": "Look at every preview, then `props scan` the bakes before a full bake or a bundle."}


def _bake_dirs(cfg: Config, path: str | None, names: list[str] | None, work: str | None, quick: bool) -> list[Path]:
    dirs = []
    if path and (Path(path).expanduser() / PROJECT_FILE).is_file():
        proj = project(path)
        w = _work(cfg, proj, work)
        base = w / "quick" if quick else w
        for d in sorted(base.iterdir()) if base.is_dir() else []:
            if (d / f"{d.name}.cgm").is_file() and (not names or d.name in names):
                dirs.append(d)
        if names:
            missing = set(names) - {d.name for d in dirs}
            if missing:
                raise PropsError(f"No bake in {base} for {sorted(missing)} (bake folder names are the Builder names).")
    else:
        for n in ([path] if path else []) + list(names or []):
            d = Path(n).expanduser().resolve()
            if not (d / f"{d.name}.cgm").is_file():
                raise PropsError(f"{d} is not a bake folder (no {d.name}.cgm).")
            dirs.append(d)
    if not dirs:
        raise PropsError("Nothing to scan: no finished bakes found.")
    return dirs


def scan(cfg: Config, path: str | None = None, names: list[str] | None = None, work: str | None = None,
         quick: bool = False, max_cm2: float = 4.0) -> dict:
    """Find faces players would see from behind (holes in the game) in finished bakes. path: a props project
    (scans its bakes, or the named ones) or a bake folder. max_cm2 or more flagged in one model fails the scan."""
    dirs = _bake_dirs(cfg, path, names, work, quick)
    code, text = _run_blender(cfg, "scan.py", [str(d) for d in dirs], timeout=7200)
    res = _tagged(text, "PROPKIT_SCAN")
    if code != 0 or len(res) != len(dirs):
        raise PropsError("The scan failed:\n" + "\n".join(_errors(text)))
    # judged on the whole flagged area: a hole on a grid line splits into clusters that would each pass
    bad = [r["name"] for r in res if r["flagged_cm2"] >= max_cm2]
    return {"ok": not bad, "failing": bad, "models": res,
            "how_to_read": "`at` is the cluster centre in the model's Blender space (x right, y back, z up, metres); "
                           "`faces` is where its faces point now. A recess or opening wall must point into the "
                           "opening; a plate seen from above must point up. Fix the winding (face order, or the "
                           "quad's corner order) or close the gap, rebake and scan again. `open_panels` (never "
                           "failing) are single faces seen from both sides: each is invisible from one side in game, "
                           "so check it faces the side players see, or give it a back."}


def icons(cfg: Config, path: str, names: list[str] | None = None, work: str | None = None, az: float | None = None,
          el: float | None = None, out: str | None = None) -> dict:
    """Render 160 px block icons from finished bakes into the mod's UIAtlases/ItemIconAtlas, one per block that
    uses the model (named by its CustomIcon, else the block name). out: write a single icon there instead."""
    proj = project(path)
    w = _work(cfg, proj, work)
    uses = {}
    for b in blocks(proj):
        uses.setdefault(b["model"], []).append(b)
    todo = names or sorted(uses)
    # only the blocks of the models asked for: an unrelated block's problem doesn't stop these
    chosen = [b for b in blocks(proj) if b["model"] in todo]
    owners = {}  # by lower-case name: on Windows and macOS disks SlotIcon.png and slotIcon.png are one file
    for b in blocks(proj, every=True):  # a block on a vanilla model can own an icon name too
        if b["icon"].lower() in {c["icon"].lower() for c in chosen}:
            owners.setdefault(b["icon"].lower(), set()).add(b["model"])
    shared = {i: sorted(m) for i, m in owners.items() if len(m) > 1}
    if shared and not out:
        raise PropsError(f"Blocks with different models share an icon name: {shared}. Give each block its own "
                         f"CustomIcon (it is inherited through Extends).")
    unsafe = sorted(f"{b['block']}: {b['icon']!r}" for b in chosen if not b["icon_safe"])
    if unsafe and not out:
        raise PropsError(f"CustomIcon values that aren't plain file names: {unsafe}.")
    unknown_icon = sorted(b["block"] for b in chosen if not b["icon_known"])
    if unknown_icon and not out:
        raise PropsError(f"{unknown_icon} inherit through a block outside this mod's blocks.xml, so the icon the game "
                         f"shows may come from it. Set CustomIcon on each of these blocks.")
    if out and len(todo) != 1:
        raise PropsError("out= writes one icon: name exactly one model with it.")
    atlas = proj["mod"] / "UIAtlases" / "ItemIconAtlas"
    written, failed = [], []
    for model in todo:
        bake_dir = w / model
        if not (bake_dir / f"{model}.cgm").is_file():
            failed.append({"model": model, "error": f"no finished bake in {bake_dir}"})
            continue
        targets = ([Path(out).expanduser().resolve()] if out else
                   list(dict.fromkeys(atlas / f"{b['icon']}.png" for b in uses.get(model, []))))
        if not targets:
            failed.append({"model": model, "error": "no block in Config/blocks.xml uses this model; pass out="})
            continue
        first = targets[0]
        first.parent.mkdir(parents=True, exist_ok=True)
        extra = (["--az", str(az)] if az is not None else []) + (["--el", str(el)] if el is not None else [])
        code, text = _run_blender(cfg, "icon.py", [str(bake_dir), str(first), *extra])
        res = _tagged(text, "PROPKIT_ICON")
        if code != 0 or not res:
            failed.append({"model": model, "errors": _errors(text)})
            continue
        for t in targets[1:]:
            shutil.copy2(first, t)
        written.append({"model": model, "icons": [str(t) for t in targets], "az": res[-1]["az"], "el": res[-1]["el"]})
    if not written and not failed:
        failed.append({"error": "No block in Config/blocks.xml uses a bundle model yet: add the blocks first "
                                "(Model=\"#@modfolder:Resources/<Bundle>.unity3d?<model>\")."})
    return {"ok": not failed, "written": written, "failed": failed,
            "next": "Look at each icon: at 160 px the front must read. Tables and flat things want --el 35-40."}


# --- Unity ----------------------------------------------------------------------------------------

def unity_version(cfg: Config) -> str | None:
    """The Unity version the installed game was built with, from its data.unity3d / globalgamemanagers header."""
    for key in ("client_dir", "server_dir"):
        d = cfg.paths.get(key)
        if not d:
            continue
        for data in sorted([*Path(d).glob("*_Data"), *Path(d).glob("*.app/Contents/Resources/Data")]):
            for name in ("data.unity3d", "globalgamemanagers", "level0"):
                f = data / name
                if f.is_file():
                    with open(f, "rb") as fh:
                        m = re.search(UNITY_VERSION.encode(), fh.read(4096))
                    if m:
                        return m.group(1).decode()
    return None


def _unity_cmd(cfg: Config, version: str) -> tuple[list[str], bool, str]:
    """How to start the editor: (command, runs in the Unity Hub Flatpak, editor path)."""
    configured = cfg.tool("unity") or os.environ.get("UNITY")
    if configured:
        # used exactly as given: a path, or a whole command ("flatpak run --command=<editor> com.unity.UnityHub")
        if Path(configured).expanduser().is_file():
            return [str(Path(configured).expanduser())], False, configured
        return shlex.split(configured), "flatpak" in configured, configured
    else:
        home = Path.home()
        candidates = [home / "Unity/Hub/Editor" / version / "Editor/Unity",
                      Path("C:/Program Files/Unity/Hub/Editor") / version / "Editor/Unity.exe",
                      Path("/Applications/Unity/Hub/Editor") / version / "Unity.app/Contents/MacOS/Unity"]
        exe = next((str(c) for c in candidates if c.is_file()), None)
        if not exe:
            raise PropsError(f"No Unity {version} editor found (looked in {', '.join(str(c) for c in candidates[:1])} and "
                             f"the Windows/macOS Hub folders). Ask the user to install Unity {version} with Windows Build "
                             f"Support (Mono) through Unity Hub and sign in there, or set tools.unity.")
    if sys.platform.startswith("linux") and shutil.which("flatpak"):
        if subprocess.run(["flatpak", "info", FLATPAK_HUB], stdin=subprocess.DEVNULL, capture_output=True).returncode == 0:
            # the Hub's sign-in and licence live inside its sandbox, so the editor must start there too
            return ["flatpak", "run", f"--command={exe}", FLATPAK_HUB], True, exe
    return [exe], False, exe


def _sync_unity_project(dest: Path, version: str, shader: str):
    marker = dest / "Assets" / "Editor" / "PropBundle.cs"
    if dest.exists() and not marker.is_file():
        raise PropsError(f"{dest} exists and is not a project `props bundle` made; refusing to overwrite it.")
    for part in ("Assets/Editor", "Assets/Game", "Assets/Shaders"):
        target = dest / part
        if target.exists():
            for f in target.iterdir():
                if f.is_file() and not f.name.endswith(".meta") and not (UNITY_TEMPLATE / part / f.name).exists():
                    f.unlink()
        target.mkdir(parents=True, exist_ok=True)
        for f in (UNITY_TEMPLATE / part).iterdir():
            text = f.read_text(encoding="utf-8").replace("__PROP_SHADER__", shader)
            if not (target / f.name).is_file() or (target / f.name).read_text(encoding="utf-8") != text:
                (target / f.name).write_text(text, encoding="utf-8")
    for part in ("Packages/manifest.json", "ProjectSettings/TagManager.asset"):
        (dest / part).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(UNITY_TEMPLATE / part, dest / part)
    (dest / "ProjectSettings/ProjectVersion.txt").write_text(f"m_EditorVersion: {version}\n", encoding="utf-8")


def bundle(cfg: Config, path: str, name: str, work: str | None = None, timeout: float = 2400) -> dict:
    """Pack the bakes that Config/blocks.xml asks bundle <name> for into <mod>/Resources/<name>.unity3d with
    Unity (the game's version, Windows target, D3D11 + Vulkan + OpenGL shaders). The first build in a new work
    folder imports everything and can take over ten minutes; later ones take about twenty seconds."""
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise PropsError(f"Bad bundle name {name!r}: letters, digits and _ only.")
    proj = project(path)
    w = _work(cfg, proj, work)
    used = [b for b in blocks(proj) if b["bundle"] == name]
    wanted = sorted({b["model"] for b in used})
    if not wanted:
        raise PropsError(f"No block in {proj['mod'] / 'Config/blocks.xml'} uses "
                         f"Model=\"#@modfolder:Resources/{name}.unity3d?<model>\".")
    missing = [m for m in wanted if not (w / m / f"{m}.cgm").is_file()]
    if missing:
        raise PropsError(f"No finished full bake in {w} for {missing}; `props build` them first (quick bakes don't count).")
    version = unity_version(cfg)
    if not version:
        raise PropsError("Could not read the game's Unity version; is client_dir or server_dir set?")
    cmd, flatpak, exe = _unity_cmd(cfg, version)
    if flatpak and str(w).startswith(("/tmp/", "/var/tmp/")):
        raise PropsError(f"{w} is under /tmp, which the Unity Hub Flatpak can't see; use a work folder elsewhere.")
    warnings = []
    proj_dir = w / "unity"
    _sync_unity_project(proj_dir, version, proj["shader"])
    out = proj["mod"] / "Resources" / f"{name}.unity3d"
    built = w / "bundles" / f"{name}.unity3d"  # Unity writes here; it replaces the mod's copy only after the checks
    if built.resolve() == out.resolve():
        raise PropsError(f"The work folder {w} would build over the mod's own bundle; use a work folder outside the mod.")
    built.unlink(missing_ok=True)
    log = w / f"unity-build-{name}.log"
    log.unlink(missing_ok=True)
    full = [*cmd, "-batchmode", "-nographics", "-quit", "-projectPath", str(proj_dir), "-buildTarget", "Win64",
            "-executeMethod", "PropBundle.Build", "-propSource", str(w), "-propOut", str(built),
            "-propBundle", f"{name.lower()}.unity3d", "-propShader", proj["shader"],
            "-propModels", ",".join(wanted), "-logFile", str(log)]
    start = time.time()
    proc = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    finished = False
    try:
        while proc.poll() is None:
            text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
            # the editor leaves a compiler server that keeps a Flatpak sandbox open for minutes after it is done
            if re.search(r"Exiting batchmode|Aborting batchmode|^PROP_BUILD_FAILED", text, re.M):
                finished = True
                time.sleep(3)
                break
            if time.time() - start > timeout:
                raise PropsError(f"Unity did not finish in {timeout:.0f} s (log: {log}).")
            time.sleep(2)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    ok_line = re.search(r"^PROP_BUILD_OK (.*)$", text, re.M)
    ran = re.search(r"^Unity Editor version:\s*" + UNITY_VERSION, text, re.M)
    if ok_line and (not ran or ran.group(1) != version):
        who = f"Unity {ran.group(1)}" if ran else "An editor whose version the log doesn't show"
        return {"ok": False, "log": str(log), "errors": [f"{who} built the bundle; the game uses {version}. Point "
                                                        f"tools.unity at a {version} editor and build again. The mod's "
                                                        f"bundle was left as it was."]}
    if not ok_line:
        errs = [l for l in text.splitlines() if re.search(r"PROP_BUILD_FAILED|error CS|Shader error|licen[cs]e", l, re.I)]
        return {"ok": False, "log": str(log), "errors": errs[:20] or text.splitlines()[-20:],
                "hint": "No licence: the user signs in to Unity Hub (Personal is enough). Flatpak Hub: the kit starts "
                        "the editor inside it."}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    shutil.copyfile(built, tmp)
    os.replace(tmp, out)
    atlas = proj["mod"] / "UIAtlases" / "ItemIconAtlas"
    no_icon = sorted({b["icon"] for b in used if not (atlas / f"{b['icon']}.png").is_file()})
    if no_icon:
        warnings.append(f"No icon in UIAtlases/ItemIconAtlas for {no_icon}: run `props icons`.")
    return {"ok": True, "bundle": str(out), "size_mb": round(out.stat().st_size / 2**20, 1), "models": wanted,
            "blocks": [b["block"] for b in used], "unity": ran.group(1), "seconds": round(time.time() - start),
            "result": ok_line.group(1).replace(str(built), str(out)), "log": str(log), "warnings": warnings,
            "next": "xml-check, mod load-check, then look at every block in the agent client (references/props.md)."}


# --- artwork --------------------------------------------------------------------------------------

def art(cfg: Config, jobs: str, out: str, parallel: int = 4, only: list[str] | None = None, force: bool = False) -> dict:
    """Generate flat panel artwork with Codex's image tool: one image per line of a TSV (name, aspect, description).
    Existing images are kept unless force. Runs `codex exec` in `out`, so that folder's path is sent to the service."""
    if only is not None and not only:
        raise PropsError("only= is empty: name at least one job, or leave it out to run every job.")
    codex = cfg.tool("codex") or shutil.which("codex")
    if not codex:
        raise PropsError("Codex CLI not found. Artwork needs `codex` signed in with ChatGPT (image generation), or "
                         "draw the panels another way.")
    rows, seen = [], set()
    for line in Path(jobs).expanduser().read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            raise PropsError(f"Bad job line (want name<TAB>aspect<TAB>description): {line[:80]}")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", parts[0]):
            raise PropsError(f"Bad image name {parts[0]!r}: letters, digits, '_', '.', '-' only (it becomes a file name).")
        if parts[0] in seen:
            raise PropsError(f"Job {parts[0]!r} is listed twice in {jobs}.")
        seen.add(parts[0])
        if not only or parts[0] in only:
            rows.append(parts)
    if only:
        missing = sorted(set(only) - {r[0] for r in rows})
        if missing:
            raise PropsError(f"No job named {missing} in {jobs}.")
    o = Path(out).expanduser().resolve()
    (o / "logs").mkdir(parents=True, exist_ok=True)

    def one(row):
        name, aspect, desc = row
        target = o / f"{name}.png"
        if (_whole_png(target) or _whole_jpeg(target.with_suffix(".jpg"))) and not force:
            return {"name": name, "status": "kept"}
        # keep the old image aside until a new one is made, so a failed --force leaves it in place
        old = o / "logs" / f"{name}.previous.png"
        if _whole_png(target):
            target.replace(old)
        else:
            target.unlink(missing_ok=True)  # a partial file from an interrupted run; any older backup stays
        prompt = ART_PROMPT.format(name=name, aspect=aspect, desc=desc)
        text, made = "", False
        for attempt in (1, 2):
            code = 1
            try:
                p = subprocess.run([codex, "exec", "--skip-git-repo-check", "-s", "workspace-write", "-c",
                                    "model_reasoning_effort=low", prompt], cwd=o, stdin=subprocess.DEVNULL,
                                   capture_output=True, encoding="utf-8", errors="replace", timeout=600)
                text, code = p.stdout + p.stderr, p.returncode
            except subprocess.TimeoutExpired:
                text = "timed out after 600 s"
            except OSError as e:  # codex can't start at all
                text = f"could not run {codex}: {e}"
                break
            (o / "logs" / f"{name}.{attempt}.log").write_text(text, encoding="utf-8")
            if code == 0 and _whole_png(target):
                made = True
                break
            target.unlink(missing_ok=True)  # a partial file from a failed run is not an image
            if "could not be refreshed" in text or "Not logged in" in text:
                break
        if made:
            old.unlink(missing_ok=True)
            jpeg = target.with_suffix(".jpg")
            if jpeg.is_file():
                # models may name the .jpg; with it moved aside they load the new .png (mats falls back to it)
                jpeg.replace(o / "logs" / f"{name}.previous.jpg")
                return {"name": name, "status": "made", "file": str(target),
                        "note": f"The old {jpeg.name} is in logs/; convert the new image to JPEG again once approved."}
            return {"name": name, "status": "made", "file": str(target)}
        if old.is_file():
            old.replace(target)
        if "could not be refreshed" in text or "Not logged in" in text:
            return {"name": name, "status": "failed", "error": "Codex is signed out: the user runs `codex login`."}
        return {"name": name, "status": "failed", "error": text.strip().splitlines()[-3:] if text.strip() else "no image"}

    with ThreadPoolExecutor(max(1, parallel)) as pool:
        res = list(pool.map(one, rows))
    failed = [r for r in res if r["status"] == "failed"]
    return {"ok": not failed, "out": str(o), "results": res,
            "next": "Look at every image before using it: text spelled right, the window/band where the model "
                    "needs it, and nothing that resembles an existing game, brand or character (regenerate those)."}


def _whole_png(path: Path) -> bool:
    """A complete PNG file: the signature at the start and the IEND chunk at the end."""
    if not path.is_file() or path.stat().st_size < 57:
        return False
    with open(path, "rb") as f:
        head = f.read(8)
        f.seek(-12, os.SEEK_END)
        tail = f.read(12)
    return head == b"\x89PNG\r\n\x1a\n" and tail[4:8] == b"IEND"


def _whole_jpeg(path: Path) -> bool:
    """A complete JPEG: art kept in the repo is converted to JPEG, and counts as made."""
    if not path.is_file() or path.stat().st_size < 4:
        return False
    with open(path, "rb") as f:
        head = f.read(2)
        f.seek(-2, os.SEEK_END)
        return head == b"\xff\xd8" and f.read(2) == b"\xff\xd9"


# --- new project ----------------------------------------------------------------------------------

def new(path: str, mod: str, shader: str | None = None) -> dict:
    """Start a props project at `path` for the mod folder `mod`: props.toml, a models package with one worked
    example, and an art folder with a prompts file."""
    dest = Path(path).expanduser().resolve()
    mod_dir = Path(mod).expanduser().resolve()
    if not (mod_dir / "ModInfo.xml").is_file():
        raise PropsError(f"{mod_dir} has no ModInfo.xml; point --mod at the mod folder.")
    if (dest / PROJECT_FILE).exists():
        raise PropsError(f"{dest / PROJECT_FILE} already exists.")
    dest.mkdir(parents=True, exist_ok=True)
    base = "".join(p[:1].upper() + p[1:] for p in re.split(r"[^A-Za-z0-9]+", mod_dir.name)) or "Mod"
    if not base[0].isalpha():
        base = "Mod" + base
    prefix = base[0].lower() + base[1:]  # model and block names start with it: the game pools models by name
    if shader is None:
        shader = f"{base}/Prop"
    try:
        rel = os.path.relpath(mod_dir, dest).replace(os.sep, "/")
    except ValueError:  # Windows: the project and the mod are on different drives
        rel = str(mod_dir).replace(os.sep, "/")
    written = []
    for f in sorted(TEMPLATE.rglob("*")):
        if f.is_dir() or "__pycache__" in f.parts:
            continue
        target = dest / f.relative_to(TEMPLATE)
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        text = (f.read_text(encoding="utf-8").replace("__MOD__", rel).replace("__SHADER__", shader)
                .replace("__PREFIX__", prefix))
        target.write_text(text, encoding="utf-8")
        written.append(str(target.relative_to(dest)))
    return {"project": str(dest), "mod": str(mod_dir), "shader": shader, "written": written,
            "next": "Read the skill's references/props.md, then `7dtd-kit props build <project> example:blue --quick`."}


# --- MCP registration (imported by sdtdkit.extras when the MCP server starts) ---------------------------
def _register():
    from ..mcp_server import _cfg, tool

    @tool
    def props_models(project_dir: str) -> dict:
        """The models a props project defines and the blocks in its mod that use each bundle model."""
        proj = project(project_dir)
        return {"models": models(proj), "blocks": blocks(proj), "work": str(_work(_cfg(), proj, None))}

    @tool
    def props_build(project_dir: str, models: list[str] | None = None, quick: bool = False, work: str | None = None) -> dict:
        """Bake props-project models with Blender (all, or the ids given, e.g. ['slots:atomic']). quick: 1024 px and
        8 samples, about a minute each, for checking shape and art; full bakes take 3-5 min each. Look at the
        returned previews, then props_scan."""
        return build(_cfg(), project_dir, models, work=work, quick=quick)

    @tool
    def props_scan(path: str, models: list[str] | None = None, quick: bool = False, work: str | None = None) -> dict:
        """Faces a player would see from behind (the game doesn't draw those: holes) in finished bakes. path: a
        props project or one bake folder. Run after every geometry change, before full bakes and bundles."""
        return scan(_cfg(), path, models, work=work, quick=quick)

    @tool
    def props_icons(project_dir: str, models: list[str] | None = None, az: float | None = None,
                    el: float | None = None, work: str | None = None) -> dict:
        """Render 160 px block icons from full bakes into the mod's UIAtlases/ItemIconAtlas (named per block)."""
        return icons(_cfg(), project_dir, models, work=work, az=az, el=el)

    @tool
    def props_bundle(project_dir: str, bundle_name: str, work: str | None = None) -> dict:
        """Pack the bakes blocks.xml names for <mod>/Resources/<bundle_name>.unity3d with the game's Unity version.
        First build in a work folder: 10+ min; later ~20 s."""
        return bundle(_cfg(), project_dir, bundle_name, work=work)

    @tool
    def props_art(jobs_tsv: str, out_dir: str, only: list[str] | None = None, force: bool = False) -> dict:
        """Generate panel artwork with Codex image generation, one image per TSV line (name, aspect, description).
        Look at every result before using it."""
        return art(_cfg(), jobs_tsv, out_dir, only=only, force=force)

    @tool
    def props_new(project_dir: str, mod_dir: str, shader: str | None = None) -> dict:
        """Start a props project for a mod: props.toml, a models package with a worked example, art prompts file."""
        return new(project_dir, mod_dir, shader)


if "sdtdkit.mcp_server" in sys.modules:
    _register()
