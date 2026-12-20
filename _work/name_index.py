r"""Write translations/NAME_INDEX.md: every card/series name the English texts mention, the Chinese name the
game shows for it, the translations that do not use that name, and the English names still left in the
Chinese. A record to align names by hand (new texts included); the patch does not read it.

    python\python.exe _work\name_index.py
"""
import collections, json, re, sys, time
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
sys.path.insert(0, ROOT + r"\_work")
from lumens_zh import dicts, tables
from lumens_zh.paths import Game
from bake_game_cards import GAME_CARDS
from bake_series import series_terms

OUT = dicts.TRANSLATIONS / "NAME_INDEX.md"
CJK = re.compile(r"[\u4e00-\u9fff]")
MAX_WORDS = 14
LEAD, TRAIL = "\"“'(（「", "\"”'),.:;?!）」"
# English the translations keep on purpose (rules terms, products, abbreviations)
KEEP = {"LP", "ATK", "DEF", "No.", "LV", "OTK", "FTK", "CEO", "AI", "HSR", "D/D", "ACE", "PSY", "GY", "EXP",
        "Yu-Gi-Oh", "Yu-Gi-Oh!", "Duel Links", "Master Duel", "Markdown", "Konami", "OCG", "TCG", "MyCard"}


def lexicon():
    """English name -> (Chinese, source), in the order the patch trusts them."""
    lex = {}
    for en, zh in dicts.load_translations("fields").items():
        lex[en] = (zh, "fields.json")
    known = {**tables.load("content"), **tables.load("ui"), **tables.load("host")}
    for en in GAME_CARDS:
        if known.get(en):
            lex[en] = (known[en], "游戏原创")
    cards, _ = dicts.card_dicts(Game().card_db_dir)
    for en, zh in cards.items():
        lex[en] = (zh, "卡片库")
    return lex


def entries():
    """(file stem, English, Chinese) of every translated entry."""
    paths = [p for p in tables.files("content") if p.stem != tables.UNUSED]
    paths += [dicts.TRANSLATIONS / f"{n}.json" for n in ("ui", "host", "common")]
    for path in paths:
        for en, zh in json.loads(path.read_text(encoding="utf-8")).items():
            if isinstance(zh, str) and CJK.search(zh):
                yield path.stem, en, zh


def norm(s):
    return re.sub(r"[「」『』\"“”\s]", "", s)


def mentions(en, lex, unquoted_fields):
    """The names in the English text, longest first, each word used once."""
    spans = [(m.start(), m.end()) for m in re.finditer(r"\S+", en)]
    out, i = [], 0
    while i < len(spans):
        for j in range(min(len(spans), i + MAX_WORDS), i, -1):
            raw = en[spans[i][0]:spans[j - 1][1]]
            quoted = raw[:1] in "\"“"
            cand = raw.lstrip(LEAD)
            for c in (cand, cand.rstrip(TRAIL)):
                hit = lex.get(c)
                if hit is None or not c[:1].isupper() or c in dicts.NOT_CARDS:
                    continue
                if hit[1] == "fields.json" and not quoted and c not in unquoted_fields:
                    continue
                if hit[1] == "卡片库" and len(c) < 6 and " " not in c:
                    continue
                out.append(c)
                i = j
                break
            else:
                continue
            break
        else:
            i += 1
    return out


def leftovers(zh):
    """Capitalised English runs left in a Chinese translation."""
    zh = dicts.PLACEHOLDER.sub(" ", zh)
    for m in re.finditer(r"[A-Z][A-Za-z0-9'’\-.!&]*(?:[ ,]+(?:[A-Z0-9][A-Za-z0-9'’\-.!&]*|of|the|and|in|de|la|du|to))*", zh):
        run = m.group(0).rstrip(" ,.-")
        if len(run) < 3 or run in KEEP or re.fullmatch(r"[A-Z0-9.\-/]{1,4}", run):
            continue
        yield run


def candidates(run, lex):
    """Card names that contain ``run`` as whole words (a short name: "Imsety" → Imsety, Glory of Horus)."""
    pat = re.compile(r"(?<![A-Za-z])" + re.escape(run) + r"(?![A-Za-z])")
    hits = [en for en, (zh, src) in lex.items() if src != "fields.json" and pat.search(en)]
    hits.sort(key=lambda en: (not en.startswith(run), len(en)))
    return hits


def main():
    from align_names import NOT_NAMES  # reviewed: not that card here, or another accepted rendering
    lex = lexicon()
    fields = {en: zh for en, (zh, src) in lex.items() if src == "fields.json"}
    unquoted_fields = set(series_terms(fields))
    fields = dicts.load_translations("fields")
    seen = collections.defaultdict(lambda: [0, set()])
    mismatches = collections.defaultdict(list)
    left = collections.defaultdict(lambda: [0, set()])
    for stem, en, zh in entries():
        zh_n = norm(zh)
        for name in mentions(en, lex, unquoted_fields):
            seen[name][0] += 1
            seen[name][1].add(stem)
            want = lex[name][0]
            alt = {want, fields.get(name, want)}
            if name not in NOT_NAMES and not any(norm(a) in zh_n for a in alt) and name not in zh \
                    and (name, zh) not in {(a, c) for a, _, c in mismatches[stem]}:
                mismatches[stem].append((name, en, zh))
        for run in leftovers(zh):
            left[run][0] += 1
            left[run][1].add(stem)

    def where(files):
        return ",".join(sorted(files))

    def cut(s, n=220):
        s = s.replace("\n", " / ")
        return s if len(s) <= n else s[:n] + "…"

    lines = [
        "# 名称对照与对齐记录",
        "",
        f"自动生成：`python\\python.exe _work\\name_index.py`（{time.strftime('%Y-%m-%d')}）。翻译表或卡片库更新后重跑。",
        "补丁不读这个文件，它用来人工对齐译名：新增文本照这里的中文名翻，不一致的按这里改。",
        "",
        "中文名的来源（优先级从高到低）：卡片库＝MyCard；游戏原创＝游戏自制卡在翻译表里的译名；"
        "fields.json＝系列/字段名。候选结果应结合 MyCard 卡文和上下文人工核对。",
        "",
    ]
    n_mis = sum(len(v) for v in mismatches.values())
    lines += [f"## 一、译名不一致（{n_mis} 条）", "",
              "英文原文提到了这个名字，译文里却没有用对照的中文名（可能是另译、漏译或仍是英文）。"
              "已审过、确认不是那张卡或另有通行译法的名字（`_work/align_names.py` 的 NOT_NAMES）不列。", ""]
    for stem in sorted(mismatches):
        lines += [f"### {stem}", ""]
        for name, en, zh in mismatches[stem]:
            want, src = lex[name]
            note = "；一个词，可能只是普通英文" if " " not in name else ""
            lines += [f"- **{name}** → {want}（{src}{note}）", f"  - 原文：{cut(en)}", f"  - 译文：{cut(zh)}"]
        lines.append("")

    resolvable, partial, unknown = [], [], []
    for run, (n, files) in sorted(left.items(), key=lambda kv: (-kv[1][0], kv[0])):
        if run in lex:
            note = "；游戏里另有含义，不换" if run in dicts.NOT_CARDS else ""
            resolvable.append(f"- `{run}` ×{n} [{where(files)}] → {lex[run][0]}（{lex[run][1]}{note}）")
            continue
        cands = candidates(run, lex)
        if cands:
            shown = "；".join(f"{c}＝{lex[c][0]}" for c in cands[:6]) + ("；…" if len(cands) > 6 else "")
            partial.append(f"- `{run}` ×{n} [{where(files)}] → 候选：{shown}")
        else:
            unknown.append(f"- `{run}` ×{n} [{where(files)}]")
    lines += [f"## 二、译文里仍是英文的名字", "",
              f"### 完整名字，可直接换成中文（{len(resolvable)} 个）", ""] + resolvable + [""]
    lines += [f"### 简称/部分名字，需按上下文选卡（{len(partial)} 个）", ""] + partial + [""]
    lines += [f"### 卡片库里找不到（{len(unknown)} 个：人名、作者、赛事、游戏原创等）", ""] + unknown + [""]

    lines += [f"## 三、名称对照表（{len(seen)} 个）", "",
              "英文原文里出现过的名字和它的中文名，按字母排序。标 ⚠ 的单词卡名同时是别的卡名的一部分，"
              "原文可能是那些卡的简称（如 Kashtira 卡组里的 Fenrir 指「俱舍怒威族·芬里尔狼」，不是「芬里尔」），"
              "翻译和替换前看上下文。", ""]
    for name in sorted(seen, key=str.lower):
        n, files = seen[name]
        zh, src = lex[name]
        note = ""
        if " " not in name and src != "fields.json":
            # a one-word card that is also a short name of others ("Fenrir" of Kashtira Fenrir)
            longer = [c for c in candidates(name, lex) if c != name]
            if longer:
                note = " ⚠ 也可能是简称：" + "；".join(f"{c}＝{lex[c][0]}" for c in longer[:3]) + ("；…" if len(longer) > 3 else "")
        lines.append(f"- {name} → {zh}（{src}）×{n} [{where(files)}]{note}")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    print(f"{OUT}: 不一致 {n_mis}，仍是英文 {len(resolvable)}/{len(partial)}/{len(unknown)}，对照 {len(seen)}")


if __name__ == "__main__":
    main()
