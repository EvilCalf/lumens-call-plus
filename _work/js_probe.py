r"""Patch one page script in memory with the current tables and show what a snippet becomes (no files written).

    python\python.exe _work\js_probe.py <script name prefix> <snippet> [chars to show]
"""
import re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
import patch
from lumens_zh import jspatch
from lumens_zh.paths import Backups, Game

prefix, snippet = sys.argv[1], sys.argv[2]
game, backups = Game(), Backups()
unsafe = patch._unsafe(game, backups)
hook, js_templates = patch.build_tables(game, 3, unsafe)
exact, names = hook["exact"], hook["names"]
patcher = jspatch.Patcher(lambda s: names.get(s) or exact.get(s), js_templates, patch.JS_KEYS)
for path, src in patch._all_bundles(game, backups):
    if path.name.startswith(prefix) and game.tree in path.parents:
        new, n = patcher.patch(src)
        new, _ = jspatch.wrap_enums(new)
        width = int(sys.argv[3]) if len(sys.argv) > 3 else 100
        for text, label in ((src, "before"), (new, "after ")):
            i = text.find(snippet)
            print(label, text[max(0, i - 20):i + width] if i >= 0 else "(snippet not found)")
        if snippet not in new:
            m = re.search(r"var i=e=>.{0,80}", new)
            print("after ", m.group(0) if m else "")
