r"""The game's own cards (not in any card database) by the names their tables give them, in the other
translations that kept them in English: "Grave Moon Rite" → 「墓月仪式」.

    python\python.exe _work\bake_game_cards.py
"""
import json, re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts, tables

GAME_CARDS = ["Grave Moon Rite", "Blood Moon Matriarch", "Ember Archivist", "Lumen, the Last Light",
              "Big Ember Wyrmling", "Abyssal Leviathan Regent", "Nebula Snare", "Twin-Star Chimera",
              "Skyward Pilgrimage", "Ember Wyrmling", "Clockwork Sentry"]


def main():
    known = {**tables.load("content"), **tables.load("ui"), **tables.load("host")}
    zh_of = {en: known[en] for en in GAME_CARDS if known.get(en)}
    CJK = re.compile(r"[\u4e00-\u9fff]")
    pattern = re.compile(r"[「『\"“']?\b(" + "|".join(re.escape(n) for n in sorted(zh_of, key=len, reverse=True))
                         + r")\b[」』\"”']?")

    for path in tables.files("content") + [dicts.TRANSLATIONS / "ui.json", dicts.TRANSLATIONS / "host.json"]:
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = 0
        for en, zh in data.items():
            if en in zh_of or not isinstance(zh, str) or not CJK.search(zh):
                continue
            new = pattern.sub(lambda m: "「" + zh_of[m.group(1)] + "」", zh)
            new = re.sub(r"(?<=[\u4e00-\u9fff，。；：]) +(?=「)|(?<=」) +(?=[\u4e00-\u9fff，。；：])", "", new)
            if new != zh:
                data[en] = new
                changed += 1
        if changed:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="")
            print(f"{path.name}: {changed}")


if __name__ == "__main__":
    main()

