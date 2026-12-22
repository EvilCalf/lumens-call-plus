"""Manage only the AI module slots, independent of the server translation hook."""
import hashlib
import marshal
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import frozen_host as host
from . import lua_traits
from .paths import ROOT

MODULES = ("ygo_ai.search.simulator", "ygo_ai.search.evaluate", "ygo_engine.hidden",
           "ygo_host.duel.sim_opponent", "ygo_host.duel.native_sim", "ygo_host.duel.simulator")
STOCK = "d3c6a137448a7a1908b02e23944036e8b1469ecbd98db2a08d4b04461e6e23fe"
V3 = "084aec337acc46922ab5bda440aacb65b7ec50dfa94080623badd02c80d1c660"
V4 = "78e2ee2d7fc5053cd37260b161dddbabfc187f8ec9f4d2851b6f95ad80477b34"
V4_PLUS = "7bfc6ef206c378c510bb4a08fa2d7baf9c001c11512c852f3c841094456135bc"
V5 = "f7387238aa464cdc30a254c8c03d041cd504b0884e2e4cad23868f3f4c739a23"
V51 = "49baa49e395585bc1b1b8185cf047419e34e1094f69467c0fc1a7b38d3158971"
V55 = "d6b2dfeea3dc4eb8909d2c723311f1ca3e5c8d306731edaebc4299822da56c71"
V56 = "56c59aa9a01069b6f99f4c22ab362dafede9aeb171185afbcd55f07c4ec97e2b"
V57 = "0d3c5fa733d358ea722eee8131917115b25b439fb4eda79480b02bba4d10c5c2"
V58 = "2724346237cb56ef093657be23aa975289aed36f3ef417841522b56c1c7343b4"
V60 = "9e3ec4539c2098ad2f9a7aff2a24b9a57653a6704ac5c00024a868e1adaf3d42"
V61 = "a4350abc2a0b89215ba83d8db69f5c0bd5d69b40346a3ca736c35580ba6badcd"
V62 = "6920edb22a89318cdd4518fd8bb765879d31ff4efd5e7297965039a5cdd61378"
V63 = "8b117c59ca6c5ad755b0fc540cfabd332cf48ffdd723050efa317321ff151447"
V64 = "be0f49640603e6b1e28e63c6d82afb6e64290641410edfb1b4d20d6e8ab9f67c"
V65 = "3e5e8579060a96190c30680db3be57019a6062be71ab1d00e9c7d83b9a2630de"
V651 = "83f8351439cc9cc8c50397a53aa1a3cc4ed15cd51aa029d0b028dc3871450532"
V66 = "df947ac48c4152a7ba4a6d86221b35ae4d6074f3d0d6c51b6a31b2a1784afb5e"
V661 = "c9ad43ea67a9ab5c0273fe63094940ce0b381f12130f03ea83d45618b4bcb828"
V662 = "d5de25a401ca16b7b7ee365a542264ce71ce6fd849143b9a4aa4ce164c21bb7d"
V663 = "37c0e625d4b8223968819bc03f1d84f0cb0935aa8ecfa30a077d1156e99ec504"
V664 = "4032498204af6e794b097030ea14b377bcfd6cdd56c0eb8df7005e02aa495383"
V665 = "cb83c9e1267037a401ec8b649ee9c1fc1ec0404e18990ef66dad77df72422533"
V666 = "972d1077a28893bb80da7c030c29be2eece9334bab6f757613da67ee06d6a529"
V667 = "37ae0cf3fab5a494bd1a78ed424010f160deb9048d52a2aa5c2a23258a876218"
V668 = "c0dd131f8a6ee7c48d721ba9bde85d18121e0d599e5f6a46a4d1fab6140faeb2"
V669 = "0058bad39311bef0ff44e7e56c27e65b7419302e80459bd36c6a76055d45dad8"
V6610 = "5e9fdf79ffeec780b3ce013f160cd98cd4c561eabc4eda2f00793271665317e7"
V6611 = "c8aab5cf9ea62c1aa796292ad1b607c0e46ba2ab74b1451ad432d70efab0a31e"
V6612 = "e9f8af1377f04d4919563752a9e97800fdc814783cfae06e856e413d634977af"
V6613 = "8742c5511dc6b2a045b895947e3b7bc20972df185b5585ba6cabe5ea7ac132f4"
V6614 = "e3f977c787dcb9c90704e9f555d97c3a3dc777f7af5eef6fd6e00e6379e69bab"
V6615 = "7e50b7b280e681cc45eff9e183e80574f9f0211beeb93c5063637eee4ba18175"
V6616 = "2bb7fbed04b09a396e6d3a37d5c441080c859dbc47a1ed24adcc5bba35390bf4"
V6617 = "4624eb970ec171d8c9c7a8a3bd80ec02154fcfa9a5c83d00cc2ca6e0a0b5d6d9"
V6618 = "86b3100afdeb498139b06625361cfb36cb92c70d99c8835bd9c4d8883fcf610d"
V70 = "3aeec9a8a4ba699073aaf0203037e82077ece1a372fb38039ff47655783f7a9d"
V71 = "49cb6553cd9c9b07ffbf22d677f350a22998d4011d6b4eee07a8012df5218605"
V72 = "5aded3a5ae8e525868d76c688fc55316a2d7893c7014e4700cccc6f15288fb67"
V73_DEV = "950689fac9d63f977bf5f5f97bbe751c89ad841b95841a63e3035228a8fe3846"
V73 = "41d867039edaf82ecf1f364c12b810cb568b564530e4e27c437dad6c73b1fa85"
V74 = "ee3d8da0889599c8d257965c5ae019fa71ffbff22a01de21edb81290fe0844ac"
PLUS = "8b410f36b43ba5ba8fde7f14099e9cc2410533f9f6b13352c3c00f7e49683c96"
LABEL = "V7.5"
# Installed builds whose AI modules match STOCK and pass ai/test.ps1 and arena/smoke.py.
GAME_VERSIONS = ("0.2.2075", "0.2.2079")
VERSIONS = {STOCK: "原版", V3: "V3", V4: "V4", V4_PLUS: "V4",
            V5: "V5", V51: "V5.1", V55: "V5.5", V56: "V5.6", V57: "V5.7",
            V58: "V5.8", V60: "V6.0", V61: "V6.1", V62: "V6.2", V63: "V6.3",
            V64: "V6.4", V65: "V6.5", V651: "V6.5.1", V66: "V6.6", V661: "V6.6.1",
            V662: "V6.6.2", V663: "V6.6.3", V664: "V6.6.4", V665: "V6.6.5", V666: "V6.6.6", V667: "V6.6.7", V668: "V6.6.8", V669: "V6.6.9", V6610: "V6.6.10", V6611: "V6.6.11", V6612: "V6.6.12", V6613: "V6.6.13", V6614: "V6.6.14", V6615: "V6.6.15", V6616: "V6.6.16", V6617: "V6.6.17", V6618: "V6.6.18", V70: "V7.0", V71: "V7.1", V72: "V7.2", V73_DEV: "V7.3 preview", V73: "V7.3", V74: "V7.4", PLUS: LABEL}


def slots(binary):
    start = binary.rindex(b"PYZ\0")
    index = start + int.from_bytes(binary[start+8:start+12], "big")
    entries = dict(marshal.loads(binary[index:]))
    for name in MODULES:
        _, offset, size = entries[name]
        if offset < 12 or start + offset + size > index:
            raise ValueError("AI 模块位置无效")
        yield slice(start + offset, start + offset + size)


def fingerprint(binary):
    return hashlib.sha256(b"".join(binary[s] for s in slots(binary))).hexdigest()


def backup_path():
    # The six AI modules are identical in every supported build, so one stock copy serves all of them.
    # Game updates replace the sidecar folder, so a backup there always matches the installed build.
    current = host.HOST.with_name("ygo-host.pre-ai.bak")
    legacy = host.HOST.with_name("ygo-host.pre-ai-2075.bak")
    return legacy if legacy.exists() and not current.exists() else current


def index_path():
    return host.HOST.parent / "_internal" / lua_traits.NAME


def status():
    try:
        value = fingerprint(host.HOST.read_bytes())
    except (OSError, KeyError, ValueError, EOFError):
        return "无法识别"
    if value in (V60, V61, V62, V63, V64, V65, V651, V66, V661, V662, V663, V664, V665, V666, V667, V668, V669, V6610, V6611, V6612, V6613, V6614, V6615, V6616, V6617, V6618, V70, V71, V72, V73_DEV, V73, V74, PLUS) and not index_path().is_file():
        return VERSIONS[value] + "（缺少效果索引，请选 A 修复）"
    return VERSIONS.get(value, "未支持的版本")


# The packaged game and the launcher use different Python bytecode versions.
COMPILER = """
import ctypes, os, sys
internal = sys.argv[1]
directory = os.add_dll_directory(internal)
runtime = ctypes.CDLL(os.path.join(internal, 'python314.dll'))
runtime.Py_SetPath(os.pathsep.join((os.path.join(internal, 'base_library.zip'), internal)))
runtime.Py_Initialize()
sys.exit(runtime.PyRun_SimpleString(b"exec(open('build.py','rb').read())") != 0)
"""


def build(original, *, sources=None, expected=PLUS):
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        (work / "original.tmp").write_bytes(original)
        for name in ("build.py", "hybrid.py", "strategy.py"):
            if sources is None:
                shutil.copyfile(ROOT / "ai" / name, work / name)
            else:
                (work / name).write_bytes(sources[name])
        subprocess.run([sys.executable, "-c", COMPILER, str(host.HOST.parent / "_internal")],
                       cwd=work, check=True)
        result = (work / "strong.tmp").read_bytes()
        if expected is not None and fingerprint(result) != expected:
            raise ValueError("AI 模块重建校验失败")
        return result


def change(enable):
    current = host.HOST.read_bytes()
    version = fingerprint(current)
    if version not in VERSIONS:
        raise ValueError("不支持此 AI 版本")
    index = index_path()
    if enable and version == PLUS:
        host._atomic(index, lua_traits.compile_index())
        return
    if not enable and version == STOCK:
        index.unlink(missing_ok=True)
        return
    backup = backup_path()
    if not backup.exists() and version == STOCK:
        host._atomic(backup, current)
    original = backup.read_bytes()
    if fingerprint(original) != STOCK:
        raise ValueError("原版 AI 备份校验失败")
    output = bytearray(current)
    for dest, src in zip(slots(current), slots(original)):
        if dest.stop - dest.start != src.stop - src.start:
            raise ValueError("AI 模块长度不匹配")
        output[dest] = original[src]
    result = build(output) if enable else bytes(output)
    if enable:
        data = lua_traits.compile_index()
        previous = index.read_bytes() if index.exists() else None
    if host.HOST.read_bytes() != current:
        raise ValueError("主机文件已变化，请重新操作")
    if enable:
        host._atomic(index, data)
    try:
        host._atomic(host.HOST, result)
    except OSError:
        if enable:
            if previous is None:
                index.unlink(missing_ok=True)
            else:
                host._atomic(index, previous)
        raise
    if not enable:
        index.unlink(missing_ok=True)
