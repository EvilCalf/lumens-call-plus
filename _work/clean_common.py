r"""Clean up translations/common.json against the tables:

- an entry whose English is a content text (enemy deck descriptions...) moves into that content table, its
  common.json version replacing the table's (common.json was where those hand fixes went);
- an entry also in ui/host keeps its place (common.json works from level 1, ui/host only at level 3), and the
  ui/host table gets the same translation, so the tables agree.

    python\python.exe _work\clean_common.py [--dry]
"""
import json, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables

DRY = "--dry" in sys.argv
COMMON = dicts.TRANSLATIONS / "common.json"


def write(path, data):
    if not DRY:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")


common = json.loads(COMMON.read_text(encoding="utf-8"))
moved = synced = 0
for path in tables.files("content"):
    if path.stem == tables.UNUSED:
        continue
    data = json.loads(path.read_text(encoding="utf-8"))
    # short words (Yes, Boss) stay: there common.json overrides on purpose, for every place they show up
    hits = [en for en in common if en in data and data[en] != common[en] and len(en.split()) >= 6]
    for en in hits:
        print(f"→ {path.stem}: {en[:60]}")
        data[en] = common.pop(en)
    if hits:
        write(path, data)
        moved += len(hits)
for name in ("ui", "host"):
    path = dicts.TRANSLATIONS / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    hits = [en for en in common if en in data and data[en] != common[en]]
    for en in hits:
        print(f"= {name}: {en[:60]}  ({data[en][:20]} → {common[en][:20]})")
        data[en] = common[en]
    if hits:
        write(path, data)
        synced += len(hits)
write(COMMON, common)
print(f"moved {moved}, synced {synced}, common.json {len(common)}")
