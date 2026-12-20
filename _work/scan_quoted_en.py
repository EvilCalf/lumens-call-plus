"""English left inside the Chinese translations: quoted runs (「X」 "X" “X”) and how each would resolve
(fields.json / card database / names.json / nothing)."""
import collections, json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables
from lumens_zh.paths import Game

names, _ = dicts.card_dicts(Game().card_db_dir)
names.update(dicts.load_translations("names"))
fields = dicts.load_translations("fields")
QUOTED = re.compile(r"([「『\"“])([^」』\"”\n]+)([」』\"”])")
CJK = re.compile(r"[\u4e00-\u9fff]")

if len(sys.argv) > 1:
    for q in sys.argv[1:]:
        print(q, "| field:", fields.get(q), "| card:", names.get(q))
        for en, zh in names.items():
            if q in en and en != q:
                print("   ", en, "->", zh)
    sys.exit()

stats = collections.Counter()
where = collections.defaultdict(set)
for table in ("content", "ui", "host", "common"):
    for path in tables.files(table) if table != "common" else [dicts.TRANSLATIONS / "common.json"]:
        if path.stem == "_unused":
            continue
        for en, zh in json.loads(path.read_text(encoding="utf-8")).items():
            if not isinstance(zh, str) or not CJK.search(zh):
                continue
            for m in QUOTED.finditer(zh):
                x = m.group(2)
                if CJK.search(x) or not re.search(r"[A-Za-z]{2}", x) or "{" in x:
                    continue
                kind = "field" if x in fields else "card" if x in names else "none"
                stats[(kind, x)] += 1
                where[x].add(path.stem)
by_kind = collections.Counter()
for (kind, x), n in stats.items():
    by_kind[kind] += n
print(dict(by_kind))
for (kind, x), n in sorted(stats.items(), key=lambda kv: (kv[0][0], -kv[1])):
    print(f"{kind:5} {n:4d}  {x}  -> {fields.get(x) or names.get(x) or ''}   [{','.join(sorted(where[x]))}]")
