"""Build AI modules from the supported original host using its Python 3.14 runtime."""
import marshal
import zlib

with open("original.tmp", "rb") as stream:
    image = bytearray(stream.read())
start = image.rindex(b"PYZ\0")
toc = start + int.from_bytes(image[start+8:start+12], "big")
entries = dict(marshal.loads(image[toc:]))


def compact(code, locations=True):
    # Python 3.14 CO_HAS_DOCSTRING. Keep all constant indices.
    values = [compact(c, locations) if isinstance(c, type(code)) else c for c in code.co_consts]
    if code.co_flags & 0x4000000 and values and isinstance(values[0], str):
        values[0] = ""
    return code.replace(co_consts=tuple(values), co_linetable=code.co_linetable if locations else b"")


def patch(key, source):
    _, offset, size = entries[key]
    pos = start + offset
    original = marshal.loads(zlib.decompress(image[pos:pos+size]))
    # Reclaim the module docstring so the archive offsets stay valid.
    original = original.replace(co_consts=("",) + original.co_consts[1:])
    if key != "ygo_engine.hidden":
        original = compact(original)
    wrapper = compile('exec("ORIGINAL")\n' + source, original.co_filename, "exec")
    wrapper = wrapper.replace(co_consts=tuple(
        original if item == "ORIGINAL" else item for item in wrapper.co_consts
    ))
    payload = zlib.compress(marshal.dumps(wrapper), 9)
    if len(payload) > size and key != "ygo_engine.hidden":
        # Original bytecode, exception tables and the Mod's diagnostics stay
        # intact. Reclaim original debug locations only when the slot needs it.
        wrapper = wrapper.replace(co_consts=tuple(
            compact(item, False) if item is original else item for item in wrapper.co_consts))
        payload = zlib.compress(marshal.dumps(wrapper), 9)
    if len(payload) > size:
        raise ValueError(f"{key} exceeds its archive slot by {len(payload)-size}")
    image[pos:pos+size] = payload.ljust(size, b"\0")


budget_source = '''DECISION_TIME_CAP_S = 30.0
for preset in TIER_BUDGETS.values():
    preset.update(max_candidates=36, rollouts_per_candidate=2, playouts=192,
                  time_cap_s=DECISION_TIME_CAP_S-.85, line_cap_s=DECISION_TIME_CAP_S-.05)
del preset
exec("""from functools import lru_cache
import os,sys,json,zlib,logging

@lru_cache(maxsize=1)
def lua_index():
    log = logging.getLogger(__name__)
    try:
        with open(os.path.join(sys._MEIPASS, 'lumens-plus-effects-v6.json.z'), 'rb') as f:
            db = json.loads(zlib.decompress(f.read()))
        threats = db.pop('_threats', {})
        wipes = db.pop('_wipes', [])
        if not isinstance(threats,dict) or not db or any(len(r) not in (17,18,19,20) for rows in db.values() for r in rows):
            raise ValueError
        lua_index.threats = threats
        lua_index.wipes = frozenset(wipes)
        log.info('AI V6.4: Lua index %d cards',len(db))
        return db
    except (OSError, ValueError, TypeError, zlib.error, AttributeError, IndexError):
        log.warning('AI: no Lua index; effect priors disabled')
        lua_index.threats = {}
        lua_index.wipes = frozenset()
        return {}

def response_value(request,o,team):
    v=request.view or {}
    link=(v.get('chain') or [{}])[-1]
    card=link.get('card') or {}
    if not link.get('controller') or not v.get('viewer') or team(link['controller'])==team(v['viewer']) or card.get('upgrades'):
        return 0
    if o.kind!='activate':
        return 0
    rows=lua_index().get(str(o.details.get('code')),())
    if not any(r[12]=='EVENT_CHAINING' and ('CATEGORY_NEGATE' in r[16] or 'CATEGORY_DISABLE' in r[16]) for r in rows):
        return 0
    value=lua_index.threats.get(str(card.get('base_code') or card.get('code')),0)
    return value if type(value)==int and -240<=value<=180 else 0

def lua_traits(code, zone, materials, hand, lp):
    rows = lua_index().get(str(code))
    if not rows:
        return
    active = [r for r in rows if (not zone or r[0]&zone) and r[4]<=materials
              and r[5]<=hand and (not r[11] or r[11]<lp)]
    top = max(active,key=lambda r:r[1],default=[0]*12)
    armor = max(active,key=lambda r:r[2],default=top)
    return (top[1],armor[2],max((r[3] for r in active),default=0),top[4],top[5],top[6],
            any(r[7] for r in rows),any(r[8] for r in rows),any(r[9] for r in active),armor[10])
""")
'''

with open("strategy.py", encoding="utf8") as stream:
    strategy = "".join(line for line in stream if line.strip() and not line.lstrip().startswith("#"))
compile(strategy, "strategy.py", "exec")


patch('ygo_engine.hidden','''
hide_lua.__code__ = hide_lua.__code__.replace(co_consts=tuple(
    item.replace("LOCATION_HAND+LOCATION_DECK","LOCATION_DECK") if isinstance(item,str) else item
    for item in hide_lua.__code__.co_consts))
''')

patch('ygo_host.duel.sim_opponent','''
_PUBLIC |= Location.HAND
_idle_base = PublicOpponent._idle
def _empty_field(self,player):
    for zone,count in ((Location.MZONE,7),(Location.SZONE,6)):
        for seq in range(count):
            try:
                if self._card(player,zone,seq):
                    return False
            except (IndexError,KeyError,AttributeError):
                break
    return True
def _wasted_wipe(self,o):
    # Dark Hole on an empty enemy field only clears the caster's own cards.
    if o.kind != "activate" or not o.card or o.card.location not in (Location.HAND,Location.SZONE):
        return False
    from ygo_ai.search.simulator import lua_index
    lua_index()
    return o.card.code in lua_index.wipes and _empty_field(self,1-o.card.controller)
def _idle_hand(self,p,default):
    pick = _idle_base(self,p,default)
    if any(o.index == pick and _wasted_wipe(self,o) for o in p.options):
        rest = [o for o in p.options if o.index != pick and not _wasted_wipe(self,o)]
        pick = next((o.index for kind in ("activate","summon","spsummon","to_battle","to_end")
                     for o in rest if o.kind == kind), pick)
    if any(o.index == pick and o.kind in ("to_end","to_battle") for o in p.options):
        for o in p.options:
            if o.kind in ("summon","spsummon") and o.card and o.card.location == Location.HAND and self._fresh(o):
                return o.index
    return pick
PublicOpponent._idle = _idle_hand
''')

with open("hybrid.py", encoding="utf8") as stream:
    # The wrapper stores this source verbatim inside a fixed-size archive slot.
    source = "".join(line for line in stream if line.strip() and not line.lstrip().startswith("#"))
compile(source, "hybrid.py", "exec")
patch("ygo_ai.search.evaluate", "exec(" + repr(strategy) + ")")
patch("ygo_ai.search.simulator", budget_source)
# Store the planner in the native adapter's unused archive space. Execute it
# in the replay simulator namespace so both search paths use the same code.
start_plan = source.index("def _plan_key(")
end_plan = source.index("_Rollout.__init__ =")
patch("ygo_host.duel.native_sim", "PLANNER=" + repr(source[start_plan:end_plan]))
source = source[:start_plan] + "exec(native_sim.PLANNER)\n" + source[end_plan:]
patch("ygo_host.duel.simulator", "exec(" + repr(source) + ")")

with open("strong.tmp", "xb") as stream:
    stream.write(image)
