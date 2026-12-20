"""Find values that are UTF-8 Chinese read as GBK (mojibake), and try to recover them."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TR = ROOT / "translations"


def repair(s: str):
    """The original if ``s`` is GBK-mojibake of UTF-8 text, else None. '?' marks a lost byte: rejected."""
    if "?" in s or "\ufffd" in s:
        return None
    try:
        b = s.encode("gbk")
    except UnicodeEncodeError:
        return None
    try:
        t = b.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if t == s or not any("\u4e00" <= c <= "\u9fff" for c in t):
        return None
    return t


rows = []
for p in sorted(TR.rglob("*.json")):
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        print("unreadable", p, e)
        continue
    for en, zh in data.items():
        if not isinstance(zh, str) or not zh:
            continue
        fixed = repair(zh)
        if fixed is not None:
            rows.append((str(p.relative_to(TR)), en, zh, fixed))
print("mojibake values:", len(rows))
for r in rows[:40]:
    print(r[0], "|", r[2][:40], "->", r[3][:40])

# the '?'-damaged ones: still mojibake-shaped, one lost byte
def shape(s):
    return sum(s.count(c) for c in "锛銆鐨勪竴鏄浜嗕笉") >= 2
bad = []
for p in sorted(TR.rglob("*.json")):
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        continue
    for en, zh in data.items():
        if isinstance(zh, str) and ("?" in zh or "\ufffd" in zh) and shape(zh):
            bad.append((str(p.relative_to(TR)), en, zh))
print("damaged-mojibake values:", len(bad))
for r in bad[:20]:
    print(r[0], "|", r[2][:50])
