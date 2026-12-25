"""Starting the agent's own game client (sdtdkit.agentclient)."""

import pytest

from sdtdkit import agentclient
from sdtdkit.config import Config


@pytest.mark.parametrize("kind, own_file", [("windows", True), ("linux", False)])
def test_windows_client_keeps_its_own_settings(tmp_path, kind, own_file):
    """On Windows the game's settings are in the registry, which the player's own game reads too."""
    cfg = Config(paths={"client_dir": str(tmp_path / "game"), "work_dir": str(tmp_path / "work")}, client={"kind": kind})
    (tmp_path / "game").mkdir()
    cmd, _ = agentclient.command(cfg, hidden=False)
    assert ("-PlayerPrefsFile=true" in cmd) == own_file
    assert f"-UserDataFolder={tmp_path / 'work/agent-client/data'}" in cmd     # where that file goes
