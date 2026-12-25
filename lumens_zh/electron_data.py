"""Store Electron data under the game and link its Windows user-data path directly."""
import base64
import os
from pathlib import Path
import subprocess
import uuid


def _is_link(path):
    try:
        return bool(path.lstat().st_file_attributes & 0x400)
    except FileNotFoundError:
        return False


def _link_target(path):
    value = os.readlink(path)
    if value.startswith("\\\\?\\"):
        value = value[4:]
    return Path(os.path.abspath(path.parent / value))


def _junction(link, target):
    def literal(value):
        return "'" + str(value).replace("'", "''") + "'"
    script = ("$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path "
              + literal(link) + " -Target " + literal(target) + " | Out-Null")
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                             "-EncodedCommand", encoded], capture_output=True)
    if result.returncode:
        raise OSError("无法创建目录联接，请检查 Windows 权限。")


def _retarget(link, target):
    """Replace a junction with rollback if renaming fails."""
    token = uuid.uuid4().hex
    new = link.with_name(link.name + ".new-" + token)
    old = link.with_name(link.name + ".old-" + token)
    _junction(new, target)
    try:
        link.rename(old)
        try:
            new.rename(link)
        except OSError:
            old.rename(link)
            raise
        os.rmdir(old)
    finally:
        if _is_link(new):
            os.rmdir(new)


def ensure(game):
    if os.name != "nt":
        return
    game = Path(game).resolve()
    root = game.parent if game.name.lower() == "app" and (game / "resources" / "build-info.json").is_file() else game
    source = root / "electron-data"
    target = root / "data" / "electron-data"
    roaming = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Lumens Call"
    if not source.exists() and not _is_link(source) and not target.exists():
        return
    if _is_link(target) or _is_link(target.parent):
        raise OSError("数据目标包含目录联接，已停止迁移。")
    source_link = _is_link(source)
    if source_link and source.resolve() != target.resolve():
        raise OSError("旧 Electron 链接指向其他位置，请先核对数据。")
    if not source_link and source.exists() and target.exists():
        raise OSError("两处 Electron 数据均已存在，请先核对。")
    roaming_link = _is_link(roaming)
    if roaming_link:
        direct = _link_target(roaming)
        if direct not in (source, target):
            raise OSError("C 盘 Electron 链接指向其他位置，请先核对。")
    elif roaming.exists():
        raise OSError("Roaming 下已有独立的 Lumens Call 目录，请先核对。")
    if source_link and roaming_link and direct == target:
        os.rmdir(source)
        return
    processes = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "Get-Process -Name 'Lumens Call','ygo-host' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty ProcessName; exit 0"],
        capture_output=True, text=True, errors="replace")
    if processes.returncode or processes.stdout.strip():
        raise OSError("请完全关闭游戏后再迁移 Electron 数据。")
    target.parent.mkdir(exist_ok=True)
    moved = False
    if not source_link and source.exists():
        if not source.is_dir():
            raise OSError("electron-data 不是目录。")
        source.rename(target)
        moved = True
    if not target.is_dir():
        raise OSError("找不到 Electron 数据目录。")
    try:
        if roaming_link and direct != target:
            _retarget(roaming, target)
        elif not roaming_link:
            roaming.parent.mkdir(parents=True, exist_ok=True)
            _junction(roaming, target)
    except OSError:
        if moved:
            target.rename(source)
        raise
    if source_link:
        os.rmdir(source)
    print(f"Electron 数据路径已指向 {target}")
