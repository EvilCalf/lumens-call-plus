"""Install the translation hook in the Windows installer's PyInstaller host."""
import hashlib
import json
import marshal
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from .paths import GAME

HOST = GAME / "resources" / "sidecar" / "ygo-host.exe"
PATCH_DIR = HOST.parent / "_internal" / "lumens_zh_patch"
ORIGINAL = PATCH_DIR / "original.exe"
STAMP = PATCH_DIR / "patched.sha256"
MAGIC = b"MEI\014\013\012\013\016"
COOKIE = struct.Struct("!8sIIII64s")
ENTRY = struct.Struct("!IIIIBc")


def _atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp = Path(temp.name)
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def installed():
    if not HOST.is_file():
        return False
    binary = HOST.read_bytes()
    try:
        start = binary.rindex(b"PYZ\0")
        index = start + int.from_bytes(binary[start+8:start+12], "big")
        _, offset, size = dict(marshal.loads(binary[index:]))["ygo_host.server"]
        return b"_zh_uncached_assets" in zlib.decompress(binary[start+offset:start+offset+size])
    except (ValueError, KeyError, EOFError, zlib.error):
        return False


def restore():
    if installed():
        current = HOST.read_bytes()
        # Legacy backups can contain older AI code or another translation layer.
        _atomic(HOST, _patched_executable(current, remove=True))
        return True
    return False


def _compile_server(original, version, dll, remove=False):
    internal = HOST.parent / "_internal"
    source = (
        "import marshal as _zh_marshal\n"
        f"exec(_zh_marshal.loads({original!r}), globals())\n"
        "try:\n"
        "    import importlib.util as _zh_util\n"
        "    import sys as _zh_sys\n"
        "    from pathlib import Path as _zh_Path\n"
        "    _zh_path = _zh_Path(_zh_sys._MEIPASS) / 'lumens_zh_patch' / 'zh_hook.py'\n"
        "    _zh_spec = _zh_util.spec_from_file_location('_lumens_zh_hook', _zh_path)\n"
        "    _zh_hook = _zh_util.module_from_spec(_zh_spec)\n"
        "    _zh_spec.loader.exec_module(_zh_hook)\n"
        "    _zh_hook.install(_zh_sys.modules[__name__], printed_aliases=True)\n"
        "    _zh_assets_response = BuildAssets.get_response\n"
        "    async def _zh_uncached_assets(self, *args, **kwargs):\n"
        "        response = await _zh_assets_response(self, *args, **kwargs)\n"
        "        response.headers['Cache-Control'] = 'no-store'\n"
        "        return response\n"
        "    BuildAssets.get_response = _zh_uncached_assets\n"
        "except Exception:\n"
        "    logging.getLogger(__name__).exception('zh-patch could not start')\n"
    )
    # Marshal code with the host's Python, whose bytecode may differ from the patch's Python.
    compiler = r"""
import ctypes, os, pathlib, sys
internal, lib, version, source, output, remove = sys.argv[1:]
dll_dir = os.add_dll_directory(internal)
runtime = ctypes.CDLL(str(pathlib.Path(internal) / lib))
runtime.Py_GetVersion.restype = ctypes.c_char_p
major, minor, *_ = runtime.Py_GetVersion().decode().split(".")
assert int(major + minor) == int(version)
runtime.Py_SetPath.argtypes = [ctypes.c_wchar_p]
runtime.Py_SetPath(os.pathsep.join((str(pathlib.Path(internal) / "base_library.zip"), internal)))
runtime.Py_Initialize()
runtime.PyRun_SimpleString.argtypes = [ctypes.c_char_p]
command = (
    "import marshal\n"
    f"with open({source!r}, 'rb') as f: code = compile(f.read(), 'ygo_host/server.py', 'exec')\n"
    "# Remove previously installed translation wrappers before saving the new one.\n"
    "embedded = next(value for value in code.co_consts if isinstance(value, bytes))\n"
    "original = marshal.loads(embedded)\n"
    "while '_zh_uncached_assets' in original.co_names:\n"
    "    original = marshal.loads(next(value for value in original.co_consts if isinstance(value, bytes)))\n"
    "code = code.replace(co_consts=tuple(marshal.dumps(original) if value is embedded else value for value in code.co_consts))\n"
    f"with open({output!r}, 'wb') as f: f.write(marshal.dumps({'original' if remove == '1' else 'code'}))\n"
)
sys.exit(runtime.PyRun_SimpleString(command.encode("utf-8")) != 0)
"""
    with tempfile.TemporaryDirectory(dir=PATCH_DIR) as tmp:
        src, out = Path(tmp) / "wrapper.py", Path(tmp) / "wrapper.marshal"
        src.write_text(source, encoding="utf-8")
        result = subprocess.run([sys.executable, "-c", compiler, str(internal), dll, str(version), str(src), str(out), str(int(remove))],
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode:
            raise ValueError(f"无法编译安装版汉化钩子：{result.stderr.strip()}")
        return out.read_bytes()


def _patched_executable(binary, remove=False):
    end = len(binary) - COOKIE.size
    magic, size, offset, toc_size, version, dll = COOKIE.unpack_from(binary, end)
    if magic != MAGIC or not binary.startswith(b"MZ") or not offset + toc_size + COOKIE.size == size <= len(binary):
        raise ValueError("不支持此安装版主机的打包格式")
    base = len(binary) - size
    cursor = base + offset
    payload, toc = bytearray(), bytearray()
    patched = False
    while cursor < base + offset + toc_size:
        length, pos, packed_size, unpacked_size, compressed, kind = ENTRY.unpack_from(binary, cursor)
        if length < ENTRY.size or cursor + length > end or pos + packed_size > offset:
            raise ValueError("安装版主机的文件索引无效")
        name = binary[cursor + ENTRY.size:cursor + length]
        entry = binary[base + pos:base + pos + packed_size]
        cursor += length
        if kind == b"z" and name.rstrip(b"\0") == b"PYZ.pyz":
            if compressed or not entry.startswith(b"PYZ\0"):
                raise ValueError("不支持此安装版主机的模块格式")
            index = struct.unpack_from("!I", entry, 8)[0]
            modules = dict(marshal.loads(entry[index:]))
            module_kind, start, length_server = modules["ygo_host.server"]
            original = zlib.decompress(entry[start:start + length_server])
            compiled = _compile_server(original, version, dll.rstrip(b"\0").decode("ascii"), remove)
            if start + length_server == index:
                index = start
            replacement = zlib.compress(compiled)
            modules["ygo_host.server"] = (module_kind, index, len(replacement))
            entry = (entry[:8] + struct.pack("!I", index + len(replacement)) + entry[12:index]
                     + replacement + marshal.dumps(list(modules.items())))
            unpacked_size = len(entry)
            patched = True
        toc.extend(ENTRY.pack(length, len(payload), len(entry), unpacked_size, compressed, kind))
        toc.extend(name)
        payload.extend(entry)
    if not patched:
        raise ValueError("安装版主机缺少可汉化的模块")
    footer = COOKIE.pack(MAGIC, len(payload) + len(toc) + COOKIE.size, len(payload), len(toc), version, dll)
    return binary[:base] + payload + toc + footer


def install(hook_src, hook_data):
    PATCH_DIR.mkdir(parents=True, exist_ok=True)
    original = HOST.read_bytes()
    patched = _patched_executable(original)
    _atomic(ORIGINAL, original)
    _atomic(PATCH_DIR / "zh_hook.py", hook_src.read_bytes())
    _atomic(PATCH_DIR / "zh_data.json", json.dumps(hook_data, ensure_ascii=False).encode("utf-8"))
    _atomic(PATCH_DIR / "zh_clear_cache", b"1")
    _atomic(STAMP, _digest(patched).encode("ascii"))
    _atomic(HOST, patched)
