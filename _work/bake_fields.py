r"""Put the Chinese name in place of a quoted English field/series or card name in the translation tables
themselves ("Labrynth" / 「Labrynth」 → 「白银之城」), the same replacement `apply` makes on the fly, so the
tables read the way the game shows them. Only quoted names the dictionaries know are changed.

    python\python.exe _work\bake_fields.py [--dry]
"""
import collections, json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables
from lumens_zh.paths import Game

DRY = "--dry" in sys.argv
names, _ = dicts.card_dicts(Game().card_db_dir)
names.update(dicts.load_translations("names"))
names = {en: zh for en, zh in names.items() if en not in dicts.NOT_CARDS}
fields = dicts.load_translations("fields")
QUOTED = re.compile(r"([「『\"“])([^」』\"”「『“\n]+)([」』\"”])")
CJK = re.compile(r"[\u4e00-\u9fff]")

paths = [p for p in tables.files("content")] + [dicts.TRANSLATIONS / f"{n}.json" for n in ("ui", "host", "common")]
done = collections.Counter()
for path in paths:
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for en, zh in data.items():
        if not isinstance(zh, str) or not CJK.search(zh):
            continue

        def repl(m):
            x = m.group(2)
            hit = fields.get(x) or names.get(x)
            if not hit:
                return m.group(0)
            done[x] += 1
            return hit if "「" in hit else "「" + hit + "」"

        new = QUOTED.sub(repl, zh)
        if new != zh:
            data[en] = new
            changed += 1
    if changed:
        print(f"{path.name}: {changed}")
        if not DRY:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
print("replaced", sum(done.values()), "distinct", len(done))
