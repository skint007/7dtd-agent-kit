"""The skill's files: every reference it names exists, and each reads whole within an agent's output cap."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skill" / "7dtd-modding"

# Codex cuts one command's output at about 10k tokens (its tokenizer counts about 3.6 bytes per token on these
# files) and drops the middle. 28 KB leaves room for the command's own framing.
MAX_BYTES = 28_000


def test_named_references_exist():
    text = (SKILL / "SKILL.md").read_text()
    for ref in SKILL.glob("references/*.md"):
        text += ref.read_text()
    named = set(re.findall(r"references/([\w.-]+\.md)", text)) | set(re.findall(r"`(poi-[\w-]+\.md)`", text))
    missing = sorted(n for n in named if not (SKILL / "references" / n).is_file())
    assert not missing, f"named but not in references/: {missing}"


def test_each_file_reads_whole():
    big = {p.relative_to(SKILL).as_posix(): p.stat().st_size for p in [SKILL / "SKILL.md", *SKILL.glob("references/*.md")]
           if p.stat().st_size > MAX_BYTES}
    assert not big, f"split these so an agent reads them in one command: {big}"
