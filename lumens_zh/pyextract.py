"""The texts the host program writes itself (``ygo_host`` and the game packages of the start-up update): string
literals and f-strings in its Python source, for ``translations/host.json``. An f-string becomes a template:
``f"Gain {n} LP"`` → ``Gain {p0} LP``."""
import ast
import re

_LOG_NAMES = {"logger", "logging", "log", "_log", "LOGGER"}
# calls whose string arguments are never shown: lookups, paths, patterns, parsing
_QUIET_CALLS = {"get", "getattr", "setattr", "hasattr", "startswith", "endswith", "split", "rsplit", "join",
                "compile", "match", "search", "sub", "findall", "fullmatch", "replace", "strip", "Path",
                "open", "environ", "getenv", "import_module", "Field", "Literal", "TypeVar", "warn",
                "format", "encode", "decode", "strftime", "strptime", "loads", "dumps", "partition", "exec"}


def _call_name(call):
    f = call.func
    if isinstance(f, ast.Attribute):
        return f.attr, (f.value.id if isinstance(f.value, ast.Name) else None)
    if isinstance(f, ast.Name):
        return f.id, None
    return None, None


class _Collector(ast.NodeVisitor):
    def __init__(self):
        self.texts = []
        self.parents = []

    def generic_visit(self, node):
        self.parents.append(node)
        super().generic_visit(node)
        self.parents.pop()

    def _quiet(self):
        """Inside something that never reaches the player (a log line, a comparison, a lookup key)."""
        child = None
        for p in reversed(self.parents):
            if isinstance(p, ast.Compare):
                return True
            if isinstance(p, ast.Subscript) and child is p.slice:
                return True
            if isinstance(p, ast.Dict) and child in p.keys:
                return True
            if isinstance(p, ast.Call):
                name, owner = _call_name(p)
                if owner in _LOG_NAMES or name in _QUIET_CALLS:
                    return True
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
                return False
            child = p
        return False

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return  # a docstring
        self.generic_visit(node)

    def visit_Constant(self, node):
        if isinstance(node.value, str) and not self._quiet():
            self.texts.append(node.value)

    def visit_JoinedStr(self, node):
        if self._quiet():
            return
        out, n = "", 0
        for part in node.values:
            if isinstance(part, ast.Constant):
                out += str(part.value).replace("{", "").replace("}", "")
            else:
                out += "{p%d}" % n
                n += 1
        self.texts.append(out)


def host_texts(py_files):
    """Every candidate text of the files, in order (duplicates and files Python 3.12 cannot parse skipped)."""
    seen, out = set(), []
    for path in py_files:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, ValueError, UnicodeDecodeError):
            continue
        c = _Collector()
        c.visit(tree)
        for t in c.texts:
            if t not in seen:
                seen.add(t)
                out.append(t)
    return out


PLACEHOLDER = re.compile(r"\{p\d+\}")
