r"""Series/field names as the Chinese card texts write them: for every card, the quoted names of its English text
("Labrynth") against the 「」 names of its MyCard text, paired across all cards.

    python\python.exe _work\fields_from_desc.py [--write]  → _work\fields_desc.json, _work\fields_desc.txt
                                                            (--write: also translations\fields.json)

A name is taken when one Chinese name goes with it on most of its cards; card names pair with their MyCard name.
"""
import collections, json, re, sqlite3, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh.paths import Game
from lumens_zh import dicts

EN_Q = re.compile(r"\"([^\"\n]{1,60})\"")
ZH_Q = re.compile(r"「([^」\n]{1,60})」")
MIN_SHARE = 0.6


def load():
    con = sqlite3.connect(f"{dicts.ZH_CDB.resolve().as_uri()}?mode=ro", uri=True)
    try:
        zh = {cid: (name or "", desc or "") for cid, name, desc in
              con.execute("select id, name, desc from texts")}
    finally:
        con.close()
    en = {}
    for cdb in sorted(Game().card_db_dir.glob("*.cdb")):
        con = sqlite3.connect(f"file:{cdb}?mode=ro", uri=True)
        for cid, name, desc in con.execute("select id, name, desc from texts"):
            if cid in zh and desc:
                en.setdefault(cid, (name, desc))
        con.close()
    return en, zh


def main():
    en, zh = load()
    card_cn = {}
    for cid, (name, _) in en.items():
        if zh[cid][0]:
            card_cn.setdefault(name, zh[cid][0])
    cards = []
    for cid, (name, desc) in en.items():
        xs = set(EN_Q.findall(desc)) - {name}
        ys = set(ZH_Q.findall(zh[cid][1])) - {zh[cid][0]}
        if xs:
            cards.append([xs, ys])
    resolved = {}
    for _ in range(6):
        # what is left on each card once the known names are taken out
        cooc, count, alone = collections.defaultdict(collections.Counter), collections.Counter(), collections.Counter()
        for xs, ys in cards:
            known = {x: resolved.get(x) or card_cn.get(x) for x in xs}
            left_x = [x for x in xs if not (known[x] and known[x] in ys)]
            left_y = ys - {v for v in known.values() if v}
            for x in left_x:
                if x in resolved:
                    continue
                count[x] += 1
                for y in left_y:
                    cooc[x][y] += 1
                if len(left_x) == 1 and len(left_y) == 1:
                    alone[(x, next(iter(left_y)))] += 1
        new = 0
        for x, n in count.items():
            if x in resolved or not cooc[x]:
                continue
            y, k = cooc[x].most_common(1)[0]
            ties = [v for v, c in cooc[x].items() if c == k]
            if len(ties) == 1 and (k >= 2 and k / n >= MIN_SHARE or alone[(x, y)] >= 1 and k / n >= MIN_SHARE):
                resolved[x] = y
                new += 1
        if not new:
            break
    series = {x: y for x, y in resolved.items() if x not in card_cn}
    # a name that is a card and a series ("Ancient Gear"): which one the texts mean when they quote it
    quoted, as_card = collections.Counter(), collections.Counter()
    for cid, (name, desc) in en.items():
        for x in set(EN_Q.findall(desc)) - {name}:
            if x in card_cn:
                quoted[x] += 1
                as_card[x] += "「" + card_cn[x] + "」" in zh[cid][1]
    card_terms = {x for x in quoted if as_card[x] / quoted[x] >= MIN_SHARE}
    json.dump(dict(sorted(series.items())), open(ROOT + r"\_work\fields_desc.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    fields = json.load(open(ROOT + r"\translations\fields.json", encoding="utf-8"))
    lines = []
    for x in sorted(set(series) | set(fields), key=str.lower):
        a, b = fields.get(x), series.get(x)
        mark = "=" if a == b else ("新" if a is None else ("缺" if b is None else "≠"))
        lines.append(f"{mark}\t{x}\tfields.json={a or ''}\t卡文={b or ''}")
    open(ROOT + r"\_work\fields_desc.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    marks = collections.Counter(l.split("\t")[0] for l in lines)
    print("series from texts", len(series), dict(marks))
    if "--write" in sys.argv:
        write_fields(series, card_terms)


# game terms of Lumen's Call (GLOSSARY.md) that some card text also quotes
GAME_TERMS = {"Aether", "Charmer", "Counter", "Familiar", "Relic", "Curse", "Lumen", "Bounty", "Treasure", "Trophy",
              "Badge", "Rift", "Bonfire"}
# names the user set by hand; they win over the card texts (which write True Draco and True King both as 真龙)
MANUAL = {"True Draco": "真龙士", "True King": "真龙皇"}
NAME_LIKE = re.compile(r"[A-Z@][A-Za-z0-9'’.\-/!&☆]*(?: (?:[A-Z0-9][A-Za-z0-9'’.\-/!&☆]*|of|the|and|de|du|la|-))*")


def write_fields(series, card_terms):
    """translations/fields.json with the card texts' names: a card's own name is its MyCard name (when the texts
    quote it as that card, not as a series of the same name), a series name the one its cards' texts use.
    Everything else in fields.json is kept. The old → new values go to _work/fields_desc_changes.json."""
    path = ROOT + r"\translations\fields.json"
    fields = json.load(open(path, encoding="utf-8"))
    cn, _ = dicts.card_dicts(Game().card_db_dir)
    changes = {}
    for term, zh in list(fields.items()):
        if term in card_terms and term in cn and cn[term] != zh:
            changes[term] = (zh, cn[term])
            fields[term] = cn[term]
    for term, zh in series.items():
        if term in GAME_TERMS or term in cn or term != term.strip() or not NAME_LIKE.fullmatch(term) \
                or len(term.split()) > 6 or not CJK.search(zh) or len(zh) > 16 or zh.endswith(("·", "-", "－")) \
                or re.search(r"[，。：；]|对方|破坏|加入|选", zh):
            continue
        if fields.get(term) != zh:
            if term in fields:
                changes[term] = (fields[term], zh)
            fields[term] = zh
    for term, zh in MANUAL.items():
        if fields.get(term) != zh:
            if term in fields:
                changes[term] = (fields[term], zh)
            fields[term] = zh
    json.dump(dict(sorted(fields.items())), open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # kept across runs: align_names.py replaces each old value wherever a translation still has it
    log = ROOT + r"\_work\fields_desc_changes.json"
    try:
        all_changes = json.load(open(log, encoding="utf-8"))
    except (OSError, ValueError):
        all_changes = {}
    all_changes.update(changes)
    json.dump(all_changes, open(log, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("fields.json", len(fields), "changed", len(changes))
    for term, (a, b) in changes.items():
        print(f"  {term}: {a} → {b}")


CJK = re.compile(r"[\u4e00-\u9fff]")


if __name__ == "__main__":
    main()
