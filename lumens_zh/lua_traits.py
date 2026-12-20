"""Read Lua declarations as data. Do not execute scripts or callbacks."""
import json
import re
import sqlite3
import zipfile
import zlib
from contextlib import closing
from .paths import Game, GAME

NAME = 'lumens-plus-effects-v6.json.z'
FUNCTION = re.compile(r'(?m)^[ \t]*(?:local\s+)?function\s+([\w.:]+)\s*\([^\n]*?\)')
NEW = re.compile(r'(?:local\s+)?(\w+)\s*=\s*(?:Effect\.CreateEffect\(|(\w+):Clone\()')
SET = re.compile(r'(\w+):Set(\w+)\((.*)\)\s*;?$')
REGISTER = re.compile(r'\w+:RegisterEffect\((\w+)\s*[,)]')
ZONES = dict(HAND=2, MZONE=4, SZONE=8, GRAVE=16, REMOVED=32, FZONE=8)
PROTECT = dict(EFFECT_IMMUNE_EFFECT=730, EFFECT_INDESTRUCTABLE_EFFECT=450,
               EFFECT_INDESTRUCTABLE_BATTLE=340, EFFECT_INDESTRUCTABLE=540,
               EFFECT_CANNOT_BE_EFFECT_TARGET=450, EFFECT_DESTROY_REPLACE=320,
               EFFECT_DESTROY_SUBSTITUTE=320)
LOCK = {'EFFECT_CANNOT_SPECIAL_SUMMON', 'EFFECT_CANNOT_SUMMON', 'EFFECT_CANNOT_ACTIVATE',
        'EFFECT_CANNOT_TO_HAND', 'EFFECT_CANNOT_DRAW', 'EFFECT_DISABLE_FIELD',
        'EFFECT_CANNOT_ATTACK', 'EFFECT_CANNOT_RELEASE', 'EFFECT_SPSUMMON_COUNT_LIMIT'}


def declarations(src):
    src = re.sub(r'--\[\[.*?\]\]', '', src, flags=re.S)
    src = re.sub(r'--[^\n]*', '', src)
    heads = list(FUNCTION.finditer(src))
    funcs = {h[1]: src[h.end():heads[i+1].start() if i+1 < len(heads) else len(src)]
             for i, h in enumerate(heads)}
    initial = next((v for k, v in funcs.items() if k.endswith('.initial_effect')), '')
    effects, registered = {}, []
    for line in initial.splitlines():
        line = line.strip()
        if match := NEW.match(line):
            effects[match[1]] = effects.get(match[2], {}).copy()
        elif (match := SET.fullmatch(line)) and match[1] in effects:
            effects[match[1]][match[2]] = match[3].strip()
        elif (match := REGISTER.match(line)) and match[1] in effects:
            registered.append(effects[match[1]].copy())
    return initial, registered, funcs


def referenced(expr, funcs):
    body = funcs.get(expr, expr)
    return body + ' ' + ' '.join(funcs.get(k, '') for k in re.findall(r'\bs\.\w+', body))


def response_percent(event, condition):
    """Estimate coverage on the other player's turn, not activation legality."""
    # Only inspect mandatory predicates in the condition's own return.
    # Helper functions and alternative branches may describe different turns.
    # Common paired windows: (my Battle Phase) or (their Main Phase).
    paired = re.search(r'Duel\.IsTurnPlayer\(tp\)\s+and\s+Duel\.Is\w+Phase\(\)\)\s+or\s+'
                       r'\(Duel\.IsTurnPlayer\(1-tp\)\s+and\s+(Duel\.Is\w+Phase\(\))', condition)
    if paired:
        condition = 'return ' + paired[1]
    parts = re.split(r'\breturn\b', condition)
    expr = parts[1] if len(parts) == 2 else ''
    if re.search(r'\bor\b|\bnot\s*\(', expr):
        expr = ''
    terms = [re.sub(r'\s+', '', t).lstrip('(') for t in re.split(r'\band\b', expr)]
    own = ('Duel.IsTurnPlayer(tp)', 'Duel.GetTurnPlayer()==tp', 'tp==Duel.GetTurnPlayer()',
           'Duel.GetTurnPlayer()~=1-tp', 'notDuel.IsTurnPlayer(1-tp)')
    if any(t.startswith(own) or re.match(r'Duel\.Is(?:Main|Battle|Standby|End|Draw)Phase\(tp\)', t)
           for t in terms):
        return 0
    if 'ATTACK_ANNOUNCE' in event:
        return 80
    phases = [event]
    for t in terms:
        if t.startswith(('Duel.IsPhase(', 'Duel.GetCurrentPhase()==', 'ph==')):
            phases.append(t)
        match = re.match(r'Duel\.Is(\w+)Phase\(', t)
        if match:
            phases.append('PHASE_' + match[1].upper())
    if 'ph>PHASE_MAIN1' in terms and any(t.startswith('ph<PHASE_MAIN2') for t in terms):
        phases.append('PHASE_BATTLE')
    window = ' '.join(phases)
    if re.search(r'PHASE_(?:DRAW|STANDBY|END)', window):
        return 35
    if re.search(r'PHASE_(?:BATTLE|DAMAGE)|EVENT_(?:BATTLE|PRE_DAMAGE|DAMAGE_STEP)', window):
        return 55
    return 85 if 'PHASE_MAIN' in window else 100


def row(e, funcs, kind):
    typ, event, cat = (e.get(k, '') for k in ('Type', 'Code', 'Category'))
    cond, target, cost, op = (referenced(e.get(k, ''), funcs)
                              for k in ('Condition', 'Target', 'Cost', 'Operation'))
    equip = 'TYPE_EQUIP' in typ
    zone = 0
    for key in re.findall(r'LOCATION_(\w+)', e.get('Range', '')):
        zone |= ZONES.get(key, 0)
    if not zone:
        if 'Range' in e:
            return
        zone = 8 if equip or 'TYPE_ACTIVATE' in typ or kind & 6 else 4
    fast = 'TYPE_QUICK_' in typ or ('TYPE_ACTIVATE' in typ and kind & (4 | 65536))
    stop = 0
    if fast:
        if 'CATEGORY_NEGATE' in cat:
            narrow = any(k in cond for k in ('IsActiveType', 'IsHasCategory', 'IsHasType',
                                              'GetOperationInfo', 'IsRace', 'IsSetCard',
                                              'IsMonsterEffect', 'IsSpellTrapEffect'))
            stop = 1200 if event == 'EVENT_CHAINING' and 'IsChainNegatable' in cond and not narrow else 720
        elif 'CATEGORY_DISABLE' in cat:
            stop = 720
        elif 'CATEGORY_REMOVE' in cat or 'CATEGORY_TODECK' in cat or (
                'CATEGORY_TOHAND' in cat and 'CATEGORY_SEARCH' not in cat and 'LOCATION_ONFIELD' in target):
            stop = 825
        elif 'CATEGORY_DESTROY' in cat:
            if 'IsSpellTrap' in target or ('LOCATION_SZONE' in target and 'LOCATION_MZONE' not in target):
                stop = 310
            elif 'SUMMON_SUCCESS' in event:
                stop = 470
            elif 'LOCATION_MZONE' in target or 'ATTACK_ANNOUNCE' in event:
                stop = 630
            else:
                stop = 750
    armor = PROTECT.get(event, 0)
    lock = (event in LOCK and not (event == 'EFFECT_CANNOT_ATTACK' and 'TYPE_SINGLE' in typ)
            or event == 'EFFECT_TO_GRAVE_REDIRECT' and 'LOCATION_REMOVED' in e.get('Value',''))
    revive = 'CATEGORY_SPECIAL_SUMMON' in cat and bool(zone & 16) and 'GetHandler()' in op
    recycle = 360 if revive or event == 'EVENT_TO_GRAVE' else 0
    starter = 'CATEGORY_SEARCH' in cat or ('CATEGORY_SPECIAL_SUMMON' in cat and 'LOCATION_DECK' in target)
    if not (stop or armor or lock or recycle or starter or 'TYPE_IGNITION' in typ):
        return
    # Keep a zero-score record so text fallback cannot restore an own-turn negate.
    if stop:
        check = e.get('Condition', '')
        stop = round(stop * response_percent(event, funcs.get(check, check)) / 100)
    detach = re.search(r'DetachFromSelf\(\s*(\d+)|CheckRemoveOverlayCard\(\s*\w+,\s*(\d+)', cost)
    materials = int(detach[1] or detach[2]) if detach else 0
    discard = 'DiscardHand' in cost or 'DiscardFromHand' in cost
    lp = re.search(r'(?:PayLPCost\(\s*tp,\s*|Cost\.PayLP\(\s*)(\d+)', cost)
    shared = bool(re.search(r',\s*(?:\{?\s*id\b|\d{5,})', e.get('CountLimit','')))
    # Fields 1..10 match strategy.classify. Keep timing and limits for inspection.
    return [zone, stop, armor, recycle, materials, int(discard), int(shared), int(starter),
            int(revive), int(lock), int(equip), int(lp[1]) if lp else 0, event, typ,
            e.get('CountLimit',''), e.get('Condition','')[:60], cat]


def chain_value(effect, funcs):
    """Small tie-breaker for negating the current link versus passing."""
    cat = effect.get('Category', '')
    target = referenced(effect.get('Target', ''), funcs)
    if 'CATEGORY_SPECIAL_SUMMON' in cat:
        return 180 if 'LOCATION_DECK' in target else 90
    if 'CATEGORY_SEARCH' in cat:
        return 120
    if 'CATEGORY_DESTROY' in cat and 'GetMatchingGroup(' in target and '#' in target:
        return 160
    if 'CATEGORY_NEGATE' in cat:
        return 140
    if 'CATEGORY_DRAW' in cat:
        count = re.search(r'CATEGORY_DRAW,\s*nil,\s*0,\s*tp,\s*(\d+)\s*\)', target)
        if count and int(count[1]) >= 2:
            return 160
        if count and count[1] == '1' and cat in ('CATEGORY_DRAW', 'CATEGORY_DRAW+CATEGORY_RECOVER'):
            return -240
    return 0


def parse(src, kind, union=True, threats=None, code=None):
    initial, effects, funcs = declarations(src)
    if threats is not None:
        # If multiple actions differ, don't guess which effect the link used.
        values = {chain_value(e, funcs) for e in effects
                  if re.search(r'TYPE_(?:ACTIVATE|QUICK_|IGNITION|TRIGGER_|FLIP)', e.get('Type',''))}
        if len(values) == 1 and (value := values.pop()):
            threats[code] = value
    rows = [r for effect in effects if (r := row(effect, funcs, kind))]
    if union and '.AddUnionProcedure(' in initial:
        rows.append(row(dict(Type='EFFECT_TYPE_EQUIP', Code='EFFECT_DESTROY_SUBSTITUTE'), {}, kind))
    return rows


def scripts(root):
    package = GAME / 'resources/sidecar/_internal/ygo_res/resources.zip'
    folders = ('', 'official', 'goat', 'pre-errata', 'pre-release', 'unofficial', 'skill')
    if package.is_file():
        with zipfile.ZipFile(package) as archive:
            files = {}
            for name in archive.namelist():
                match = re.fullmatch(r'vendor/CardScripts/(?:(.*)/)?c(\d+)\.lua', name)
                if match:
                    files.setdefault(match[1] or '', {})[int(match[2])] = name
            if files.get('official'):
                for folder in folders:
                    for code, name in sorted(files.get(folder, {}).items()):
                        yield code, archive.read(name)
                return
    for folder in folders:
        for path in sorted((root / folder).glob('c*.lua')):
            if path.stem[1:].isdigit():
                yield int(path.stem[1:]), path.read_bytes()


def compile_index(game=None):
    game = game or Game()
    root = game.runtime / 'vendor' / 'CardScripts'
    proc = (root / 'proc_union.lua').read_text(encoding='utf-8-sig')
    union = 'EFFECT_TYPE_EQUIP' in proc and 'EFFECT_DESTROY_SUBSTITUTE' in proc
    kinds = {}
    for path in sorted(game.card_db_dir.glob('*.cdb')):
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            for code, kind in db.execute('SELECT id,type FROM datas'):
                kinds.setdefault(code, kind)
    if not kinds:
        raise ValueError('没有找到可用的卡片数据库')
    index, seen, threats = {}, set(), {}
    for code, raw in scripts(root):
        if code in seen:
            continue
        seen.add(code)
        rows = parse(raw.decode('utf-8-sig', errors='replace'), kinds.get(code, 0), union, threats, code)
        if rows:
            index[code] = rows
    if not index:
        raise ValueError('未解析出有效卡片效果')
    print(f'Lua 效果索引：{len(index)} / {len(seen)} 张卡，{sum(map(len,index.values()))} 条评分记录')
    print(f'连锁威胁：{len(threats)} 张卡')
    index['_threats'] = threats
    return zlib.compress(json.dumps(index, separators=(',', ':')).encode(), 6)
