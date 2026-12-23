"""Lumen's Call Chinese patch (zh-patch): translates the text the host sends to the page.

Installed by zh-patch into the start-up update's ``ygo_host`` package; ``server.py`` calls ``install`` at its
end. The game itself keeps running in English (card names, card text and content as the rules, the bots and
the AI read them); only the frames that go to the page and the card endpoints are translated, with the
dictionary ``zh_data.json`` next to this file. Any failure leaves the text as it was.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_DIR = Path(__file__).resolve().parent
DATA = _DIR / "zh_data.json"
CLEAR_CACHE = _DIR / "zh_clear_cache"
_PLACEHOLDER = re.compile(r"\{(\w*)\}")
_LETTER = re.compile(r"[A-Za-z]")
_LETTERS = re.compile(r"[A-Za-z]")
_WORD = re.compile(r"[A-Za-z]{2,}")
_ENGLISH_WORD = re.compile(r"\b[A-Z]?[a-z]{2,}\b")
_DROP = frozenset({"effect_span"})
# skipped keys (ids elsewhere) that also carry a text the page shows: a mini-game prize tier's condition, an
# event's place name, the path a reward card comes from
_SHOWN_SKIPPED = frozenset({"needs", "location", "path"})
_SENTENCE = re.compile(r"[.!?:;] |[.!?]$")
_SENTENCES = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“])")
_CJK_END = re.compile(r"[\u3000-\u303f\uff00-\uffef\u4e00-\u9fff]$")
# texts the dictionary has no translation for, written where zh-patch can pick them up (``misses`` in the
# dictionary: zh-patch/translations/_misses.jsonl)
MISSES: list[Path] = []
MISSES_MAX = 3000
_missed: set[str] = set()


def _note_miss(s: str) -> None:
    if not MISSES or s in _missed or len(_missed) >= MISSES_MAX:
        return
    _missed.add(s)
    try:
        with MISSES[0].open("a", encoding="utf-8") as f:
            f.write(json.dumps(s, ensure_ascii=False) + "\n")
    except OSError:
        pass
CACHE_MAX = 200_000
TEMPLATE_MAX = 400


class Translator:
    def __init__(self, data: dict[str, Any]) -> None:
        self.exact: dict[str, str] = data.get("exact", {})
        self.names: dict[str, str] = data.get("names", {})
        self.words: dict[str, str] = data.get("words", {})
        self.system: dict[str, str] = data.get("system", {})
        self.archetypes: dict[str, str] = data.get("archetypes", {})
        self.skip_keys = frozenset(data.get("skip_keys", ()))
        self.cache: dict[str, str] = {}
        self.depth = 0  # only a text the host sent is a miss; the parts tried below are not
        self.templates: list[tuple[str, tuple[re.Pattern[str], ...], list[str], str]] = []
        # by the longest word of each template's longest literal part: a text only tries the templates
        # whose word it contains
        self.by_word: dict[str, list[int]] = {}
        for en, zh in data.get("templates", {}).items():
            parts = _PLACEHOLDER.split(en)  # literal, name, literal, name, ...
            literals, names = parts[0::2], parts[1::2]
            anchor = max(literals, key=len)
            if len(anchor.strip()) < 3:
                continue
            # a filled-in part may be empty (the plural "s" of one card) and never spans lines; tried short
            # and long ("Gives {p0} {p1} ATK": the card's whole name, not its first word)
            patterns = tuple(
                re.compile("".join(re.escape(lit) + (group if i < len(names) else "")
                                   for i, lit in enumerate(literals)) + r"\Z")
                for group in ("([^\n]*?)", "([^\n]*)")
            )
            words = _WORD.findall(anchor)
            self.by_word.setdefault(max(words, key=len) if words else "", []).append(len(self.templates))
            self.templates.append((anchor, patterns, names, zh))

    # ------------------------------------------------------------------ strings
    def text(self, s: str) -> str:
        self.depth += 1
        try:
            return self._text(s)
        finally:
            self.depth -= 1

    def collection_hint(self, value: str) -> str:
        match = re.fullmatch(r"Win with (.+?)( on Hard)?", value)
        if not match:
            return self.text(value)
        core, hard = match.groups()
        name = self.words.get(core) or self.exact.get(core) or self.names.get(core) or core
        return f"使用{name}核心{'在困难难度' if hard else ''}获胜"

    def _text(self, s: str) -> str:
        hit = self.names.get(s)
        if hit is not None:
            return hit
        hit = self.exact.get(s)
        if hit is not None:
            return hit
        # The boss joins a black-fire line and a graveyard recovery at a colon.
        fire = re.fullmatch(
            r"(?:(.+[.!?])\s+)?(.+?) burns with black fire fed by (.+?): "
            r"(.+?) comes back from my Graveyard to my hand!", s)
        if fire:
            intro, dragon, fuel, recovered = fire.groups()
            return ((self.text(intro) if intro else "") +
                    f"{self.text(dragon)}燃起由{self.text(fuel)}助燃的黑色火焰："
                    f"{self.text(recovered)}从我的墓地回到手卡！")
        # Statue riddle feedback is assembled from several independently translated parts.
        reveal = re.fullmatch(
            r"The (left|right) statue told the truth \(you were (right|wrong)\)\. "
            r"The play: (.+) \((right|wrong)\)\. (.+)", s, re.S)
        if reveal:
            side, guess, play, result, explanation = reveal.groups()
            return (f"{'左' if side == 'left' else '右'}边的雕像说了真话"
                    f"（你{'答对' if guess == 'right' else '答错'}了）。打法："
                    f"{self.text(play).rstrip('。.!')}（{'正确' if result == 'right' else '错误'}）。"
                    f"{self.text(explanation)}")
        # Cheat-story clauses attach an English possessive to a card name.
        # Only translate it when the remainder is a known card name.
        possessive = re.fullmatch(r"(my|My|your|Your) (.+)", s)
        if possessive:
            owner, name = possessive.groups()
            translated_name = self.names.get(name)
            if translated_name is not None:
                return ("我的" if owner.lower() == "my" else "你的") + translated_name
        # Mission requirements insert this count into a larger translated sentence.
        run_count = re.fullmatch(r"(a|\d+)( Hard)? runs?", s)
        if run_count:
            count, hard = run_count.groups()
            return ("1" if count == "a" else count) + "次" + ("困难" if hard else "") + "冒险"
        if len(s) < 3 or not _LETTER.search(s):
            return s
        # the host glues texts together ("{name} {description}"): the spaces around it are kept, the words
        # looked up without them
        lead = s[:len(s) - len(s.lstrip())]
        tail = s[len(s.rstrip()):]
        core = s.strip()
        if core != s:
            hit = self.names.get(core) or self.exact.get(core)
            if hit is not None:
                return lead + hit + tail
        # a name or heading that ends a sentence ("Simultaneous Exhibition. He duels..."): its own
        # translation, with the sentence's punctuation
        if core and core[-1] in ".!?":
            base = core[:-1].rstrip()
            hit = self.names.get(base) or self.exact.get(base)
            if hit is not None and len(base) >= 3:
                return lead + hit + {".": "。", "!": "！", "?": "？"}[core[-1]] + tail
        cached = self.cache.get(s)
        if cached is not None:
            return cached
        # several lines (an upgraded card's text): line by line, before a template could take the whole;
        # a template only for one line of a message's length
        if "\n" in s:
            out = self._paragraphs(s) or s
        else:
            # the way that leaves the least English: a template can match a text of several parts and
            # leave most of it as it was ("{p0} {p1}"), where taking the parts apart translates them all
            found = [c for c in (((len(s) <= TEMPLATE_MAX or s.startswith("The field is Clear World for this duel (it cannot be removed)."))
                                  and self._template(s)), self._compound(s),
                                 self._segments(s)) if c]
            out = min(found, key=lambda c: len(_LETTERS.findall(c))) if found else s
        if out is s and self.depth == 1 and len(s) >= 40 and " " in s:
            _note_miss(s)
        if len(self.cache) >= CACHE_MAX:
            self.cache.clear()
        self.cache[s] = out
        return out

    def _segments(self, s: str) -> str | None:
        """A text the host put together: "Card name: effect", several sentences one after another (a
        boss's cheat line) or a list. Each part on its own; of the ways that work, the one that leaves the
        least English."""
        found = []
        # The host joins two card names with "and" in multi-target effects.
        # Only split when both sides are known card names, so ordinary prose is untouched.
        left, conjunction, right = s.partition(" and ")
        if conjunction and left in self.names and right in self.names:
            found.append(self.names[left] + "和" + self.names[right])
        clauses = s.split("; ")
        if len(clauses) > 1:
            translated = [self.text(clause) for clause in clauses]
            if all(after != before for before, after in zip(clauses, translated)):
                found.append("；".join(translated))
        head, sep, tail = s.partition(": ")
        if sep and head and tail:
            a, b = self.text(head), self.text(tail)
            if a != head or b != tail:
                found.append(a + "：" + b)
        parts = _SENTENCES.split(s)
        if len(parts) > 1:
            # the longest run of first sentences the dictionary has as one text, then the rest
            # ("You're already losing. Let me make it official." + "You watched the wrong card. ...")
            for k in range(len(parts) - 1, 0, -1):
                zh_head = self.exact.get(" ".join(parts[:k]))
                if zh_head is not None:
                    found.append(zh_head + self.text(" ".join(parts[k:])))
                    break
            done = [self.text(p) for p in parts]
            if done != parts:
                found.append("".join(d if _CJK_END.search(d) else d + " " for d in done[:-1]) + done[-1])
        # a list ("Win 5 runs, Beat Forbidden Sage 5 times"): only when every item is known
        items = s.split(", ")
        if len(items) > 1:
            done = [self.text(p) for p in items]
            if all(d != p for d, p in zip(done, items)):
                found.append("，".join(done))
        return min(found, key=lambda c: len(_LETTERS.findall(c))) if found else None

    def _paragraphs(self, s: str) -> str | None:
        """An upgraded card's text: the printed text, a blank line, then one line per upgrade
        (``ygo_engine.custom.upgrades``). The printed part and each line on their own."""
        if "\n" not in s:
            return None
        i = s.rfind("\n\n")
        while i > 0:
            head = self.exact.get(s[:i])
            if head is not None:
                lines = [self.text(line) if line.strip() else line for line in s[i + 2:].split("\n")]
                return head + "\n\n" + "\n".join(lines)
            i = s.rfind("\n\n", 0, i)
        lines = s.split("\n")
        # no known printed text: translate each line on its own as well, so generated puzzle steps and
        # multi-line instructions can use templates ("Activate '{p0}'", "Attack '{p0}' with '{p1}'").
        done = []
        for line in lines:
            if not line.strip():
                done.append(line)
                continue
            prefix = "-" if line.startswith("-") else ""
            done.append(prefix + self.text(line[1:] if prefix else line))
        return "\n".join(done) if done != lines else None

    def _template(self, s: str) -> str | None:
        tried: set[int] = set()
        best_output, winner_score, winner_anchor_len = None, -1, -1
        winner_english = float("inf")
        for word in ["", *_WORD.findall(s)]:
            for i in self.by_word.get(word, ()):
                if i in tried:
                    continue
                tried.add(i)
                anchor, patterns, names, zh = self.templates[i]
                if anchor not in s:
                    continue
                best, template_best_score = None, -1
                for pattern in patterns:
                    m = pattern.match(s)
                    if m is None:
                        continue
                    values, score = {}, 0
                    for name, value in zip(names, m.groups()):
                        zh_value = self.text(value) if len(value) < len(s) else value
                        if (zh_value == value and value.count(" ") >= 3 and len(anchor.strip()) < 8
                                and anchor != " chose: "):
                            break  # an English sentence in the gap of a short template ("Win {p0}"): only looks right
                        score += len(value) if zh_value != value else 0  # how much of the text it translates
                        values.setdefault(name, zh_value)
                    else:
                        anchor_len = len(anchor.strip())
                        if score > template_best_score:
                            best, template_best_score = values, score
                if best is not None:
                    candidate = _PLACEHOLDER.sub(lambda g: best.get(g.group(1), g.group(0)), zh)
                    english = len(_LETTERS.findall(candidate))
                    if (english < winner_english or
                            (english == winner_english and template_best_score > winner_score) or
                            (english == winner_english and template_best_score == winner_score and
                             len(anchor.strip()) > winner_anchor_len)):
                        best_output = candidate
                        winner_english = english
                        winner_score = template_best_score
                        winner_anchor_len = len(anchor.strip())
        return best_output

    def _phrases(self, words: list[str]) -> tuple[list[str], bool]:
        """``words`` with the known words and phrases ("Dark World", "Big") in Chinese, longest first;
        whether all of them were known."""
        out, i, known = [], 0, True
        while i < len(words):
            for j in range(min(len(words), i + 4), i, -1):
                zh = self.words.get(" ".join(words[i:j]))
                if zh is not None:
                    out.append(zh)
                    i = j
                    break
            else:
                out.append(words[i])
                known = False
                i += 1
        return out, known

    def _compound(self, s: str) -> str | None:
        """A card name with words around it ("Bulwark Big Spellproof Kuriboh", "Kuriboh LV"): the card's
        Chinese name, and the upgrade words before and after it."""
        # Slash upgrades are appended directly to the final word of the base card name.
        words = re.sub(r"(?<=\S)/Assault Mode\b", " /Assault Mode", s).split(" ")
        if not 2 <= len(words) <= 20:
            return None  # a sentence, not a name
        best: tuple[bool, bool, int, str] | None = None
        for i in range(len(words)):
            for j in range(len(words), i, -1):
                if j - i == len(words):
                    continue
                zh = self.names.get(" ".join(words[i:j]))
                if zh is None:
                    continue
                head, head_known = self._phrases(words[:i])
                tail, tail_known = self._phrases(words[j:])
                if _SENTENCE.search(s) and not (head_known and tail_known and (head or tail)):
                    continue
                # the upgrade words apart from the card's name: 【壁垒·巨大·防魔法】命运英雄 血魔-D
                out = ("【" + "·".join(head) + "】" if head_known else " ".join(head) + " ") + zh if head else zh
                if words[j:] == ["Synchron"] and tail_known:
                    out += "".join(tail)
                elif tail:
                    out += "".join(part if part.startswith("/") else " " + part for part in tail)
                # prefer matches whose surrounding words are all known upgrade words (e.g. "Decoy Trap Hole"
                # -> 【诱饵】落穴, not card "Decoy" + unknown "Trap Hole"), then the longest card name
                key = (head_known and tail_known, head_known, j - i)
                if best is None or key > best[:3]:
                    best = (*key, out)
        return best[3] if best is not None else None

    # ------------------------------------------------------------------ JSON
    def _effect_span(self, span: Any, card: Any) -> dict[str, int] | None:
        """Map a known English effect span to its Chinese numbered paragraph; fail closed otherwise."""
        if not isinstance(span, dict) or not isinstance(card, dict):
            return None
        if card.get("name") != "Divine Arsenal AA-ZEUS - Sky Thunder":
            return None
        original = card.get("text")
        start, end = span.get("start"), span.get("end")
        if not isinstance(original, str) or type(start) is not int or type(end) is not int or start < 0 or end <= start:
            return None
        # The host's offsets are UTF-16 code units, like JavaScript string offsets.
        encoded = original.encode("utf-16-le")
        if end * 2 > len(encoded):
            return None
        try:
            selected = encoded[start * 2:end * 2].decode("utf-16-le")
        except UnicodeDecodeError:
            return None
        if not ("detach 2 materials" in selected and "all other cards" in selected):
            return None
        translated = self.text(original)
        match = re.search(r"①[：:].*?(?=\n\s*②[：:]|\Z)", translated, re.S)
        if not match:
            return None
        return {"start": len(translated[:match.start()].encode("utf-16-le")) // 2,
                "end": len(translated[:match.end()].encode("utf-16-le")) // 2}

    def walk(self, node: Any, key: str | None = None, *, effect_option: bool = False, card: Any = None) -> Any:
        if isinstance(node, str):
            # The chain desk uses this group label as an identifier to find its interactive links.
            if key == "group" and node == "The chain":
                return node
            # The judge's memory quiz sends these visible instructions in a normally internal role field.
            if key == "role" and node in {"Answer from memory.", "Handed in.",
                                         "Each of you answers alone.", "Handed in. Your partner is thinking."}:
                return self.exact.get(node, node)
            if key == "archetypes":
                return self.archetypes.get(node, node)
            if key is not None and self._skipped(key):
                # an id or kind stays as it is; under the keys that also carry a shown name or sentence, a text
                # the dictionary has word for word is translated ("needs": "With 5 nets", "path": "Junk Warriors")
                return self.exact.get(node, node) if key in _SHOWN_SKIPPED and node[:1].isupper() else node
            return self.text(node)
        if isinstance(node, dict):
            if isinstance(node.get("card"), dict):
                card = node["card"]
            # upgrade objects (BonfireUpgrade, UpgradeOption, UpgradeChoice, RewardOption with kind=="upgrade"):
            # their display name/label is an upgrade word ("Spellproof", "Decoy"), which may be skipped from
            # exact (unsafe in JS) or collide with a card name ("Decoy" -> 德科平). Look it up in ``words`` first.
            up_key = "name" if "upgrade_id" in node else ("label" if node.get("kind") == "upgrade" else None)
            prompt_kind = node.get("kind") if "prompt_id" in node else None
            # a skipped key keeps its own text (an id, a kind), not what is nested under it ("deck": [cards]);
            # effect_span: the highlighted effect's place in the English text, wrong in the Chinese one
            out = {}
            for k, v in node.items():
                system_prompt = (effect_option and k == "label") or (prompt_kind is not None and k == "title")
                if (k == "hint" and isinstance(v, str) and "core_id" in node
                        and node.get("mark") in ("victory", "hard")):
                    out[k] = self.collection_hint(v)
                elif (k == "name" and isinstance(v, str) and node.get("kind") == "upgrade"
                      and node.get("id") in ("danger", "ancient_gear") and v in self.archetypes):
                    out[k] = self.archetypes[v]
                # This core name is also used as a client identifier, so its global translation is skipped.
                elif (k == "name" and v == "Dark World"
                        and (node.get("id") == "dark_world" or node.get("core_id") == "dark_world")):
                    out[k] = self.words.get("Dark World", v)
                elif k in _DROP:
                    out[k] = self._effect_span(v, card)
                elif k == "status" and isinstance(v, str) and {"treasure_id", "treasure_kind", "slots", "actions"} <= node.keys():
                    out[k] = self.text(v)
                elif k == up_key and isinstance(v, str) and v in self.words:
                    out[k] = self.words[v]
                elif system_prompt and isinstance(v, str) and v in self.system:
                    out[k] = self.system[v]
                else:
                    out[k] = self.walk(v, k, effect_option=k == "options" and prompt_kind == "option", card=card)
                    if k == "detail" and node.get("group") == "The chain" and isinstance(out[k], str):
                        if out[k].startswith("You:"):
                            out[k] = "你：" + out[k][4:].lstrip()
                    effect_text = (effect_option and k == "label") or (
                        prompt_kind == "effect_yes_no" and k in ("title", "text"))
                    if effect_text and isinstance(v, str) and _ENGLISH_WORD.search(out[k]):
                        _note_miss(v)
            return out
        if isinstance(node, list):
            return [self.walk(v, key, effect_option=effect_option, card=card) for v in node]
        return node

    def _skipped(self, key: str) -> bool:
        return key in self.skip_keys or key.endswith(("_id", "_ids", "Id", "Ids", "_key", "_kind"))

    def frame(self, text: str) -> str:
        if not text or text[0] not in "{[":
            return text
        data = json.loads(text)
        return json.dumps(self.walk(data), ensure_ascii=False, separators=(",", ":"))


_translator: Translator | None = None


def install(server_module: Any, *, printed_aliases: bool = False) -> None:
    global _translator
    if _translator is not None:
        return
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
        if printed_aliases:
            # The installed host has no card_names.py for patch.py to read at build time.
            # Use the running game's rewrite, keeping any explicit translation for the new spelling.
            from ygo_game.card_names import official_text

            exact = data["exact"]
            for source, translation in tuple(exact.items()):
                if '"' in source:
                    exact.setdefault(official_text(source), translation)
        _translator = Translator(data)
    except (OSError, ValueError) as e:
        logger.warning("zh-patch: no dictionary (%s)", e)
        return
    if data.get("misses"):
        MISSES.append(Path(data["misses"]))
    tr = _translator
    from ygo_host import transport

    failed = [False]

    def wrap_send(send: Any) -> Any:
        def translated_send(self: Any, text: str) -> None:
            try:
                text = tr.frame(text)
            except Exception:
                if not failed[0]:
                    failed[0] = True
                    logger.exception("zh-patch: could not translate a frame (sent as it was)")
            send(self, text)

        return translated_send

    transport.Connection.send = wrap_send(transport.Connection.send)
    try:
        # relay guests' frames go through PeerLink, which overrides Connection.send
        from ygo_host.link import PeerLink

        PeerLink.send = wrap_send(PeerLink.send)
    except Exception:
        logger.exception("zh-patch: relay guests' frames are not translated")

    host = server_module.HostServer
    from starlette.responses import JSONResponse

    def wrap(handler: Any) -> Any:
        async def translated(self: Any, request: Any) -> Any:
            response = await handler(self, request)
            try:
                if response.status_code == 200:
                    body = tr.walk(json.loads(response.body))
                    return JSONResponse(body, headers={k: v for k, v in response.headers.items()
                                                       if k.lower() not in ("content-length", "content-type")})
            except Exception:
                logger.exception("zh-patch: could not translate a card response")
            return response

        return translated

    host.cards = wrap(host.cards)
    host.card = wrap(host.card)

    if CLEAR_CACHE.exists():
        # the patch changed the page's scripts under the same names: the browser must not keep the old ones
        init = host.__init__

        def init_clearing(self: Any, *args: Any, **kwargs: Any) -> None:
            init(self, *args, **kwargs)
            self.clear_page_cache = True
            try:
                CLEAR_CACHE.unlink()
            except OSError:
                pass

        host.__init__ = init_clearing
    logger.info("zh-patch: %d texts, %d card names, %d templates", len(tr.exact), len(tr.names), len(tr.templates))


# BEGIN LOCAL CLAUDE LOADER
_zh_install_without_local_claude = install


def install(server_module: Any, **kwargs: Any) -> None:
    _zh_install_without_local_claude(server_module, **kwargs)
    bridge = _DIR / "claude_local.py"
    if not bridge.is_file():
        return
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("_lumens_claude_local", bridge)
        if spec is None or spec.loader is None:
            raise ImportError("Cannot load local Claude configuration")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.install()
    except Exception as exc:
        logger.error("Local Claude configuration could not be loaded (%s)", type(exc).__name__)
# END LOCAL CLAUDE LOADER

# LUMENS RL ADAPTER
_install_before_rl = install


def install(server_module, **kwargs):
    _install_before_rl(server_module, **kwargs)
    try:
        import importlib.util
        path = _DIR / "game_policy.py"
        if path.is_file() and (_DIR / "lumens-policy.json").is_file():
            spec = importlib.util.spec_from_file_location("lumens_game_policy", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.install(_DIR)
    except Exception:
        logger.exception("Lumens model unavailable, keeping original AI")
