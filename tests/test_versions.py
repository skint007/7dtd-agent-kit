"""Versions: the version files agree, the update check reads the changelog, and stale copies are spotted."""

import json
import re
from pathlib import Path

import pytest

from sdtdkit import __version__, setup, versions
from sdtdkit.config import Config

ROOT = Path(__file__).resolve().parents[1]


def test_version_files_agree():
    entries = versions.changelog((ROOT / "CHANGELOG.md").read_text())
    assert entries[0]["version"] == __version__, "bump CHANGELOG.md and src/sdtdkit/__init__.py together"
    assert all(versions.parse(a["version"]) > versions.parse(b["version"]) for a, b in zip(entries, entries[1:]))
    assert all(e["date"] and e["notes"] for e in entries)
    cs = re.search(r'Version = "([^"]+)"', (ROOT / "bridge/src/BridgeMod.cs").read_text()).group(1)
    assert versions._modinfo_version(ROOT / "bridge/AgentBridge") == cs, "bridge ModInfo.xml and BridgeMod.cs differ"


def test_changelog_parse_joins_wrapped_bullets():
    text = "# Changelog\n\nintro\n\n## 0.3.0 (2027-01-02)\n\n- one\n  wrapped\n- two\n\n## 0.2.0\n\n- old\n"
    e = versions.changelog(text)
    assert [x["version"] for x in e] == ["0.3.0", "0.2.0"]
    assert e[0] == {"version": "0.3.0", "date": "2027-01-02", "notes": ["one wrapped", "two"]}
    assert e[1]["date"] is None


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(versions, "_cache_file", lambda: tmp_path / "cache" / "update-check.json")
    monkeypatch.delenv("SDTDKIT_NO_UPDATE_CHECK", raising=False)
    return tmp_path


def test_check_reports_newer_version_and_caches(home, monkeypatch):
    calls = []
    newer = f"## 9.0.0 (2030-01-01)\n\n- big thing\n\n## {__version__} (2026-12-10)\n\n- now\n"
    monkeypatch.setattr(versions, "_fetch", lambda: calls.append(1) or newer)
    r = versions.check()
    assert r["available"] and r["latest"] == "9.0.0"
    assert [e["version"] for e in r["whats_new"]] == ["9.0.0"]
    assert r["how_to_update"]
    versions.check()
    assert len(calls) == 1, "a second check within a day uses the cache"
    versions.check(force=True)
    assert len(calls) == 2


def test_check_never_fails_offline(home, monkeypatch):
    def boom():
        raise OSError("no network")
    monkeypatch.setattr(versions, "_fetch", boom)
    r = versions.check(force=True)
    assert r == {"installed": __version__, "checked": False, "reason": "could not reach GitHub (OSError)"}
    monkeypatch.setattr(versions, "_fetch", lambda: pytest.fail("a failed check is not retried within the hour"))
    assert versions.check()["reason"] == "could not reach GitHub (OSError)"
    monkeypatch.setenv("SDTDKIT_NO_UPDATE_CHECK", "1")
    assert versions.check()["checked"] is False


def test_current_version_is_not_an_update(home, monkeypatch):
    monkeypatch.setattr(versions, "_fetch", lambda: (ROOT / "CHANGELOG.md").read_text())
    r = versions.check(force=True)
    assert r["checked"] and not r["available"] and "how_to_update" not in r


@pytest.mark.parametrize("src, expect", [
    ({"kind": "git", "url": "https://github.com/x/y", "rev": None, "uv_tool": True}, "uv tool upgrade 7dtd-agent-kit"),
    ({"kind": "git", "url": "https://github.com/x/y", "rev": "v0.1.0", "uv_tool": True}, "uv tool install --reinstall git+"),
    ({"kind": "archive", "url": "https://github.com/x/y/main.zip", "uv_tool": True}, "uv tool upgrade 7dtd-agent-kit"),
    ({"kind": "archive", "url": "https://github.com/x/y/main.zip", "uv_tool": False}, "pip install --user --upgrade"),
    ({"kind": "checkout", "path": "/src/kit", "uv_tool": True}, 'git -C "/src/kit" pull'),
])
def test_update_command_matches_install(src, expect):
    assert expect in versions.update_command(src)


def test_stale_skill_copy_is_flagged_until_refreshed(home):
    old = home / ".claude/skills/7dtd-modding"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text("old")  # installed before versions existed: no stamp
    notes = versions.outdated()
    assert len(notes) == 1 and "install-skill claude" in notes[0] and "older than 0.2.0" in notes[0]
    res = setup.install_skill("claude")
    assert res["version"] == __version__
    assert (old / versions.STAMP).read_text().strip() == __version__
    assert versions.outdated() == []


def test_linked_skill_copy_is_never_stale(home, tmp_path):
    checkout = tmp_path / "checkout/7dtd-modding"
    checkout.mkdir(parents=True)
    (checkout / "SKILL.md").write_text("dev")
    (home / ".agents/skills").mkdir(parents=True)
    (home / ".agents/skills/7dtd-modding").symlink_to(checkout)
    assert versions.outdated() == []
    assert versions.skill_copies()[0]["linked"]


def test_old_bridge_in_client_is_flagged(home, tmp_path):
    client = tmp_path / "game"
    (client / "Mods/AgentBridge").mkdir(parents=True)
    (client / "Mods/AgentBridge/ModInfo.xml").write_text('<xml><Version value="0.0.1" /></xml>')
    cfg = Config(paths={"client_dir": str(client)}, source=tmp_path / "config.toml")
    notes = versions.outdated(cfg)
    assert any("bridge install --to client" in n for n in notes)
    (client / "Mods/AgentBridge/ModInfo.xml").write_text(
        (ROOT / "bridge/AgentBridge/ModInfo.xml").read_text())
    assert not any("AgentBridge" in n for n in versions.outdated(cfg))
