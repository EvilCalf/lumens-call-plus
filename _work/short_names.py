r"""Proposals for the English short names left in a table's translations ("Tenki" → Fire Formation - Tenki
＝炎舞-「天玑」): the card names that contain the short name, best first by how many words they share with
the entry's English text, or the game's own name when a table translates it ("Viktor Nether" → 维克多·奈瑟,
marked "(own)"). For review; nothing is written to the tables.

    python\python.exe _work\short_names.py cores           → _work\short_names_cores.tsv (review, edit column 3)
    python\python.exe _work\short_names.py --apply cores   the reviewed names → translations\content\cores.json

The table is a content table (cores, enemy_decks…) or ui / host / common.
Columns: short name, proposed card, its Chinese name, other candidates, the English text.
"""
import json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + r"\_work")
from lumens_zh import dicts, tables
import name_index as ni

STOP = {"the", "of", "a", "an", "and", "to", "in", "on", "for", "with", "from", "your", "its", "it", "is", "that",
        "monster", "monsters", "card", "cards", "dragon", "level", "deck", "field", "spell", "trap", "fusion",
        "synchro", "xyz", "summon", "summons", "starter"}


def table_path(table):
    """translations/<ui|host|common>.json, or translations/content/<table>.json."""
    top = dicts.TRANSLATIONS / f"{table}.json"
    return top if top.is_file() else dicts.TRANSLATIONS / "content" / f"{table}.json"


def words(s):
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'\-]+", s)} - STOP


def main():
    table = sys.argv[1]
    lex = ni.lexicon()
    cards = {en: zh for en, (zh, src) in lex.items() if src != "fields.json"}
    # the game's own names with a translation of their own (bosses, relics, upgrades: "Viktor Nether")
    own = {en: zh for name in ("content", "ui", "host") for en, zh in tables.load(name).items()
           if zh and zh != en and len(en) <= 40 and not ni.CJK.search(en)}
    data = json.loads(table_path(table).read_text(encoding="utf-8"))
    rows = []
    for en, zh in data.items():
        if not isinstance(zh, str) or not ni.CJK.search(zh):
            continue
        context = words(en)
        for run in dict.fromkeys(ni.leftovers(zh)):
            if run in lex:
                continue
            if run in own:
                rows.append((run, "(own)", own[run], "", en))
                continue
            pat = re.compile(r"(?<![A-Za-z])" + re.escape(run) + r"(?![A-Za-z])")
            cands = [c for c in cards if pat.search(c)]
            if not cands:
                rows.append((run, "", "", "", en))
                continue
            cands.sort(key=lambda c: (-len(words(c) & context), len(c)))
            best = cands[0]
            others = "；".join(f"{c}＝{cards[c]}" for c in cands[1:4])
            rows.append((run, best, cards[best], others, en))
    out = ROOT + rf"\_work\short_names_{table}.tsv"
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write("\t".join(x.replace("\t", " ").replace("\n", " ") for x in r) + "\n")
    print(out, len(rows), "short names,", sum(1 for r in rows if r[1]), "with a proposal")


def apply(table):
    """Put the reviewed tsv's Chinese names (column 3; an empty one is skipped) in place of the short names,
    in the entries whose English text has them."""
    rows = [l.rstrip("\n").split("\t") for l in open(ROOT + rf"\_work\short_names_{table}.tsv", encoding="utf-8")]
    path = table_path(table)
    data = json.loads(path.read_text(encoding="utf-8"))
    by_en = {}
    for run, _, zh, _, en in rows:
        if zh:
            by_en.setdefault(en, {})[run] = zh
    space = re.compile(r"(?<=[\u4e00-\u9fff，。；：、（）/／]) +(?=「)|(?<=」) +(?=[\u4e00-\u9fff，。；：、（）/／])")
    changed = 0
    for en, zh in data.items():
        en_flat = en.replace("\t", " ").replace("\n", " ")
        repl = by_en.get(en_flat)
        if not repl or not isinstance(zh, str):
            continue
        new = zh
        for run in sorted(repl, key=len, reverse=True):
            target = repl[run] if "「" in repl[run] else "「" + repl[run] + "」"
            new = re.sub(r"(?<![A-Za-z「])" + re.escape(run) + r"(?![A-Za-z」])", target, new)
        new = space.sub("", new)
        if new != zh:
            data[en] = new
            changed += 1
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
    print(path.name, "entries changed", changed)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--apply"]:
        apply(sys.argv[2])
    else:
        main()
