"""The dictionaries: card names and texts (the Chinese card database matched to BabelCDB by passcode), the
engine's system strings, and the hand-made translations in ``translations/``."""
import collections
from contextlib import closing
from itertools import count
import json
import re
import sqlite3

from .paths import ROOT

ZH_CDB = ROOT / "data" / "zh-cards.cdb"
TRANSLATIONS = ROOT / "translations"
# ygo_engine.cards: the host shows BabelCDB texts without this note
_UNOFFICIAL = re.compile(r"\s*\* The above text is unofficial and describes the card's functionality in the OCG\.\s*$")
_SYSTEM_SOURCE = re.compile(r"^!(?:system|victory|counter)\s+(?:0x[0-9a-fA-F]+|\d+)\s+(.+)$")
_SYSTEM_FORMAT = re.compile(r"%(?:ls|lld|llu|[sduxXc])|\{(\d*)(?::[dX])?\}")
PLACEHOLDER = re.compile(r"\{(\w*)\}")


def _majority(votes):
    return {en: c.most_common(1)[0][0] for en, c in votes.items()}


# what a card's effect string does, in both languages: a pair is taken only when it says the same thing
_EFFECT_WORDS = [
    (r"special summon", "特殊召唤"), (r"\bdestroy", "破坏"), (r"\bdraw", "抽"), (r"\bbanish", "除外"),
    (r"\bequip", "装备"), (r"\battack", "攻击"), (r"\bdamage", "伤害"), (r"\bnegate", "无效"),
    (r"\b(?:add|search)", "手卡|检索|加入"), (r"\bdiscard", "丢弃"), (r"\btribute", "解放"),
    (r"\bset\b", "盖放"), (r"\bfusion", "融合"), (r"\bsynchro", "同调"), (r"\bxyz", "超量"),
    (r"\b(?:lp|life points)\b", "基本分"), (r"\bgraveyard|\bgy\b", "墓地"), (r"\bshuffle", "回到卡组|洗"),
    (r"\breturn", "回到|返回"), (r"\bcontrol", "控制"),
]
_EFFECT_WORDS = [(re.compile(e, re.I), re.compile(z)) for e, z in _EFFECT_WORDS]
_EFFECT_COLUMNS = [f"str{i}" for i in range(1, 17)]

def _same_effect(en, zh):
    """Whether the Chinese effect string ``zh`` is plausibly the English ``en``: every action the English
    names is in the Chinese, and it names at least one."""
    hits = [z for e, z in _EFFECT_WORDS if e.search(en)]
    return bool(hits) and all(z.search(zh) for z in hits)


def card_dicts(card_db_dir, official_names=None, *, display_names=None):
    """(names, texts): English card name -> Chinese, English card text (and effect string) -> Chinese."""
    zh = sqlite3.connect(f"{ZH_CDB.resolve().as_uri()}?mode=ro", uri=True)
    cols = ["name", "desc", *_EFFECT_COLUMNS]
    zh_rows = {r[0]: r[1:] for r in zh.execute(f"select id, {', '.join(cols)} from texts")}
    zh.close()
    names, texts = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for cdb in sorted(card_db_dir.glob("*.cdb")):
        con = sqlite3.connect(f"{cdb.resolve().as_uri()}?mode=ro", uri=True)
        for row in con.execute(f"select id, {', '.join(cols)} from texts"):
            z = zh_rows.get(row[0])
            if z is None:
                continue
            en_name, en_desc, zh_name, zh_desc = row[1], row[2], z[0], z[1]
            if en_name and zh_name and en_name != zh_name:
                names[en_name][zh_name] += 1
                # The game may display a printed name different from BabelCDB's spelling.
                display_name = (display_names or {}).get(row[0])
                if display_name and display_name != en_name and display_name != zh_name:
                    names[display_name][zh_name] += 1
            if en_desc and zh_desc:
                variants = {en_desc, _UNOFFICIAL.sub("", en_desc), en_desc.replace("\r\n", "\n"),
                            _UNOFFICIAL.sub("", en_desc).replace("\r\n", "\n")}
                # The game can replace an old card name with its printed name before sending the card text
                # to the page (e.g. "Red Dragon Archfiend's Chain" -> "... Chains"). Keep both source
                # spellings so the exact card-description translation still matches after that rewrite.
                for variant in tuple(variants):
                    official = variant
                    for old, new in (official_names or {}).items():
                        if isinstance(new, str):
                            official = official.replace(f'"{old}"', f'"{new}"')
                    variants.add(official)
                for variant in variants:
                    texts[variant][zh_desc.replace("\r\n", "\n")] += 1
            # the two databases do not always number a card's effect strings alike (EDOPro adds its own
            # "Activate 1 of these effects" in front): only cards with as many strings on both sides, and
            # only long, card-specific ones ("Discard" would otherwise become 手牌丢弃 on every button)
            en_strs = [x for x in row[3:] if x and x.strip()]
            zh_strs = [x for x in z[2:] if x and x.strip()]
            if len(en_strs) != len(zh_strs):
                continue
            pairs = list(zip(en_strs, zh_strs, strict=True))
            if not all(_same_effect(a, b) for a, b in pairs):
                continue
            for en_s, zh_s in pairs:
                if len(en_s.split()) >= 4:
                    texts[en_s][zh_s] += 1
        con.close()
    return _majority(names), _majority(texts)


def card_effect_sources(card_db_dir):
    """English option labels with their database, card number, card name and effect slot."""
    sources = collections.defaultdict(list)
    for cdb in sorted(card_db_dir.glob("*.cdb")):
        with closing(sqlite3.connect(f"{cdb.resolve().as_uri()}?mode=ro", uri=True)) as con:
            for code, name, *labels in con.execute(f"select id, name, {', '.join(_EFFECT_COLUMNS)} from texts"):
                for slot, label in enumerate(labels, 1):
                    if label and label.strip():
                        sources[label].append({"database": cdb.name, "card_id": code, "card_name": name,
                                               "slot": f"str{slot}"})
    return sources


def system_sources(strings_conf):
    """Source texts from the installed English engine configuration."""
    if strings_conf is None:
        return []
    return list(dict.fromkeys(
        match[1] for line in strings_conf.read_text(encoding="utf-8-sig").splitlines()
        if (match := _SYSTEM_SOURCE.match(line.strip()))
    ))


def system_strings():
    """Translate system prompts, win reasons and counters by their English text."""
    translations = {}
    for text, zh in load_translations("system").items():
        indexes = count()
        key = _SYSTEM_FORMAT.sub(lambda m: "{p" + (m[1] or str(next(indexes))) + "}", text)
        translations[key] = zh
    return split_templates(translations)


def load_translations(name):
    """The ``name`` table (``translations/<name>.json``, or for content ``translations/content/*.json``):
    {English: Chinese}; entries without a translation are left out."""
    from . import tables

    if name in ("common", "enums", "words"):
        path = TRANSLATIONS / f"{name}.json"
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    else:
        data = tables.load(name)
    return {en: zh for en, zh in data.items() if isinstance(zh, str) and zh.strip() and zh != en}


def _plurals(en):
    """Placeholders that only add an English plural ("card{p1}", "Draws {p0} card{p1}"): right after a
    letter, with no letter after, in a text with more than one placeholder."""
    ph = PLACEHOLDER.findall(en)
    if len(set(ph)) < 2:
        return set()
    suffixes = re.findall(r"([A-Za-z]+)\{(\w+)\}(?![A-Za-z])", en)
    # These suffixes carry values or qualifiers, e.g. "Lv3" and "45 gold each".
    return {name for word, name in suffixes if word.lower() not in {"lv", "gold"}}


def split_templates(table):
    """(exact, templates): entries with ``{name}`` placeholders whose translation keeps them are templates.
    A plural placeholder is taken out of the Chinese (it has no plural), so a stray "s" never shows."""
    exact, templates = {}, {}
    for en, zh in table.items():
        ph = PLACEHOLDER.findall(en)
        if ph:
            plural = _plurals(en)
            zh = PLACEHOLDER.sub(lambda m: "" if m.group(1) in plural else m.group(0), zh)
            if set(PLACEHOLDER.findall(zh)) | plural == set(ph):
                templates[en] = zh
        else:
            exact[en] = zh
    return exact, templates


# a run of English words in a Chinese translation, with the quotes that may wrap a card name
_ENGLISH_RUN = re.compile(r"([\"“「『]?)([A-Za-z0-9][A-Za-z0-9 '’\-,.!?&:/@#]*[A-Za-z0-9!?#])([\"”」』]?)")
_CJK = r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]"
_SPACE_AT_BRACKET = re.compile(rf"(?<={_CJK}) +(?=「)|(?<=」) +(?={_CJK})")
# card names that are also something else in this game's texts
NOT_CARDS = {"Discord", "Shooting Star", "Spirit Caller", "Lumen", "Aether", "Champion", "Legendary", "Trophy"}


class CardNamer:
    """Puts the Chinese card name in place of an English one that a translation kept: ``Starving Venom`` →
    「捕食植物 饥饿毒液融合龙」. Names of one short word are left alone (too easily an ordinary word), and so
    are names inside a 《title》."""

    MAX_WORDS = 14

    def __init__(self, names):
        self.names = {en: zh for en, zh in names.items()
                      if (len(en) >= 6 or " " in en) and en not in NOT_CARDS}

    @staticmethod
    def _quoted(zh):
        return zh if "「" in zh else "「" + zh + "」"

    def _words(self, run):
        words = run.split(" ")
        out, i = [], 0
        while i < len(words):
            for j in range(min(len(words), i + self.MAX_WORDS), i, -1):
                cand = " ".join(words[i:j])
                core = cand.rstrip(",.:;")
                zh = self.names.get(cand) or self.names.get(core)
                if zh is not None:
                    tail = cand[len(core):] if self.names.get(cand) is None else ""
                    out.append((True, self._quoted(zh) + tail))
                    i = j
                    break
            else:
                out.append((False, words[i]))
                i += 1
        return out

    def __call__(self, text):
        if not re.search(r"[\u4e00-\u9fff]", text):
            return text  # not a Chinese translation (code kept as it was)

        def repl(m):
            lead, run, trail = m.groups()
            if PLACEHOLDER.fullmatch(run) or "{" in run:
                return m.group(0)
            before = text[:m.start()]
            if before.count("《") > before.count("》"):
                return m.group(0)  # a title (《游戏王GX Spirit Caller》)
            whole = self.names.get(run)
            if whole is not None:
                return self._quoted(whole)  # the quotes around it are replaced too
            parts = self._words(run)
            if not any(hit for hit, _ in parts):
                return m.group(0)
            if not all(hit for hit, _ in parts):
                return m.group(0)  # 「T.G. Beast」: a name cut in half would read worse than English
            body = ""
            for k, (hit, piece) in enumerate(parts):
                if k and not hit and not parts[k - 1][0]:
                    body += " "  # between two English words; none next to a 「name」
                body += piece
            return lead + body + trail

        return _SPACE_AT_BRACKET.sub("", _ENGLISH_RUN.sub(repl, text))
