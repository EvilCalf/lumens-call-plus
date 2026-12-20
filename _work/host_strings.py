r"""Quoted English texts in the given host source files that the current tables (level 3) do not translate.

    python\python.exe _work\host_strings.py <file.py> ...
"""
import re, sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[1])
sys.path.insert(0, ROOT)
import patch
from lumens_zh import zh_hook
from lumens_zh.paths import Backups, Game

game, backups = Game(), Backups()
data, _ = patch.build_tables(game, 3, patch._unsafe(game, backups))
tr = zh_hook.Translator(data)
for path in sys.argv[1:]:
    src = open(path, encoding="utf-8").read()
    for m in re.finditer(r"(?<![\w\"])[\"']([A-Z0-9][^\"'\n{}]{3,160})[\"']", src):
        s = m.group(1)
        zh = tr.text(s)
        if " " in s and re.search(r"[A-Za-z]{3}", zh):
            print(f"{path.rsplit(chr(92), 1)[-1]}:{src.count(chr(10), 0, m.start()) + 1}: {s}  →  {zh}")
