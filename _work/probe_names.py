"""Print the card names the game shows (card database + names.json) for English names containing any argument.
With --text: cards whose English text contains the argument, with their Chinese name and text."""
import io, sqlite3, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
from lumens_zh import dicts
from lumens_zh.paths import Game

out = io.open(ROOT + r"\_work\probe.txt", "w", encoding="utf-8")
args = sys.argv[1:]
if args[:1] == ["--text"]:
    zh = sqlite3.connect(str(dicts.ZH_CDB))
    for cdb in sorted(Game().card_db_dir.glob("*.cdb")):
        for cid, name, desc in sqlite3.connect(str(cdb)).execute("select id, name, desc from texts"):
            for q in args[1:]:
                if desc and q in desc:
                    z = zh.execute("select name, desc from texts where id=?", (cid,)).fetchone() or ("", "")
                    out.write(f"[{q}] {name} | {z[0]}\n  EN: {desc[:300]}\n  ZH: {z[1][:300]}\n")
    sys.exit()
names, _ = dicts.card_dicts(Game().card_db_dir)
names.update(dicts.load_translations("names"))
for q in args:
    for en, zh in sorted(names.items()):
        if q.lower() in en.lower():
            out.write(f"{en}\t{zh}\n")
