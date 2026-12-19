"""The MyCard Chinese card database (mycard/ygopro-database, locales/zh-CN): fetched fresh from GitHub when
the patch runs, the local copy in ``data/`` when GitHub cannot be reached."""
import hashlib
import json
import sqlite3
import urllib.error
import urllib.request

from .paths import ROOT

DATA = ROOT / "data"
STAMP = DATA / "zh-db.json"          # the GitHub blob sha of each local file
REPO = "mycard/ygopro-database"
FOLDER = "locales/zh-CN"
FILES = {"cards.cdb": DATA / "zh-cards.cdb"}
TIMEOUT_S = 20
USER_AGENT = "lumens-call-plus"


def _get(url, accept=None):
    headers = {"User-Agent": USER_AGENT}
    if accept:
        headers["Accept"] = accept
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT_S) as r:
        return r.read()


def _git_sha(data):
    """The sha GitHub gives a file (of its git blob), to compare a local copy without downloading."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _valid(name, data):
    if name.endswith(".cdb"):
        tmp = DATA / "zh-check.tmp"
        tmp.write_bytes(data)
        try:
            con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
            n = con.execute("select count(*) from texts").fetchone()[0]
            con.close()
            return n > 10000
        except sqlite3.Error:
            return False
        finally:
            tmp.unlink(missing_ok=True)
    return b"!system" in data


def refresh(say=print):
    """Bring ``data/`` up to date with GitHub. Never raises: offline, the local files are used."""
    DATA.mkdir(exist_ok=True)
    try:
        stamp = json.loads(STAMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stamp = {}
    try:
        listing = json.loads(_get(f"https://api.github.com/repos/{REPO}/contents/{FOLDER}"))
        remote = {e["name"]: e["sha"] for e in listing if e.get("name") in FILES}
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            updated = []
            for name, path in FILES.items():
                try:
                    data = _get(f"https://raw.githubusercontent.com/{REPO}/master/{FOLDER}/{name}")
                    if not _valid(name, data):
                        raise ValueError("invalid database")
                    sha = _git_sha(data)
                    if not path.is_file() or _git_sha(path.read_bytes()) != sha:
                        tmp = path.with_suffix(path.suffix + ".part")
                        tmp.write_bytes(data)
                        tmp.replace(path)
                        updated.append(name)
                    stamp[name] = sha
                except Exception:
                    say(f"MyCard 中文卡片库：GitHub API 请求受限（HTTP {e.code}），直接下载 {name} 失败，使用本地版本。")
                    return
            STAMP.write_text(json.dumps(stamp, indent=1), encoding="utf-8")
            say(f"MyCard 中文卡片库：GitHub API 请求受限，直接下载{'并更新 ' + ', '.join(updated) if updated else '检查后已是最新'}。")
            return
        have = all(p.is_file() for p in FILES.values())
        say(f"MyCard 中文卡片库：GitHub 返回 HTTP {e.code}，{'使用本地版本' if have else '本地也没有，卡片无法汉化'}。")
        return
    except Exception as e:  # offline or a changed API: the local copy
        have = all(p.is_file() for p in FILES.values())
        say(f"MyCard 中文卡片库：无法连接 GitHub（{type(e).__name__}），{'使用本地版本' if have else '本地也没有，卡片无法汉化'}。")
        return
    updated = []
    for name, path in FILES.items():
        sha = remote.get(name)
        if not sha:
            continue
        if path.is_file() and (stamp.get(name) == sha or _git_sha(path.read_bytes()) == sha):
            stamp[name] = sha
            continue
        data = None
        for url, accept in ((f"https://raw.githubusercontent.com/{REPO}/master/{FOLDER}/{name}", None),
                            (f"https://api.github.com/repos/{REPO}/git/blobs/{sha}", "application/vnd.github.raw")):
            try:
                data = _get(url, accept)
                if _git_sha(data) == sha and _valid(name, data):
                    break
                data = None
            except Exception:
                data = None
        if data is None:
            say(f"MyCard 中文卡片库：{name} 下载失败，使用本地版本。")
            continue
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        stamp[name] = sha
        updated.append(name)
    STAMP.write_text(json.dumps(stamp, indent=1), encoding="utf-8")
    say(f"MyCard 中文卡片库：已更新 {', '.join(updated)}。" if updated else "MyCard 中文卡片库：已是最新。")
