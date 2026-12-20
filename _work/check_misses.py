"""Run every text in translations/_misses.jsonl through the hook with the current tables (what the next
`apply 3` would install) and print the ones that still come out with English left."""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import patch
from lumens_zh import zh_hook
from lumens_zh.paths import Backups, Game

log = ROOT / "translations" / "_misses.jsonl"
if not log.is_file():
    sys.exit("No translations/_misses.jsonl to check.")

game, backups = Game(), Backups()
data, _ = patch.build_tables(game, 3, patch._unsafe(game, backups))
tr = zh_hook.Translator(data)
seen = []
for line in log.read_text(encoding="utf-8").splitlines():
    s = json.loads(line)
    if s not in seen:
        seen.append(s)
left = []
for s in seen:
    out = tr.text(s)
    eng = re.findall(r"[A-Za-z]{3,}", out)
    if out == s or len(eng) > 0:
        left.append((s, out))
print("misses", len(seen), "still with English", len(left))
for s, out in left:
    print("EN:", s)
    print("ZH:", out)
    print()
