"""On-demand printed card art, sharing the game's permanent disk cache."""
from http.client import HTTPException
import os
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = 'https://images.ygoprodeck.com/images/cards/{}.jpg'
USER_AGENT = 'Lumens-Call-Plus-Arena/1.0 (non-commercial local spectator; cached card art)'
LIMIT = 4 * 1024 * 1024
# The host's IMAGE_PASSCODES for cards released under a different passcode.
OFFICIAL = {100459001:91583378, 100459004:91461780, 100459006:63250533,
            100459009:53038955, 100459015:51193716, 100459020:13450581, 100459022:86343295}


class ArtCache:
    def __init__(self, root, aliases):
        self.root = root
        self.aliases = aliases
        self.allowed = set()
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(2)
        self.active = set()
        self.missing = set()
        self.retry = {}
        self.next_request = 0

    def path(self, code):
        for number in dict.fromkeys((code, OFFICIAL.get(code,code))):
            for size in ('full','small','cropped'):
                path = self.root/size/f'{number}.jpg'
                if path.is_file() and path.stat().st_size:
                    return path
        if code in self.missing and code in self.aliases:
            return self.full_path(self.aliases[code])

    def full_path(self, code):
        path = self.root/'full'/f'{code}.jpg'
        return path if path.is_file() and path.stat().st_size else None

    def ensure(self, code):
        if type(code) is not int or code not in self.allowed:
            return 'denied'
        if self.path(code):
            return 'ready'
        number = OFFICIAL.get(code,code)
        with self.slots:
            result = self.download(number)
            if result == 'missing' and code in self.aliases:
                self.missing.add(code)
                return self.download(self.aliases[code])
            return result

    def download(self, code):
        folder = self.root/'full'
        path = folder/f'{code}.jpg'
        with self.lock:
            if self.full_path(code):
                return 'ready'
            if code in self.missing or path.with_suffix('.missing').exists():
                self.missing.add(code)
                return 'missing'
            now = time.monotonic()
            if code in self.active or now < self.retry.get(code,0) or self.next_request > now+1:
                return 'retry'
            self.active.add(code)
            delay = max(0,self.next_request-now)
            self.next_request = now+delay+.3
        try:
            time.sleep(delay)
            request = Request(URL.format(code), headers={'User-Agent':USER_AGENT})
            with urlopen(request,timeout=9) as response:
                data = response.read(LIMIT+1)
                if (response.status != 200 or response.headers.get_content_type()!='image/jpeg'
                        or len(data)>LIMIT or not data.startswith(b'\xff\xd8\xff') or not data.endswith(b'\xff\xd9')):
                    raise ValueError('Invalid JPEG')
            folder.mkdir(exist_ok=True,parents=True)
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(dir=folder,delete=False) as stream:
                    tmp = stream.name
                    stream.write(data)
                if not self.full_path(code):
                    os.replace(tmp,path)
            finally:
                if tmp and os.path.exists(tmp):
                    os.unlink(tmp)
            return 'ready' if self.full_path(code) else 'retry'
        except HTTPError as exc:
            exc.close()
            with self.lock:
                if exc.code == 404:
                    self.missing.add(code)
                    return 'missing'
                if exc.code == 429:
                    self.next_request = time.monotonic()+60
                self.retry[code] = time.monotonic()+30
        except (OSError,HTTPException,ValueError):
            with self.lock:
                self.retry[code] = time.monotonic()+30
        finally:
            with self.lock:
                self.active.discard(code)
        return 'retry'
