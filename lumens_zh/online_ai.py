"""Apply the same search extensions to a verified start-up update's Python sources."""
import ast
import hashlib

from . import ai
from .paths import ROOT

# Stock source hashes from online update 34ca4afb0f22 (base 0.2.2083).
STOCK_HASHES = {
    "ygo_ai.factory": "2559b1358bb7049e3e620ad4877b4566f0c632dc25d8d34b04985342f9c3d66a",
    "ygo_ai.search.simulator": "39dfdbf647c2f048ba4d84a05ad86e8b982371b68f4c561e66d49f0363b2d5dd",
}
MARKER = b"\n\n# Lumen's Call Plus: expanded search\n"


def suffixes():
    # Reuse the exact wrapper logic from the frozen AI build without changing its fingerprints.
    tree = ast.parse((ROOT / "ai" / "build.py").read_text(encoding="utf-8"))
    scripts = {}
    for node in tree.body:
        if (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Name) and node.value.func.id == "patch"):
            name, source = map(ast.literal_eval, node.value.args)
            scripts[name] = MARKER + ("exec(" + repr(source) + ")\n").encode("utf-8")
    if set(scripts) != set(STOCK_HASHES):
        raise ValueError("在线 AI 扩展模块配置不完整")
    return scripts


def _stock(module, current, suffix):
    if current.endswith(suffix):
        original = current[:-len(suffix)]
    else:
        original = current
        if MARKER in current:
            raise ValueError(f"在线 AI 补丁校验失败：{module}")
    if hashlib.sha256(original).hexdigest() != STOCK_HASHES[module]:
        raise ValueError(f"不支持的在线 AI 源码版本：{module}")
    return original


def plan(game, enable):
    if game.update is None:
        return []
    changes = []
    for module, suffix in suffixes().items():
        path = game.update / "py" / (module.replace(".", "/") + ".py")
        if not enable and not path.is_file():
            continue
        current = path.read_bytes()
        if not enable and MARKER not in current:
            continue
        original = _stock(module, current, suffix)
        wanted = original + suffix if enable else original
        if wanted != current:
            changes.append((path, current, wanted))
    return changes


def apply(changes):
    # Check all preimages first; roll back only files changed by this transaction.
    for path, before, _ in changes:
        if path.read_bytes() != before:
            raise ValueError(f"在线 AI 文件已变化：{path.name}")
    done = []
    try:
        for path, before, after in changes:
            ai.host._atomic(path, after)
            done.append((path, before, after))
    except OSError:
        for path, before, after in reversed(done):
            if path.read_bytes() == after:
                ai.host._atomic(path, before)
        raise


def status(game):
    if game.update is None:
        return None
    try:
        count = len(plan(game, True))
    except (OSError, ValueError, SyntaxError):
        return "不支持的版本"
    if count == len(STOCK_HASHES):
        return "原版"
    if count:
        return "扩展搜索未完整安装"
    try:
        factor = ai.search_multiplier(ai.host.HOST.parent / "_internal" / ai.SEARCH_CONFIG)
        return f"{ai.LABEL}（Boss × {factor}）"
    except (OSError, ValueError):
        return f"{ai.LABEL}（使用原版 Boss 预算）"
