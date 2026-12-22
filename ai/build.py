import marshal
import zlib

with open("original.tmp", "rb") as stream:
    image = bytearray(stream.read())
start = image.rindex(b"PYZ\0")
index = start + int.from_bytes(image[start + 8:start + 12], "big")
entries = dict(marshal.loads(image[index:]))


def patch(module, source):
    _, offset, size = entries[module]
    pos = start + offset
    original = marshal.loads(zlib.decompress(image[pos:pos + size]))
    wrapper = compile('exec("ORIGINAL")\nexec(' + repr(source) + ')', original.co_filename, "exec")

    def pack(code):
        wrapped = wrapper.replace(co_consts=tuple(
            code if value == "ORIGINAL" else value for value in wrapper.co_consts))
        return zlib.compress(marshal.dumps(wrapped), 9)

    payload = pack(original)
    if len(payload) > size and isinstance(original.co_consts[0], str):
        original = original.replace(co_consts=("",) + original.co_consts[1:])
        payload = pack(original)
    if len(payload) > size:
        payload = pack(original.replace(co_linetable=b""))
    if len(payload) > size:
        raise ValueError(f"{module} exceeds archive slot by {len(payload) - size} bytes")
    image[pos:pos + size] = payload.ljust(size, b"\0")


patch("ygo_ai.search.simulator", '''
def _expanded_budget():
    import json, os, sys
    path = os.environ.get('LUMENS_PLUS_SEARCH_CONFIG') or os.path.join(
        sys._MEIPASS, 'lumens-plus-search.json')
    try:
        with open(path, encoding='utf-8') as stream:
            factor = json.load(stream)['boss_multiplier']
        if type(factor) is not int or factor < 1:
            raise ValueError('invalid Boss multiplier')
        return {key: value*factor for key, value in TIER_BUDGETS[Tier.BOSS].items()}
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return dict(TIER_BUDGETS[Tier.BOSS])

_boss = _expanded_budget()
for _budget in TIER_BUDGETS.values():
    _budget.update(_boss)
del _boss, _budget, _expanded_budget
''')
patch("ygo_ai.factory", '''
_original_make_bot = make_bot
_original_build_backend = build_backend

def make_bot(tier, *args, **kwargs):
    return _original_make_bot(Tier.BOSS, *args, **kwargs)

def build_backend(config, *args, **kwargs):
    if config.backend in (BackendKind.SEARCH, BackendKind.SCRIPTED):
        config = config.model_copy(update={'tier': Tier.BOSS})
    return _original_build_backend(config, *args, **kwargs)
''')

with open("strong.tmp", "xb") as stream:
    stream.write(image)
