r"""Where each common.json entry could live instead: the tables that have the same English text (and whether
their translation differs), or none (the text is only built at run time).

    python\python.exe _work\common_homes.py
"""
import collections, json, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables

common = json.loads((dicts.TRANSLATIONS / "common.json").read_text(encoding="utf-8"))
homes = {}
for name in ("content", "ui", "host"):
    for path in tables.files(name):
        for en, zh in json.loads(path.read_text(encoding="utf-8")).items():
            homes.setdefault(en, []).append((path.stem, zh))
kinds = collections.Counter()
for en, zh in common.items():
    found = homes.get(en, [])
    if not found:
        kind = "无"
    elif all(z == zh for _, z in found):
        kind = "同"
    else:
        kind = "异"
    kinds[kind] += 1
    where = ",".join(f"{s}" for s, _ in found)
    other = next((z for _, z in found if z != zh), "")
    print(f"{kind}\t{where or '-'}\t{en[:60]!r}\t{zh[:30]!r}\t{other[:30]!r}")
print(dict(kinds))
