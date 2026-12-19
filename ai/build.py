"""Build AI modules from the supported original host using its Python 3.14 runtime."""
import marshal
import zlib

with open("original.tmp", "rb") as stream:
    image = bytearray(stream.read())
start = image.rindex(b"PYZ\0")
toc = start + int.from_bytes(image[start+8:start+12], "big")
entries = dict(marshal.loads(image[toc:]))


def compact(code):
    # Python 3.14 CO_HAS_DOCSTRING. Keep constant indices and debug locations.
    values = [compact(c) if isinstance(c, type(code)) else c for c in code.co_consts]
    if code.co_flags & 0x4000000 and values and isinstance(values[0], str):
        values[0] = ""
    return code.replace(co_consts=tuple(values))


def patch(key, source):
    _, offset, size = entries[key]
    pos = start + offset
    original = marshal.loads(zlib.decompress(image[pos:pos+size]))
    # Reclaim the module docstring so the archive offsets stay valid.
    original = original.replace(co_consts=("",) + original.co_consts[1:])
    if key == "ygo_host.duel.simulator":
        original = compact(original)
    wrapper = compile('exec("ORIGINAL")\n' + source, original.co_filename, "exec")
    wrapper = wrapper.replace(co_consts=tuple(
        original if item == "ORIGINAL" else item for item in wrapper.co_consts
    ))
    payload = zlib.compress(marshal.dumps(wrapper), 9)
    if len(payload) > size:
        raise ValueError(f"{key} exceeds its archive slot by {len(payload)-size}")
    image[pos:pos+size] = payload.ljust(size, b"\0")


patch('ygo_ai.search.simulator', '''for preset in TIER_BUDGETS.values():
    preset.update(max_candidates=10, rollouts_per_candidate=2, playouts=128,
                  time_cap_s=5.0, line_cap_s=12.0)
del preset
''')

patch('ygo_ai.search.evaluate', '''from dataclasses import replace
_resource_weights = replace(DEFAULT_WEIGHTS, card=510.0, backrow=430.0, set_risk=260.0,
                            lp_caution_per_hand=250.0, unfinished=850.0)
_base_explain = explain
def explain(state, weights=DEFAULT_WEIGHTS):
    if state.winner is not None:
        return _base_explain(state, weights)
    if weights is DEFAULT_WEIGHTS:
        weights = _resource_weights
    terms = _base_explain(state, weights)
    def reserve(side):
        return 160 * min(2, side.hand) + 80 * min(2, side.set_traps)
    terms["reserve"] = reserve(state.ours) - reserve(state.theirs)
    terms["zone_cost"] = -getattr(state, "_zone_cost", 0)
    terms["tactics"] = getattr(state, "_tactics", 0)
    return terms
''')

patch('ygo_engine.hidden','''
hide_lua.__code__ = hide_lua.__code__.replace(co_consts=tuple(
    item.replace("LOCATION_HAND+LOCATION_DECK","LOCATION_DECK") if isinstance(item,str) else item
    for item in hide_lua.__code__.co_consts))
''')

patch('ygo_host.duel.sim_opponent','''
_PUBLIC |= Location.HAND
_idle_base = PublicOpponent._idle
def _idle_hand(self,p,default):
    pick = _idle_base(self,p,default)
    if any(o.index == pick and o.kind in ("to_end","to_battle") for o in p.options):
        for o in p.options:
            if o.kind in ("summon","spsummon") and o.card and o.card.location == Location.HAND and self._fresh(o):
                return o.index
    return pick
PublicOpponent._idle = _idle_hand
''')

with open("hybrid.py", encoding="utf8") as stream:
    # The wrapper stores this source verbatim inside a fixed-size archive slot.
    source = "".join(line for line in stream if not line.lstrip().startswith("#"))
compile(source, "hybrid.py", "exec")
patch("ygo_host.duel.simulator", "exec(" + repr(source) + ")")

with open("strong.tmp", "xb") as stream:
    stream.write(image)
