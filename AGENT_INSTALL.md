# Installing 7dtd-agent-kit (instructions for an AI agent)

The user asked you to install 7dtd-agent-kit. Work through these steps in order. Ask before installing anything
system-wide (uv, .NET, gamescope, a dedicated server), and never save a game or server path the user has not
confirmed.

## 1. Prerequisites

- Python 3.11 or newer: `python3 --version` (Windows: `python --version`).
- uv: `uv --version`. If it is missing, ask the user, then install it:
  - Linux/macOS: `curl -LsSf https://astral.sh/uv/install.sh | sh`
  - Windows (PowerShell): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`

## 2. Install the kit

```sh
uv tool install git+https://github.com/skint007/7dtd-agent-kit
```

No git? Use the archive: `uv tool install https://github.com/skint007/7dtd-agent-kit/archive/refs/heads/main.zip`.
No uv either: `python -m pip install --user https://github.com/skint007/7dtd-agent-kit/archive/refs/heads/main.zip`.

Check with `7dtd-kit --version`. (Already installed? `7dtd-kit version` says whether a newer kit is out and gives
the exact command to update it; then redo step 3 so the skill matches.) If the command is not found, run `uv tool update-shell` (or, after pip on Windows,
use `%APPDATA%\Python\Python3XX\Scripts\7dtd-kit.exe`) and tell the user a new terminal may be needed.

## 3. Install the skill for the agent you are

| You are | Run |
|---|---|
| Claude Code | `7dtd-kit install-skill claude` (honours `CLAUDE_CONFIG_DIR`) |
| Codex, opencode | `7dtd-kit install-skill codex` (writes `~/.agents/skills`) |
| Anything else | `7dtd-kit install-skill dir --dest <your skills folder>` |

## 4. Register the MCP server (recommended)

- Claude Code: `claude mcp add 7dtd -- 7dtd-kit mcp` (use the full path from `which 7dtd-kit` / `where 7dtd-kit` if
  the bare name is not on the PATH Claude Code sees).
- Codex: add to `~/.codex/config.toml`:

  ```toml
  [mcp_servers.7dtd]
  command = "7dtd-kit"
  args = ["mcp"]
  ```

- Other clients: a stdio server, command `7dtd-kit`, argument `mcp`.

The skill also works through the CLI alone, so skip this if the client has no MCP support.

## 5. First-run setup

1. Run `7dtd-kit setup detect`. It searches Steam libraries and the disk (about 10 s) and writes nothing.
2. Show the user what it found. For every key in `ask_user_about`, quote the `evidence`, list the `candidates`
   when there are several, and ask them to confirm or correct it.
3. Save: `7dtd-kit setup write --accept-detected --set server_dir=<confirmed> ...` (any key the user corrected
   goes in `--set`).
4. `7dtd-kit status` must show `"configured": true`. Fix anything in `problems` with the user.

## 6. Optional extras (ask first; each is only needed for some features)

| For | Install |
|---|---|
| Test server instances, load checks, AI tests | A dedicated server: `7dtd-kit server install --dir <folder>` (about 15 GB; uses steamcmd, which the kit downloads itself on Windows; on Linux install steamcmd from your package manager) |
| Decompiling game code | A .NET SDK, then `dotnet tool install -g ilspycmd` |
| The hidden agent client on Linux | gamescope (`pacman -S gamescope`, `apt install gamescope`, ...) |
| POI renders | Blender |
| New block models (`7dtd-kit props`) | Blender 4.2+; Unity Hub with the editor version the game uses (`props bundle` names it) plus Windows Build Support (Mono), signed in (a free Personal licence works); the Codex CLI signed in with ChatGPT, for generated artwork |

Re-run `7dtd-kit setup write --accept-detected` after installing a server or tools so the config picks them up.

## 7. Check it works

- `7dtd-kit status`
- `7dtd-kit vanilla search pistol` (reads the game's own data)
- With a server installed: `7dtd-kit mod load-check <any mod folder>`; it boots a throwaway server (about 30-70 s)

## 8. Report back

Tell the user what you installed and where, the config file path (from `7dtd-kit status`), what you skipped,
and that the skill and MCP server load in a new agent session.

Notes: Windows PowerShell 5.1 strips quotes from JSON passed to programs, so give `7dtd-kit bridge call` its
parameters as `key=value` pairs there (`pos=[1,2,3] class=zombieBoe`).
