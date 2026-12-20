r"""Series/archetype names from fields.json left unquoted in the content translations ("每只 Horus 怪兽" →
"每只「荷鲁斯」怪兽"). Only names that are not ordinary English words, as whole words next to Chinese text.

    python\python.exe _work\bake_series.py [--dry]
"""
import collections, json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables

# fields that are also ordinary words or too short to be sure of
COMMON = {"Over", "Core", "Cloud", "Gates", "Fusion", "Warrior", "Number", "Hole", "Magic", "Fire", "Black", "White",
          "Yellow", "Change", "Unknown", "Saber", "Goblin", "Magnet", "Void", "Xyz", "Toy", "Nimble", "Frog",
          "Penguin", "Alien", "Chaos", "Crystal", "Cyber", "Puppet", "Fossil", "Galaxy", "Photon", "Heraldry",
          "Ninja", "Possessed", "Favorite", "Infestation", "Nitro", "Junk", "Scrap", "Machina", "Millennium",
          "Gladiator", "Worm", "Vampire", "Fabled", "Archfiend", "Djinn", "Gaia", "Watt", "Supay", "Sisters",
          "Utopic", "Predap", "Invocation", "Polymerization", "Ritual Beast", "Toon", "HERO", "Neos", "Relinquished",
          "Iron Core", "Tachyon", "Duston", "Timelord", "Batteryman", "Lo", "Hamon", "Uria", "Raviel"}


_ORDINARY = None


def _ordinary_words():
    """Words and two/three-word phrases the game's English texts use in lower case ("venom", "heart"): a
    series of that name is an ordinary word there, only recognised in quotes."""
    global _ORDINARY
    if _ORDINARY is None:
        _ORDINARY = set()
        for name in ("content", "ui", "host"):
            for en in tables.load(name):
                words = re.findall(r"[a-z][a-z'\-]*", re.sub(r"[A-Z][\w'\-]*", " | ", en))
                _ORDINARY.update(words)
                _ORDINARY.update(" ".join(words[i:i + n]) for n in (2, 3) for i in range(len(words) - n + 1))
    return _ORDINARY


def series_terms(fields):
    """The fields.json names safe to recognise without quotes."""
    ordinary = _ordinary_words()
    return {t: z for t, z in fields.items()
            if t not in COMMON and len(t) >= 4 and re.fullmatch(r"[A-Z][A-Za-z'\-]+(?: [A-Z][A-Za-z'\-]+)*", t)
            and t.lower() not in ordinary}


def main():
    dry = "--dry" in sys.argv
    terms = series_terms(dicts.load_translations("fields"))
    pattern = re.compile(r"(?<![A-Za-z\-「“\"'])(" + "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
                         + r")(?![A-Za-z\-」”\"'])")
    cjk = re.compile(r"[\u4e00-\u9fff]")
    space = re.compile(r"(?<=[\u4e00-\u9fff，。；：、（）]) +(?=「)|(?<=」) +(?=[\u4e00-\u9fff，。；：、（）])")
    hits = collections.Counter()
    for path in tables.files("content"):
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = 0
        for en, zh in data.items():
            if not isinstance(zh, str) or not cjk.search(zh) or en in terms:
                continue

            def repl(m):
                hits[m.group(1)] += 1
                return "「" + terms[m.group(1)] + "」"

            new = space.sub("", pattern.sub(repl, zh))
            if new != zh:
                data[en] = new
                changed += 1
                if dry and changed <= 3:
                    print("   ", zh[:160], "\n => ", new[:160])
        if changed:
            print(f"{path.name}: {changed}")
            if not dry:
                path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
    print(sorted(hits.items(), key=lambda kv: -kv[1]))


if __name__ == "__main__":
    main()
