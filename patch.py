"""Lumen's Call Plus 增强包.

    patch.py [menu]        the menu 增强包.bat shows
    patch.py ai on|off     change only the installed AI
    patch.py plus|reset    enable or restore both features
    patch.py apply 1|2|3   apply the patch at that level (1 cards, 2 + story/content, 3 + interface)
    patch.py restore       put the game's original files back
    patch.py extract       add new content, UI, host and card effect texts to translations/
    patch.py fetch-images  download all card art variants (cropped / small / full)
    patch.py status        what the patch sees
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lumens_zh import ai, dicts, electron_data, frozen_host, jspatch, online_ai, pyextract, tables, zhdb  # noqa: E402
from lumens_zh.collection_zh import localize_collection  # noqa: E402
from lumens_zh.jslex import Tpl  # noqa: E402
from lumens_zh.paths import DATA_DIR, GAME, ROOT, Backups, Game  # noqa: E402

HOOK_SRC = ROOT / "lumens_zh" / "zh_hook.py"
INJECT_MARK = "# zh-patch: translate what the page gets"
INJECT = f"""

{INJECT_MARK}
try:
    import sys as _zh_sys

    from . import zh_hook as _zh_hook

    _zh_hook.install(_zh_sys.modules[__name__])
except Exception:  # without the patch the game runs in English
    logging.getLogger(__name__).exception("zh-patch could not start")
"""
# JSON keys whose values the host and the page use as identifiers, never as text
SKIP_KEYS = sorted({
    "type", "kind", "action", "phase", "status", "state", "mode", "zone", "location", "position", "attribute",
    "race", "rarity", "role", "series", "op", "event", "icon", "image", "art", "url", "src", "href", "path",
    "script", "hook", "point", "seat", "code", "codes", "id", "ids", "key", "variant", "tone", "result",
    "winner", "outcome", "step", "method", "purpose", "source", "extra_type", "node_type", "encounter_type",
    "treasure_kind", "reward_kind", "info_kind", "event_kind", "objective_kind", "backend", "link", "route",
    "portrait", "avatar", "sound", "theme", "slot", "pick", "deck", "core", "character", "archetype",
    "passcode", "takes_from", "pattern", "skip", "lua", "folder", "token", "model", "provides", "any", "needs",
    "notes", "exclude_reasons", "solution", "trigger", "label_key",
})
# Chinese in places sized for one English word: a badge on a card on the board wraps a character a line.
# select_unselect's Finish/Cancel buttons lack .duel-prompt__confirm/.duel-prompt__decline, so in the dialog's
# 3-column grid (1fr auto 1fr) they land in col 1 and overlap the centered hint (col 2).
# .boss-cut__word has white-space:pre + display:inline-block for word-by-word English animation; Chinese has
# no spaces, so the whole sentence becomes one unbreakable box and overflows off screen.
# Also scale down the cut-in font sizes for Chinese (wider CJK glyphs and character-count thresholds tuned
# for English) and shrink the text block padding/gap so tall cut-ins don't clip at the bottom.
ZH_CSS = """/* zh-patch: the page's small labels, for Chinese */
.duel-card__badge { white-space: nowrap; word-break: keep-all; }
.duel-card[data-face-down]:before { content: "盖放"; }
/* Spell and Trap cards have no stats row; keep their text below the card image. */
.duel-inspect .duel-inspect__card .card__details > .card__tags { grid-row: 4; }
.duel-inspect .duel-inspect__card .card__details > .card__text { grid-row: 5; }
.corruption__mod { grid-template-columns: max-content max-content minmax(0, 1fr); column-gap: var(--sp-1); }
.corruption__mod-detail { min-width: 0; overflow-wrap: anywhere; }
.md-band__text .ui-badge { text-shadow: none; }
.duel-os-dialog .duel-prompt__foot > .duel-prompt__actions > .ui-button:not(.duel-prompt__decline):not(.duel-prompt__confirm) { grid-area: 1/3; justify-self: end; }
.duel-os-dialog .duel-prompt__foot > .duel-prompt__actions > .ui-button:first-child:not(:last-child):not(.duel-prompt__decline):not(.duel-prompt__confirm) { grid-area: 1/1; justify-self: start; }
.boss-cut .boss-cut__word { white-space: normal; display: inline; }
.boss-cut .boss-cut__text { gap: var(--sp-2); min-width: 0; }
.boss-cut .boss-cut__title { max-width: 100%; overflow-wrap: anywhere; font-size: clamp(1.5rem, 3vw, 2.2rem); }
.boss-cut .boss-cut__title[data-long] { font-size: clamp(1.3rem, 2.4vw, 1.8rem); }
.boss-cut .boss-cut__line { width: 100%; min-width: 0; max-width: min(40rem, 100%); overflow-wrap: anywhere; line-height: 1.25; }
.boss-cut .boss-cut__line p { margin: 0; overflow-wrap: anywhere; }
.boss-cut .boss-cut__line[data-size=short] { font-size: clamp(1.2rem, 2.1vw, 1.55rem); }
.boss-cut .boss-cut__line[data-size=mid] { font-size: clamp(1.05rem, 1.75vw, 1.3rem); }
.boss-cut .boss-cut__line[data-size=long] { font-size: clamp(0.95rem, 1.5vw, 1.15rem); }
.boss-cut .boss-cut__effect { max-width: 100%; overflow-wrap: anywhere; font-size: clamp(0.9rem, 1.4vw, 1.05rem); }
"""
# in the page's scripts, node-type maps are keyed by the same names ({duel: `Duel`, event: `Event`})
JS_KEYS = sorted(set(SKIP_KEYS) - {"event", "result", "source", "pick", "deck", "core", "character"})
# content fields players read (level 2); "tags" only when a tag is words ("Revives 1 monster"), not an id
PROSE_KEYS = {
    "name", "description", "description_solo", "text", "text_solo", "blurb", "explanation", "duel_start", "lines",
    "loss", "skill", "win", "low_lp", "cheat_combo", "summon", "attack", "bluff", "wrong_call", "got_away",
    "caught", "hints", "options", "player_text", "effect", "title", "goal", "story_before", "story_before_solo",
    "story_after", "story_after_solo", "paragraphs", "story", "persona", "reason", "objective", "situation", "bio",
    "solo", "lone", "reward", "plays", "claims", "look", "note", "buff", "drawback", "perk", "modifier", "setting",
    "chat_hype", "chat_panic", "tabs", "ticker", "question", "label", "unlocks_text", "condition", "epithet",
    "pilot", "mission", "requirement", "flags", "duelist", "pair_name", "prefix", "suffix", "zone_label",
    "ace_name", "location_name", "subtitle", "hint", "intro", "outro", "message", "tooltip", "summary", "tags",
    "greet", "give", "farewell", "strategy_summary", "rules",
}
_PH_WORD = re.compile(r"\{\w*\}")
_LETTERS = re.compile(r"[A-Za-z]{2,}")
_CODEY = re.compile(r"[<>{}=\\]|;(?=\S)|;$|https?://|#if|^\[\w+\]|^[\w.\-/#%:]+$|^[a-z0-9_\-]+(?: [a-z0-9_\-]+)*$|"
                    r"\[\^|\(\?|%\(|"
                    r"\b(?:px|rem|var\(|rgba?\(|translate\(|rotate\()|^M[\d .\-]|\.(?:js|png|json|css|svg)\b")


def _say(*a):
    print(*a, flush=True)


def _read(path):
    return Path(path).read_text(encoding="utf-8")


def _write(path, text):
    Path(path).write_text(text, encoding="utf-8", newline="")


def _all_bundles(game, backups):
    for root in game.roots:
        dist = root / "client" / "dist"
        for p in jspatch.bundles(dist):
            yield p, _read(backups.original(p))


def _unsafe(game, backups):
    return jspatch.unsafe_values(src for _, src in _all_bundles(game, backups))


def _official_card_names(game):
    """Read the active update's old-to-printed card-name map without importing the game package."""
    if game.update is None:
        return {}
    path = game.update / "py" / "ygo_game" / "card_names.py"
    try:
        tree = ast.parse(_read(path))
    except (OSError, SyntaxError):
        return {}
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if isinstance(node, ast.Assign) and node.targets else None
        )
        if isinstance(target, ast.Name) and target.id == "OFFICIAL_NAMES":
            try:
                value = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                return {}
            return value if isinstance(value, dict) else {}
    return {}


def build_tables(game, level, unsafe, *, skip_effects=False):
    """What each side gets: the hook's data and the bundles' lookup + templates."""
    try:
        rarities = json.loads(_read(game.tree / "content" / "game" / "card_rarities.json"))
    except (OSError, ValueError, IndexError):
        rarities = []
    display_names = {card["passcode"]: card["name"] for card in rarities}
    names, card_texts = dicts.card_dicts(game.card_db_dir, _official_card_names(game), display_names=display_names)
    sys_exact, sys_tpl = dicts.system_strings()
    exact = {**card_texts, **sys_exact}
    templates = dict(sys_tpl)
    js_templates = {}
    words = {}
    namer = dicts.CardNamer(names)
    fields = dicts.load_translations("fields")  # archetype/series names kept in 「」: "Arcana Force" → 秘仪之力

    def zh_text(zh):
        if fields:
            def field(m):
                hit = fields.get(m.group(2))
                return "「" + hit + "」" if hit else m.group(0)
            zh = re.sub(r"([「『\"“])([^」』\"”\n]+)([」』\"”])", field, zh)
        return namer(zh)  # fields first: a quoted field name is replaced whole, not cut in half

    common = {en: zh_text(zh) for en, zh in dicts.load_translations("common").items()}  # English card names too
    if level >= 2:
        content = {en: zh_text(zh) for en, zh in dicts.load_translations("content").items()}
        c_exact, c_tpl = dicts.split_templates(content)
        exact.update(c_exact)
        exact.update(c_tpl)        # the raw text too: the page fills some of them in itself
        templates.update(c_tpl)
    if level >= 3:
        # what the host program writes itself ("Pick from the staples", f"Gain {p0} LP")
        h_exact, h_tpl = dicts.split_templates(
            {en: zh_text(zh) for en, zh in dicts.load_translations("host").items()})
        exact.update(h_exact)
        templates.update(h_tpl)
        ui = {en: zh_text(zh) for en, zh in dicts.load_translations("ui").items()}
        # This game-specific card is outside the MyCard database; its UI translation must also
        # participate in matching names with upgrade prefixes.
        for en in ("Number 39: Utopia, Emissary of Light",):
            if en in ui:
                names.setdefault(en, ui[en])
        ui.update(common)  # hand fixes win over the batch translations
        for en, zh in ui.items():
            digits = jspatch._DIGIT_PH.findall(en)
            if digits:
                # "card{1}": the English plural "s"; Chinese has none, so the translation may drop it
                plural = set(re.findall(r"[A-Za-z]\{(\d+)\}(?![A-Za-z])", en)) if len(set(digits)) > 1 else set()
                zh = re.sub(r"\{(\d+)\}", lambda m: "" if m.group(1) in plural else m.group(0), zh)
                kept = jspatch._DIGIT_PH.findall(zh)
                # a translation may leave out a part Chinese does not need ("turn"/"turns"), never add one
                if set(kept) <= set(digits) and len(kept) == len(set(kept)):
                    js_templates[en] = zh
            elif dicts.PLACEHOLDER.search(en):
                if sorted(dicts.PLACEHOLDER.findall(en)) == sorted(dicts.PLACEHOLDER.findall(zh)):
                    templates[en] = zh
                    exact[en] = zh
            else:
                exact[en] = zh
    # words around a card name ("Bulwark Big Spellproof <card>"): from every table, the page's compared
    # words too (only ever part of such a name, never a text of their own)
    raw = [dicts.load_translations("enums")]
    if level >= 2:
        raw.append(content)
    if level >= 3:
        raw += [dicts.load_translations("host"), ui]
    for table in raw:
        for en, zh in table.items():
            if " " not in en and en[:1].isupper() and "{" not in en:
                words[en] = zh
    # upgrade names of more than one word, and those the page compares (so no table has them)
    words.update(dicts.load_translations("words"))
    # every upgrade's name and title: the page shows them on their own ("Upgrades: Deck Leader")
    known = {**dicts.load_translations("content"), **dicts.load_translations("ui"), **words}
    try:
        upgrades = json.loads(_read(game.tree / "content" / "game" / "upgrades.json"))
    except (OSError, ValueError):
        upgrades = []
    for u in upgrades:
        for k in ("name", "title", "prefix"):
            en = (u.get(k) or "").strip()
            if en and known.get(en):
                words[en] = known[en]

    if not skip_effects:
        exact.update({en: zh_text(zh) for en, zh in dicts.load_translations("effects").items()})
    exact.update({en: zh for en, zh in common.items() if "{" not in en})  # the hand-made table has the last word
    templates.update({en: zh for en, zh in common.items() if "{" in en})
    for table in (names, exact, templates, js_templates):
        for v in unsafe & table.keys():
            del table[v]
    hook_data = {"exact": exact, "names": names, "templates": templates, "words": words, "skip_keys": SKIP_KEYS,
                 "system": {en: common.get(en, zh) for en, zh in sys_exact.items() if en not in unsafe},
                 "archetypes": {**fields, **dicts.load_translations("archetypes")},
                 "misses": str(dicts.TRANSLATIONS / "_misses.jsonl")}
    return hook_data, js_templates


def _rotate_misses():
    """Clear the previous miss log; after its translations are added, it has no further use."""
    path = dicts.TRANSLATIONS / "_misses.jsonl"
    try:
        if path.is_file():
            path.unlink()
            _say("已清除旧缺译记录")
    except OSError:
        pass


def _game_running():
    import subprocess
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ygo-host.exe", "/NH"], capture_output=True, text=True,
                         errors="replace").stdout
    return "ygo-host.exe" in out


def apply(level):
    if _game_running():
        _say("游戏正在运行：请先关闭游戏再打补丁。")
        return
    game, backups = Game(), Backups()
    if game.update is None:
        _say("请先启动游戏，等待在线更新完成后完全退出，再应用汉化。内置资源不会被修改。")
        return False
    game.update_only = True
    _say(f"游戏版本 {game.version}；文件位置：{', '.join(str(r) for r in game.roots)}")
    if not game.roots:
        _say("找不到游戏资源目录。请先启动并关闭游戏，或检查游戏数据目录。")
        return
    if stale := backups.prune():
        _say(f"已删除 {stale} 个旧版本游戏文件的备份。")
    if restore(quiet=True) is False:
        return
    zhdb.refresh(_say)
    _say("分析界面脚本…")
    unsafe = _unsafe(game, backups)
    _say("读取卡片数据库与翻译表…")
    hook_data, js_templates = build_tables(game, level, unsafe)
    exact, names = hook_data["exact"], hook_data["names"]

    complete = game.update / ".complete"
    try:
        manifest = json.loads(complete.read_text(encoding="utf-8"))
        if not isinstance(manifest.get("sizes"), dict):
            raise ValueError("更新缓存清单格式不受支持")
    except (OSError, ValueError) as exc:
        _say("无法读取更新缓存清单：", exc)
        return False
    backups.keep(complete)
    if game.host_pkg is not None:
        server = game.host_pkg / "server.py"
        backups.keep(server)
        text = _read(backups.original(server))
        _write(server, text + INJECT)
        for name, content in (("zh_hook.py", _read(HOOK_SRC)),
                              ("zh_data.json", json.dumps(hook_data, ensure_ascii=False)),
                              ("zh_clear_cache", "1")):
            path = game.host_pkg / name
            _write(path, content)
            backups.added(path)
        _say(f"主机翻译：卡名 {len(names)}，文本 {len(exact)}，模板 {len(hook_data['templates'])}")
    else:
        try:
            frozen_host.install(HOOK_SRC, hook_data)
        except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
            _say(f"安装版主机汉化失败：{exc}")
            return
        _say(f"安装版主机翻译：卡名 {len(names)}，文本 {len(exact)}，模板 {len(hook_data['templates'])}")

    def lookup(s):
        return names.get(s) or exact.get(s)

    patcher = jspatch.Patcher(lookup, js_templates, JS_KEYS)
    files = texts = sites = 0
    for path, original in _all_bundles(game, backups):
        if level >= 2 and path.name.startswith("cards-"):
            original, core_names = re.subn(r'(id:`dark_world`,name:)`Dark World`', r'\1`暗黑界`', original)
        else:
            core_names = 0
        # These display labels also occur in comparisons and identifiers elsewhere, so translate only
        # their known presentation sites rather than adding globally unsafe dictionary entries.
        scoped = 0
        if level >= 3 and path.name.startswith("EventScreen-"):
            # The dice-net R button rotates the net; "Turn" elsewhere can mean a duel turn.
            original, count = re.subn(
                r'("aria-keyshortcuts":`R`,onClick:\(\)=>[\w$]+\([\w$]+\),children:)`Turn`',
                r'\1`旋转`', original)
            scoped += count
        if level >= 3 and path.name.startswith(("UpgradeChoice-", "BonfireScreen-")):
            # Card names and the connecting text are separate UI nodes.
            original, count = re.subn(r'(\.card\.name,)` becomes `(,\(0,\w+\.jsx\)\(`strong`)',
                                      r'\1`变为`\2', original)
            scoped += count
            if path.name.startswith("BonfireScreen-"):
                original, count = re.subn(r'(`strong`,\{children:\w+\?\.result\.name\}\),)`, a `', r'\1`，是1只`', original)
                scoped += count
        if level >= 3 and path.name.startswith("shell-"):
            # The tooltip joins the item type and owner as separate React children.
            original, count = re.subn(
                r'(className:`ui-relic__tip-kind`,children:)\[(\w+\[\w+\]),(\w+)\?` of \$\{\3\}`:``\]',
                r'\1[\3?`${\3}的`:``,\2]', original)
            scoped += count
            # Keep the client protocol version embedded in this build of the game.
            original, count = re.subn(
                r'(?P<prefix>detail:)`Host version \$\{(?P<host>\w+\.protocol_version)\} · your version (?P<version>\d+)`',
                r'\g<prefix>`房主版本 ${\g<host>} · 你的版本 \g<version>`', original)
            scoped += count
        if level >= 3 and path.name.startswith("productInfo-"):
            # A card count is assembled from the English singular/plural suffix.
            original, count = re.subn(r'(\b\w+=(\w+)=>)`\$\{\2\} cop\$\{\2===1\?`y`:`ies`\}`',
                                      r'\1`${\2}张`', original)
            scoped += count
        if level >= 3 and path.name.startswith("listFilters-"):
            # This map contains display labels; the lowercase deck identifier is used separately.
            original, count = re.subn(r'(\{deck:)`Deck`(,extra:`Extra Deck`,collection:`Collection`\})',
                                      r'\1`卡组`\2', original)
            scoped += count
        if level >= 3 and path.name.startswith("TableGame-"):
            # The group value is a logic identifier; translate only the visible chain heading.
            original, count = re.subn(r'(className:u&&!f\?`visually-hidden`:`chain__heading`,children:)`The chain`',
                                      r'\1`连锁`', original)
            scoped += count
        if level >= 3 and path.name.startswith("DuelScreen-"):
            # The possessive is display text in response-window descriptions.
            original, count = re.subn(r'(function \w+\((\w+),(\w+)\)\{return \2!==null&&\2===\3\.you\?)`your`(:`\$\{\w+\(\2,\3\)\}’s`\})',
                                      r'\1`你的`\4', original)
            scoped += count
            # Preserve data-whose for filters and colors, translating only the visible label.
            original, count = re.subn(r'("data-whose":(\w+),children:)\2',
                                      r'\1\2===`Enemy`?`对手`:\2===`Partner`?`队友`:\2', original)
            scoped += count
        if level >= 3 and path.name.startswith("BoardCard-"):
            original, count = re.subn(r'(\.face_down\?)`a face-down card`(:)`a card`',
                                      r'\1`1张里侧卡`\2`1张卡`', original)
            scoped += count
        if level >= 3 and path.name.startswith("ShopScreen-"):
            original, count = re.subn(r'(children:)`and any upgrades on them are lost`',
                                      r'\1`卡上的强化也会消失`', original)
            scoped += count
            original, count = re.subn(r'(\.length===1\?)`an upgraded card`', r'\1`1张已强化的卡`', original)
            scoped += count
            # The English article is a computed expression, not a card count.
            original, count = re.subn(r'`No path has \$\{/\^\[AEIOU\]/\.test\((\w+)\)\?`an`:`a`\} \$\{\1\} card for you`',
                                      r'`没有构筑路线能为你提供1张${\1}卡`', original)
            scoped += count
            original, count = re.subn(r'(className:`trade-in__choice-meta`,children:\w+\?\?)`\$\{(\w+\.cards\.length)\} owned`',
                                      r'\1`已拥有${\2}张`', original)
            scoped += count
        if level >= 3 and path.name.startswith("BasketHost-"):
            # Basket core names arrive from the host, independently of the local core catalog.
            original, count = re.subn(r'(id:(\w+)\.core_id,name:)\2\.name(,level:\2\.level)',
                                      r'\1\2.core_id===`dark_world`?`暗黑界`:\2.name\3', original)
            scoped += count
        if level >= 3 and path.name.startswith("CoreDetails-"):
            # Attribute tags can come from both translated data and the short enum labels.
            original, count = re.subn(r'(children:)(\w+)\.join\(`, `\)(\}\)\]\}\)\]\}\),\w+\.unlocked)',
                                      r'\1\2.map(x=>({暗:`暗属性`,光:`光属性`,地:`地属性`,水:`水属性`,炎:`炎属性`,风:`风属性`,神:`神属性`}[x]??x)).join(`, `)\3', original)
            scoped += count
        if level >= 3 and path.name.startswith("Victory-"):
            # Singular award fragments are selected separately from the translated plural forms.
            for en, zh in (("a new level", "1个新关卡"),
                           ("something new for your basket", "购物篮里多了1样新东西"),
                           ("a new deck core", "1个新卡组核心")):
                original, count = re.subn(r'(?<=\?)`' + re.escape(en) + r'`(?=:)', lambda m: f'`{zh}`', original)
                scoped += count
        if level >= 3 and path.name.startswith("MapScreen-"):
            # The elite-gauntlet description inserts this mode-dependent phrase into translated sentences.
            original, count = re.subn(r'(\w+\?)`you pick`:`each of you picks`', r'\1`你可以选择`:`你们各自选择`', original)
            scoped += count
        if level >= 3 and path.name.startswith("PileViewer-"):
            # Translate the location filter's label, keeping its deck identifier and filter values intact.
            original, count = re.subn(r'(\{id:`deck`,label:)`Deck`(,at:\[`deck`\])', r'\1`卡组`\2', original)
            scoped += count
        if level >= 3 and path.name.startswith("Closeups-"):
            # The field-spell zone label differs from "Field" meaning the whole playing field.
            original, count = re.subn(r'(monster:``,spell_trap:``,field_spell:)`Field`(,graveyard:)`GY`',
                                      r'\1`场地`\2`墓地`', original)
            scoped += count
            original, count = re.subn(r'(graveyard:`Graveyard`,banished:)`banished cards`', r'\1`除外卡`', original)
            scoped += count
        if level >= 3 and path.name.startswith("DuelScreen-"):
            # The pile title chooses its displayed name separately from its source identifier.
            original, count = re.subn(r'(===`graveyard`\?`Graveyard`:)`banished cards`', r'\1`除外卡`', original)
            scoped += count
        if level >= 3 and path.name.startswith("Legendary-"):
            # The heading inserts an English pronoun depending on the number of bosses.
            original, count = re.subn(r'(legendary-plate__title[^\n]*?children:\[`Beat `,)(\w+)\?`them`:`it`',
                                      r'\1\2?`他们`:`它`', original)
            scoped += count
        if level >= 3 and path.name.startswith("BinderBook-"):
            # The saved-card label formats the upgrade id locally, after host translation.
            # Translate only the display label; the id and card logic stay untouched.
            original, count = re.subn(
                r'(\w+)=>(\w+)\.upgrade\?`\$\{\2\.name\} \(\$\{(\w+)\(\2\.upgrade\)\}\)`:\2\.name',
                lambda m: (f'{m.group(1)}=>{m.group(2)}.upgrade?`${{{m.group(2)}.name}} '
                           f'(${{globalThis.__zhcap?globalThis.__zhcap({m.group(3)}({m.group(2)}.upgrade)):'
                           f'{m.group(3)}({m.group(2)}.upgrade)}})`:{m.group(2)}.name'), original)
            scoped += count
            original, count = re.subn(
                r'(title:`Kept upgrade: \$\{)(\w+)\((\w+)\.upgrade\)(\}`)',
                lambda m: (f'{m.group(1)}globalThis.__zhcap?globalThis.__zhcap({m.group(2)}({m.group(3)}.upgrade)):'
                           f'{m.group(2)}({m.group(3)}.upgrade){m.group(4)}'), original)
            scoped += count
        if level >= 3 and path.name.startswith("BinderSave-"):
            original, count = re.subn(
                r'(O\.upgrades\.map\((\w+)=>\(0,\w+\.jsx\)\(\w+,\{[^{}]*children:)(\2\.name)(\},\2\.upgrade_id\)\))',
                lambda m: (f'{m.group(1)}globalThis.__zhcap?globalThis.__zhcap({m.group(3)}):'
                           f'{m.group(3)}{m.group(4)}'), original)
            scoped += count
        if level >= 3 and path.name.startswith("profileModel-"):
            before = original
            original = original.replace('e.length===2?`and`:`to`', 'e.length===2?`和`:`至`')
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("GainReveal-"):
            # These are fragments of the map-clear healing note, not standalone UI strings.
            original, count = re.subn(r'(\.share===\.5\?)`half`', r'\1`一半`', original)
            scoped += count
            original, count = re.subn(r'(\.hard\?`Hard`:)`this run`', r'\1`本次冒险`', original)
            scoped += count
            before = original
            original = original.replace("i(`${G(r.delta)} gold`,", "i(`${G(r.delta)}金币`,")
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("LobbyScreen-"):
            before = original
            original = original.replace("title:d?`You`:`Party`,className:`lobby__party`",
                                        "title:d?`你`:`队伍`,className:`lobby__party`")
            scoped += int(original != before)
            before = original
            original = original.replace('`${e} ${e===1?`heart`:`hearts`}`', '`${e}颗心`')
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("BoardCard-"):
            # Counter names already include the counter type in the system dictionary.
            original, count = re.subn(
                r'`\$\{(\w+)\.count\} \$\{\1\.name\} counter\$\{\1\.count===1\?``:`s`\}`',
                r'`${\1.count}个${\1.name}`', original)
            scoped += count
            # The duel log formats counters separately from the card's counter badge.
            original, count = re.subn(
                r'`\$\{(\w+)\.name\} counters: \$\{\1\.count\}`',
                r'`${\1.count}个${\1.name}`', original)
            scoped += count
            before = original
            original = original.replace("u=a.target_uid===null?`directly`:", "u=a.target_uid===null?`对手`:")
            scoped += int(original != before)
            before = original
            original = original.replace("e.location===`extra`?`Extra Deck`:e.location}`;case`reveal`",
                                        "e.location===`extra`?`额外卡组`:e.location===`hand`?`手卡`:e.location===`deck`?`卡组`:e.location}`;case`reveal`")
            scoped += int(original != before)
            before = original
            original = original.replace("e.cards.map(e=>B(e,`a card`)).join(`, `)",
                                        "e.cards.map(e=>B(e,`一张卡`)).join(`、`)")
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("Closeups-"):
            before = original
            original = original.replace("name:r===`deck`?`Deck`:`Extra`,count:i,className:`duel-stack__label`",
                                        "name:r===`deck`?`卡组`:`额外`,count:i,className:`duel-stack__label`")
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("DuelScreen-"):
            before = original
            original = original.replace(
                "`${n}${n===`You`?`attack`:`attacks`}：${r}直接攻击。`",
                "`${n===`You`?`你`:`${n}攻击`}：${r}直接攻击。`",
            )
            scoped += int(original != before)
        if level >= 3 and path.name.startswith("RunSummary-"):
            before = original
            original = original.replace("children:`Deck`}),R&&", "children:`卡组`}),R&&")
            scoped += int(original != before)
            before = original
            original = original.replace("k===1?`item`:`items`", "k===1?`件`:`件`")
            scoped += int(original != before)
        new, n = patcher.patch(original)
        new, collection_edits = localize_collection(path.name, new)
        n += collection_edits
        n += core_names + scoped
        # "you" is also used as an internal value, so translate only the visible player badge.
        new, badge_you = re.subn(r'(className:`ui-badge__you`,children:)`you`', r'\1`你`', new)
        n += badge_you
        if path.name.startswith("BoardCard-"):
            new, relic_verb = re.subn(r'(\.owner_name===`You`\?)`use`:`uses`', r'\1`发动了`:`发动了`', new)
            n += relic_verb
        if path.name.startswith("RunHud-"):
            # Deck is also used in comparisons elsewhere; only change this button's displayed child.
            new, deck_button = re.subn(r'("data-fx-anchor":`deck`,onClick:\(\)=>[^,{}]+,children:)`Deck`', r'\1`卡组`', new)
            n += deck_button
        if path.name.startswith("LobbyScreen-"):
            new, deck_tab = re.subn(r'(\{id:`deck`,label:)`Deck`(,content:)', r'\1`卡组`\2', new)
            n += deck_tab
        if path.name.startswith("HowToPlay-"):
            new, deck_lead = re.subn(r'(className:`how-to-play__lead`,children:\[`[^`]*`,)\w+\?`deck`:`decks`,`在途中。`', r'\1`卡组`,`。`', new)
            n += deck_lead
        if path.name.startswith("CustomSettingsEditor-"):
            new, enemy_heading = re.subn(r'(scope:`col`,children:)`Enemy`', r'\1`敌人`', new)
            n += enemy_heading
        if path.name.startswith("BonfireScreen-"):
            new, bond_label = re.subn(r'(className:`bond-offer__text`,children:\[.{0,100}?children:)`bond`', r'\1`结缘`', new)
            n += bond_label
        if path.name.startswith("Intro-"):
            new, lumen_label = re.subn(
                r'(className:`intro__speaker-name`,"data-text":)(\w+)===`dark`\?(\w+):void 0,children:(\w+)!==null&&\3\?(\w+)\(\3,0,(\w+)\):\3',
                r'\1\2===`dark`?(\3===`Lumen`?`卢门`:\3):void 0,children:\4!==null&&\3?\5(\3===`Lumen`?`卢门`:\3,0,\6):(\3===`Lumen`?`卢门`:\3)', new)
            n += lumen_label
        new, k = jspatch.wrap_enums(new)
        if n or k:
            backups.keep(path)
            _write(path, new)
            files += 1
            texts += n
            sites += k
    # globalThis.__zhcap for those places, loaded by index.html ahead of the game's scripts
    caps = {**hook_data["words"], **dicts.load_translations("enums")}
    # The binder derives its label from the upgrade id, which can differ from its prefix
    # (first_edition -> First Edition, bond_dharc -> Bond Dharc).
    try:
        upgrades = json.loads(_read(game.tree / "content" / "game" / "upgrades.json"))
        for upgrade in upgrades:
            label = upgrade.get("prefix") or upgrade.get("title")
            upgrade_id = upgrade.get("id")
            if upgrade_id and (label in caps or label == "ZW"):
                display_id = re.sub(r"\b\w", lambda m: m.group().upper(), upgrade_id.replace("_", " "), flags=re.ASCII)
                caps[display_id] = caps.get(label, label)
    except (OSError, ValueError):
        pass
    for root in game.roots:
        dist = root / "client" / "dist"
        index = dist / "index.html"
        if not index.is_file():
            continue
        script = dist / "zh-caps.js"
        _write(script, jspatch.caps_script(caps))
        backups.added(script)
        style = dist / "zh-fix.css"
        _write(style, ZH_CSS)
        backups.added(style)
        backups.keep(index)
        html = _read(backups.original(index))
        html = html.replace("</head>", '  <link rel="stylesheet" href="/zh-fix.css">\n  </head>', 1)
        _write(index, html.replace("<script", '<script src="/zh-caps.js"></script>\n    <script', 1))
    _say(f"界面脚本：{files} 个文件，{texts} 处文字，{sites} 处类型/属性名")
    # The sidecar uses the local update's size inventory when checking its cache.
    # Keep its original in Backups so restore also restores the inventory.
    prefix = game.update.relative_to(DATA_DIR).as_posix() + "/"
    for key in backups.index["changed"]:
        if key.startswith(prefix):
            relative = key[len(prefix):]
            if relative in manifest["sizes"] and (DATA_DIR / key).is_file():
                manifest["sizes"][relative] = (DATA_DIR / key).stat().st_size
    _write(complete, json.dumps(manifest, ensure_ascii=False, separators=(",", ":")))
    _rotate_misses()
    _say(f"完成：{level} 级汉化。重新启动游戏后生效。")
    return True


def restore(quiet=False):
    if not quiet and _game_running():
        _say("游戏正在运行：请先关闭游戏再还原。")
        return
    try:
        restored_host = frozen_host.restore()
    except PermissionError:
        _say("安装版主机文件无法替换。请完全退出游戏后再试。")
        return False
    restored, removed = Backups().restore()
    restored += int(restored_host)
    if not quiet:
        _say(f"已还原 {restored} 个文件，删除 {removed} 个补丁文件。重新启动游戏后生效。")


_LABEL = re.compile(r"[A-Z][a-z]{1,}(?:-[A-Za-z][a-z]+)*[!?.…]?")  # one word: "Duel", "Mini-boss", "Shop"


def _prose(s):
    s = _PH_WORD.sub("", s)  # "{world}", "{0}": the game fills these in
    if _LABEL.fullmatch(s.strip()):
        return True
    return bool(_LETTERS.search(s)) and not _CODEY.search(s) and " " in s.strip()


def _merge(name, found):
    path = dicts.TRANSLATIONS / f"{name}.json"
    old = tables.load(name)
    merged = {en: old.get(en, "") for en in found}
    new = sum(1 for en in found if en not in old)
    merged.update({en: zh for en, zh in old.items() if en not in merged and zh})  # keep finished work
    dicts.TRANSLATIONS.mkdir(exist_ok=True)
    _write(path, json.dumps(merged, ensure_ascii=False, indent=1) + "\n")
    done = sum(1 for v in merged.values() if v)
    _say(f"{path.name}: {len(merged)} 条，已翻译 {done}，新增 {new}")


def extract():
    """Collect the game's current texts into the tables: new texts are added untranslated, finished
    translations are kept (also those of texts the game dropped: content/_unused.json)."""
    game, backups = Game(), Backups()
    names, _ = dicts.card_dicts(game.card_db_dir, _official_card_names(game))
    unsafe = _unsafe(game, backups)
    by_cat = {}
    content = set()

    def walk(node, key, cat):
        if isinstance(node, str):
            # Legendary puzzle summon values are rule identifiers, not dialogue.
            if cat == "legendary_puzzles" and key == "summon":
                return
            if key in PROSE_KEYS and node not in names and node not in unsafe and _LETTERS.search(node) \
                    and (key != "tags" or " " in node):
                if node not in content:
                    content.add(node)
                    by_cat.setdefault(cat, []).append(node)
        elif isinstance(node, dict):
            if "passcode" in node:   # a card: its name is the card database's
                node = {k: v for k, v in node.items() if k != "name"}
            for k, v in node.items():
                if k not in SKIP_KEYS:
                    walk(v, k, cat)
        elif isinstance(node, list):
            for v in node:
                walk(v, key, cat)

    root = game.tree / "content"
    for p in sorted(root.rglob("*.json")):
        walk(json.loads(_read(backups.original(p))), None, tables.category(str(p.relative_to(root))))
    for cat, (n, new) in tables.save_content(by_cat).items():
        if new:
            _say(f"content/{cat}.json: {n} 条，新增 {new}")
    data = tables.load("content")
    _say(f"content/: {len(by_cat)} 类，{len(content)} 条，已翻译 {sum(1 for en in content if data.get(en))}")

    ui = {}
    for path, src in _all_bundles(game, backups):
        if game.tree not in path.parents:
            continue
        for lit in jspatch.lex(src).strings:
            if lit.prev == "(" and lit.prev2 in jspatch.MATCH_CALLS:
                continue
            if lit.key is not None and (lit.key in JS_KEYS or lit.key in jspatch.JS_SKIP_KEYS):
                continue
            if isinstance(lit, Tpl) and (lit.tagged or src.endswith("JSON.parse(", 0, lit.start)):
                continue
            v = jspatch.literal_value(lit)
            if v is None:
                v = jspatch.template_key(lit)
                probe = jspatch._DIGIT_PH.sub("", v)
            else:
                probe = v
            if v in unsafe or v in names or v in content or not _prose(probe):
                continue
            ui.setdefault(v, None)
    _merge("ui", list(ui))

    if game.update is not None:
        files = sorted(p for p in (game.update / "py").rglob("*.py") if p != game.host_pkg / "zh_hook.py")
        common = dicts.load_translations("common")
        host = [t for t in pyextract.host_texts(files)
                if t not in unsafe and t not in names and t not in content and t not in ui
                and t not in common and _prose(t)]
        _merge("host", host)

    if system := dicts.system_sources(game.strings_conf()):
        _merge("system", list(dict.fromkeys([*tables.load("system"), *system])))
    extract_card_effects(game, unsafe)


def extract_card_effects(game, unsafe):
    sources = dicts.card_effect_sources(game.card_db_dir)
    if not sources:
        _say("effects.json: 未找到本地卡库的效果选项。")
        return
    data, _ = build_tables(game, 3, unsafe, skip_effects=True)
    old = tables.load("effects")
    finished = {en for en, zh in old.items() if zh}
    covered = data["exact"].keys() | data["names"].keys() | (finished - unsafe)
    pending = {}
    for label in sorted(sources, key=lambda text: (text.casefold(), text)):
        if label in unsafe or not _LETTERS.search(label):
            continue
        core = label.strip()
        base = core[:-1].rstrip() if core.endswith((".", "?", "!")) else core
        if len(base) < 3:
            base = core
        if label in covered or core in covered or base in covered:
            continue
        if base in pending:
            pending[base].extend({**source, "variant": label} for source in sources[label])
        else:
            pending[label] = sources[label].copy()
    _merge("effects", sorted(finished | pending.keys(), key=lambda text: (text.casefold(), text)))
    report = ROOT / "_work" / "effect_sources.jsonl"
    report.parent.mkdir(exist_ok=True)
    _write(report, "".join(json.dumps({"english": label, "sources": origins}, ensure_ascii=False) + "\n"
                           for label, origins in pending.items()))
    _say(f"效果选项出处：{report}")


def fetch_images():
    """Download all three card art variants for active and planned content via ygo-host.exe."""
    host = GAME / "resources" / "sidecar" / "ygo-host.exe"
    if not host.is_file():
        _say("找不到游戏主机:", host)
        return
    for variant in ("cropped", "small", "full"):
        _say(f"\n正在下载卡图 ({variant})…")
        # Include inactive expansions too: the UI can preview planned expansion cards (e.g. The Crown)
        # before they enter the playable pools, and users still expect their art in those previews.
        # ygo-host reads passcodes from the current content files, so this stays current after updates.
        cmd = [str(host), "--all-content", "--inactive-content", "--image-variant", variant, "fetch-images"]
        res = subprocess.run(cmd)
        if res.returncode != 0:
            _say(f"卡图 ({variant}) 下载返回码 {res.returncode}（部分异画/衍生物可能无图，可忽略或重试）。")
    _say("\n全部卡图下载完成。")


def status():
    game = Game()
    _say("游戏版本:", game.version)
    _say("在线更新目录:", game.update or "无")
    _say("解包目录:", game.runtime if game.runtime.is_dir() else "无")
    applied = ((game.host_pkg / "zh_hook.py").is_file() if game.host_pkg is not None else frozen_host.installed())
    ui_applied = any((root / "client" / "dist" / "zh-caps.js").is_file() for root in game.roots)
    _say("汉化状态:", "已安装" if applied else "仅界面" if ui_applied else "未安装")
    _say("安装版 AI:", ai.status())
    if game.update is not None:
        _say("在线更新 AI:", online_ai.status(game))
    for name in ("content", "ui", "host", "effects", "system"):
        data = tables.load(name)
        if data:
            _say(f"{name}: {sum(1 for v in data.values() if v)}/{len(data)} 已翻译")


MENU = f"""
  Lumen's Call Plus 增强包
  ---------------------
  F  安装三级汉化和 {ai.LABEL}
  A  单独启用 {ai.LABEL}
  D  仅还原 AI
  1  一级：卡名、卡片效果、系统提示
  2  二级：一级 + 剧情、对话、遗物/诅咒/角色等游戏内容
  3  三级：二级 + 界面文字、主机提示（推荐）
  I  下载全部卡图（cropped / small / full，自动跳过已缓存）
  R  仅还原汉化
  X  全部还原
  S  查看状态
  E  提取游戏更新后新增的英文文本到 translations\\

  请先关闭游戏。游戏每次自动更新后需要重新运行本补丁。
"""


def change_ai(enable, both=False):
    if _game_running():
        _say("请完全关闭游戏后再操作。")
        return False
    game = Game()
    if enable and game.version not in ai.GAME_VERSIONS:
        _say(f"扩展搜索仅适配 {' / '.join(ai.GAME_VERSIONS)} 安装版主机。可单独选择汉化。")
        return False
    if both and enable and not game.roots:
        _say("请先启动游戏一次并关闭，以生成汉化资源。")
        return False
    try:
        changes = online_ai.plan(game, enable)
        online_ai.apply(changes)
        try:
            ai.change(enable)
        except (OSError, ValueError, KeyError, EOFError, subprocess.CalledProcessError):
            online_ai.apply([(p, after, before) for p, before, after in changes])
            raise
        _say("安装版 AI:", ai.status())
        if game.update is not None:
            _say("在线更新 AI:", online_ai.status(game))
        if both:
            if enable:
                return bool(apply(3))
            return restore() is not False
        return True
    except (OSError, ValueError, KeyError, EOFError, subprocess.CalledProcessError) as exc:
        _say("操作失败，请检查状态后重试：", exc)
        return False


def menu():
    _say(MENU)
    try:
        choice = input("  请选择 (F/A/D/1/2/3/I/R/X/S/E): ").strip().upper()
    except EOFError:
        choice = ""
    actions = {"1": lambda: apply(1), "2": lambda: apply(2), "3": lambda: apply(3), "I": fetch_images,
               "F": lambda: change_ai(True, True), "X": lambda: change_ai(False, True),
               "A": lambda: change_ai(True), "D": lambda: change_ai(False),
               "R": restore, "S": status, "E": extract}
    if choice in actions:
        actions[choice]()
    else:
        _say("  没有这个选项。")
    try:
        input("\n按回车键退出…")
    except EOFError:
        pass


def main(argv):
    try:
        electron_data.ensure(GAME)
    except OSError as exc:
        _say("Electron 数据目录迁移失败：", exc)
        return 1
    if not argv or argv[:1] == ["menu"]:
        menu()
    elif argv in (["ai", "on"], ["ai", "off"], ["plus"], ["reset"]):
        return 0 if change_ai(argv[-1] in ("on", "plus"), len(argv) == 1) else 1
    elif len(argv) == 2 and argv[0] == "apply" and argv[1] in ("1", "2", "3"):
        apply(int(argv[1]))
    elif argv[:1] == ["fetch-images"]:
        fetch_images()
    elif argv[:1] == ["restore"]:
        restore()
    elif argv[:1] == ["extract"]:
        extract()
    elif argv[:1] == ["status"]:
        status()
    else:
        _say(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
