"""Locate the Windows installation before loading modules that bind host paths."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
MANIFEST = "resources/sidecar/_internal/ygo_res/manifest.json"


def candidates():
    yield ROOT.parent
    saved = ROOT / "game-path.txt"
    if saved.is_file():
        yield Path(saved.read_text(encoding="utf-8-sig").strip())
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                    0, winreg.KEY_READ | view) as key:
                    for i in range(winreg.QueryInfoKey(key)[0]):
                        try:
                            with winreg.OpenKey(key, winreg.EnumKey(key, i)) as item:
                                name = winreg.QueryValueEx(item, "DisplayName")[0]
                                if "lumens call" in name.lower().replace("'", ""):
                                    yield Path(winreg.QueryValueEx(item, "InstallLocation")[0])
                        except OSError:
                            continue
            except OSError:
                continue
    for base in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        if base in os.environ:
            folder = Path(os.environ[base])
            if base == "LOCALAPPDATA":
                folder /= "Programs"
            for name in ("Lumens Call", "lumens-call", "ygo-tt-rogue"):
                yield folder / name


def locate(paths):
    for path in paths:
        for folder in (path / "app", path):
            if (folder / MANIFEST).is_file() and (folder / "Lumens Call.exe").is_file():
                return folder.resolve()


def choose():
    script = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Windows.Forms
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = '请选择包含 Lumens Call.exe 的游戏目录或其上级安装目录'
$d.ShowNewFolderButton = $false
if ($d.ShowDialog() -eq 'OK') { $d.SelectedPath }
"""
    try:
        result = subprocess.check_output(["powershell.exe", "-NoProfile", "-STA", "-Command", script],
                                         encoding="utf-8").strip().lstrip("\ufeff")
    except (OSError, subprocess.CalledProcessError):
        result = input("请输入游戏目录：").strip().strip('"')
    if result:
        game = locate([Path(result)])
        if not game:
            raise SystemExit("所选目录缺少游戏程序或资源清单，请重新运行补丁。")
        (ROOT / "game-path.txt").write_text(str(game), encoding="utf-8")
        return game


def main():
    game = locate(candidates()) or choose()
    if not game:
        return 0
    os.environ["LUMENS_ZH_GAME"] = str(game)
    import patch
    info = patch.Game()
    print(f"游戏目录：{game}\n游戏版本：{info.version}")
    if info.version not in patch.ai.GAME_VERSIONS:
        print("此版本尚未验证，请先备份游戏文件。")
    if not info.roots:
        print("未找到运行资源，请先启动一次游戏再关闭。")
    return patch.main(["menu"])


if __name__ == "__main__":
    sys.exit(main())
