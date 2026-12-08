"""Takes every zombie and animal spawn out of a prefab, for POIs used as faction bases.

Usage: python3 -I strip_sleepers.py <source prefab base path> <output prefab base path>

Removes the sleeper blocks, the sleeper volumes that spawn from them, and the trigger volumes
whose only job was waking those volumes. Quest types that need something to kill (clear,
infested) come off the quest tags. Doors, switches and loot are left alone.
"""
import os
import re
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # run with python3 -I
from tts import Prefab, read_nim, write_nim
from gamedata import GameData

SRC, OUT = sys.argv[1], sys.argv[2]
NEEDS_ZOMBIES = {"clear", "infested"}

prefab = Prefab(SRC + ".tts")
nim_version, names = read_nim(SRC + ".blocks.nim")
game = GameData()

# ---- blocks ----
sleeper_ids = [bid for bid, name in names.items() if game.props(name).get("Class") == "Sleeper"]
mask = np.isin(prefab.types, sleeper_ids)
removed = {names[bid]: int((prefab.types == bid).sum()) for bid in sleeper_ids if (prefab.types == bid).any()}
prefab.blocks[mask] = 0
prefab.density[mask] = 127
prefab.damage[mask] = 0
prefab.textures[mask] = 0
print(f"removed {int(mask.sum())} sleeper blocks of {len(removed)} kinds")
for bid in sleeper_ids:
    del names[bid]

# ---- layers that doors and switches use; trigger volumes on those must stay ----
tail, pos = prefab.tail, 0
(count,) = struct.unpack_from("<h", tail, pos); pos += 2
for _ in range(count):
    length, _type = struct.unpack_from("<hB", tail, pos); pos += 3
    cell = struct.unpack_from("<Hiii", tail, pos)[1:]
    assert not mask[cell[2], cell[1], cell[0]], f"tile entity on a sleeper block at {cell}"
    pos += length
block_layers = set()
(count,) = struct.unpack_from("<h", tail, pos); pos += 2
for _ in range(count):
    (length,) = struct.unpack_from("<h", tail, pos); pos += 2
    cell = struct.unpack_from("<iii", tail, pos); pos += 12
    assert not mask[cell[2], cell[1], cell[0]], f"trigger on a sleeper block at {cell}"
    data, q = tail[pos:pos + length], 3          # version (2 bytes), needs-triggered (1)
    for _list in range(2):                       # triggers, triggered by
        n = data[q]; q += 1
        block_layers.update(data[q:q + n]); q += n
    pos += length
assert pos == len(tail)

# ---- xml ----
raw = open(SRC + ".xml", "rb").read()
xml = raw.decode("utf-8-sig")
newline = "\r\n" if "\r\n" in xml else "\n"


def value(name):
    m = re.search(rf'<property name="{name}" value="([^"]*)" />', xml)
    return m.group(1) if m else None


def drop(name):
    global xml
    xml, n = re.subn(rf'[ \t]*<property name="{name}" value="[^"]*" />\r?\n', "", xml)
    return n


volumes = len(value("SleeperVolumeStart").split("#")) if value("SleeperVolumeStart") else 0
for name in ("SleeperVolumeSize", "SleeperVolumeStart", "SleeperVolumeGroupId", "SleeperVolumeGroup", "SleeperIsLootVolume",
             "SleeperIsQuestExclude", "SleeperVolumeFlags", "SleeperVolumeTriggeredBy", "SleeperVolumeGameStageAdjust",
             "SleeperIsBossVolume", "SVS"):
    drop(name)
print(f"removed {volumes} sleeper volumes")
assert "Sleeper" not in xml, "a sleeper property this script doesn't know is still in the XML"

if value("TriggerVolumeTriggers") is not None:
    layers = [{int(v) for v in part.split(",") if v.strip()} for part in value("TriggerVolumeTriggers").split("#")]
    used = [bool(l & block_layers) for l in layers]
    if any(used):
        # Would need the volume lists filtered rather than dropped; nothing here needs it yet.
        sys.exit(f"trigger volumes {[i for i, u in enumerate(used) if u]} also drive blocks (layers {sorted(block_layers)}); not handled")
    for name in ("TriggerVolumeSize", "TriggerVolumeStart", "TriggerVolumeTriggers"):
        drop(name)
    print(f"removed {len(layers)} trigger volumes (none shares a layer with a door or switch: those use {sorted(block_layers)})")

tags = [t.strip() for t in (value("QuestTags") or "").split(",") if t.strip()]
kept = [t for t in tags if t not in NEEDS_ZOMBIES]
if kept != tags:
    if kept:
        xml = xml.replace(f'<property name="QuestTags" value="{value("QuestTags")}" />', f'<property name="QuestTags" value="{", ".join(kept)}" />')
    else:
        drop("QuestTags")
    print(f"quest tags: {tags} -> {kept}")

prefab.save(OUT + ".tts")
write_nim(OUT + ".blocks.nim", nim_version, dict(sorted(names.items())))
bom = raw[:3] if raw.startswith(b"\xef\xbb\xbf") else b""
open(OUT + ".xml", "wb").write(bom + xml.encode("utf-8"))
print("wrote", OUT + ".tts")
