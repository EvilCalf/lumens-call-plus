r"""Put the Chinese card name in place of English card names left in the content translations (unquoted ones
too: "Cyber Dragon Infinity" → 「电子龙·无限」), with the same CardNamer `apply` runs on the fly.

    python\python.exe _work\bake_names.py
"""
import json, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables
from lumens_zh.paths import Game

names, _ = dicts.card_dicts(Game().card_db_dir)
names.update(dicts.load_translations("names"))
namer = dicts.CardNamer(names)
total = 0
for path in tables.files("content"):
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for en, zh in data.items():
        if isinstance(zh, str) and zh:
            new = namer(zh)
            if new != zh:
                data[en] = new
                changed += 1
    if changed:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
        print(f"{path.name}: {changed}")
        total += changed
print("entries", total)
