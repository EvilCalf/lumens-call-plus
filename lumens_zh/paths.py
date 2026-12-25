"""Where the game keeps its files, and the backups the patch makes before it changes any of them."""
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # lumens-call-plus/
GAME = Path(os.environ.get("LUMENS_ZH_GAME", ROOT.parent))
if (GAME / "app" / "resources" / "build-info.json").is_file():
    GAME = GAME / "app"
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ygo-tt-rogue"
portable_data = GAME.parent / "data" / "ygo-tt-rogue"
if not (DATA_DIR / "runtime").is_dir() and (portable_data / "runtime").is_dir():
    DATA_DIR = portable_data
BACKUP = ROOT / "backup"
BACKUP_INDEX = BACKUP / "index.json"


class Game:
    """The files the patch works on: the start-up update in use (``updates/<id>/``) if there is one, and the
    app's own unpacked copy (``runtime/<resources_id>/``)."""

    def __init__(self):
        manifest = json.loads((GAME / "resources" / "sidecar" / "_internal" / "ygo_res" / "manifest.json")
                              .read_text(encoding="utf-8"))
        self.version = manifest.get("app_version")
        self.card_db_dir = DATA_DIR / "BabelCDB"
        self.runtime = DATA_DIR / "runtime" / manifest["resources_id"]
        self.update = None
        try:
            cur = json.loads((DATA_DIR / "updates" / "current.json").read_text(encoding="utf-8"))["update"]
            folder = DATA_DIR / "updates" / f"{cur['commit'][:12]}-{cur['sha256'][:8]}"
            # A cached update for an older installation base cannot be loaded by the new sidecar.
            if (cur.get("base") == manifest.get("base_id")
                    and (folder / ".complete").is_file()
                    and (folder / "py" / "ygo_host" / "server.py").is_file()):
                self.update = folder
        except (OSError, ValueError, KeyError):
            pass

    @property
    def roots(self):
        """The trees with ``client/dist`` and ``content``: the update's first (the one the game runs)."""
        out = []
        if self.update is not None:
            out.append(self.update / "tree")
        if not getattr(self, "update_only", False) and (self.runtime / "client").is_dir():
            out.append(self.runtime)
        return out

    @property
    def tree(self):
        return self.roots[0]

    @property
    def host_pkg(self):
        return self.update / "py" / "ygo_host" if self.update is not None else None

    def strings_conf(self):
        for root in (self.runtime, self.update / "tree" if self.update else None):
            if root is not None and (root / "vendor" / "strings.conf").is_file():
                return root / "vendor" / "strings.conf"
        return None


class Backups:
    """Originals of the changed files (``backup/<path under the data dir>``) and the files the patch added."""

    def __init__(self):
        try:
            self.index = json.loads(BACKUP_INDEX.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.index = {"changed": [], "added": []}

    def _key(self, path):
        return str(Path(path).resolve().relative_to(DATA_DIR.resolve())).replace("\\", "/")

    def save(self):
        BACKUP.mkdir(parents=True, exist_ok=True)
        BACKUP_INDEX.write_text(json.dumps(self.index, indent=1), encoding="utf-8")

    def keep(self, path):
        """Back ``path`` up before it changes (once: the first copy is the original)."""
        key = self._key(path)
        if key not in self.index["changed"]:
            dest = BACKUP / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
            self.index["changed"].append(key)
            self.save()

    def added(self, path):
        key = self._key(path)
        if key not in self.index["added"]:
            self.index["added"].append(key)
            self.save()

    def original(self, path):
        """The original content of ``path`` (the backup when it was changed)."""
        b = BACKUP / self._key(path)
        return b if b.is_file() else Path(path)

    def prune(self):
        """Drop backups of game versions whose folder (``runtime/<id>``, ``updates/<id>``) is gone. Returns the count."""
        if not (DATA_DIR / "runtime").is_dir():
            return 0  # data folder not found: keep everything rather than guess
        def gone(key):
            return not (DATA_DIR / "/".join(key.split("/")[:2])).exists()
        stale = [k for k in self.index["changed"] if gone(k)]
        for key in stale:
            (BACKUP / key).unlink(missing_ok=True)
        for folder in {"/".join(k.split("/")[:2]) for k in stale}:
            shutil.rmtree(BACKUP / folder, ignore_errors=True)
        self.index["changed"] = [k for k in self.index["changed"] if k not in stale]
        self.index["added"] = [k for k in self.index["added"] if not gone(k)]
        if stale:
            self.save()
        return len(stale)

    def restore(self):
        """Put every original back and remove what the patch added. Returns (restored, removed)."""
        restored = removed = 0
        for key in self.index["changed"]:
            src, dest = BACKUP / key, DATA_DIR / key
            if src.is_file() and dest.parent.is_dir():
                shutil.copy2(src, dest)
                restored += 1
        for key in self.index["added"]:
            p = DATA_DIR / key
            if p.is_file():
                p.unlink()
                removed += 1
        self.index["added"] = []
        self.save()
        return restored, removed
