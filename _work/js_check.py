r"""Patch every page script in memory with the current tables and write the results to _work\_jscheck\ for a
syntax check (the game's files are not touched):

    python\python.exe _work\js_check.py
    tools\node.exe --experimental-vm-modules --no-warnings tools\check_js.mjs _work\_jscheck
"""
import shutil, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
import patch
from lumens_zh import jspatch
from lumens_zh.paths import Backups, Game

OUT = Path(ROOT) / "_work" / "_jscheck"
game, backups = Game(), Backups()
unsafe = patch._unsafe(game, backups)
hook, js_templates = patch.build_tables(game, 3, unsafe)
exact, names = hook["exact"], hook["names"]
patcher = jspatch.Patcher(lambda s: names.get(s) or exact.get(s), js_templates, patch.JS_KEYS)
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
files = sites = 0
for path, src in patch._all_bundles(game, backups):
    if game.tree not in path.parents:
        continue
    new, _ = patcher.patch(src)
    new, k = jspatch.wrap_enums(new)
    (OUT / path.name).write_text(new, encoding="utf-8")
    files += 1
    sites += k
print(f"{files} scripts, {sites} enum/plural sites → {OUT}")
