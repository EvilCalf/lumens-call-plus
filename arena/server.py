"""Local, single-user spectator and batch controller."""
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import webbrowser

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import launcher
if __name__ == '__main__':
    game = launcher.locate(launcher.candidates()) or launcher.choose()
    if not game:
        sys.exit(0)
    os.environ['LUMENS_ZH_GAME'] = str(game)

from arena.engine import Duel, prepare, prepare_workers, refresh_search_config
from arena.decks import catalog
from arena.art import ArtCache
from arena.audit import flags, local_manifest
from lumens_zh import ai
from lumens_zh.paths import Game, DATA_DIR, ROOT

def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


class Arena:
    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.Lock()
        self.running = False
        self.message = '选择两套卡组，开始对战'
        self.games = []
        self.records = []
        self.duel = None
        self.cancel = False
        self.id = 0
        self.match = None
        self.names = load(ROOT/'translations/content/enemy_decks.json')
        self.names.setdefault('Blue-Eyes','青眼白龙')
        self.decks = catalog(Game())
        self.cards = {}
        aliases = {}
        for path in [*Game().card_db_dir.glob('*.cdb'),ROOT/'data/zh-cards.cdb']:
            db = sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
            try:
                aliases.update(db.execute('select id,alias from datas where alias>0 and alias!=id'))
                for code,name,desc in db.execute('select id,name,desc from texts'):
                    self.cards[code] = [name,desc or '']
            finally:
                db.close()
        self.art = ArtCache(DATA_DIR/'images',aliases)

    def catalog(self):
        return [[i,self.names.get(d['name'],d['name']),len(d['main']),len(d['extra'])]
                for i,d in self.decks.items()]

    def deck(self, item):
        if isinstance(item,str) and item in self.decks:
            d = self.decks[item]
            return dict(d)
        if not isinstance(item,dict):
            raise ValueError('请选择卡组')
        deck = {k:item.get(k) for k in ('main','extra')}
        if not all(isinstance(v,list) for v in deck.values()) or not (
                5 <= len(deck['main']) <= 60 and len(deck['extra']) <= 15):
            raise ValueError('YDK 需要 5–60 张主卡，额外卡组最多 15 张')
        for code in deck['main']+deck['extra']:
            if type(code)!=int or code not in self.cards or not 0<code<2**32:
                raise ValueError(f'卡库中找不到卡号 {str(code)[:25]}')
        return deck

    def start(self, body):
        decks = [self.deck(x) for x in body['decks']]
        versions = body['versions']
        n,seed,lp = (body[k] for k in ('count','seed','lp'))
        if (len(decks)!=2 or not isinstance(versions,list) or len(versions)!=2 or
                any(v not in ('plus','original') for v in versions) or
                'speed' in body or lp not in (4000,8000) or
                type(n)!=int or not 1<=n<=100 or type(seed)!=int or not 0<=seed<=2147483500):
            raise ValueError('对战参数无效')
        with self.lock:
            if self.running:
                raise ValueError('已有对局运行中')
            self.games = []
            self.records = []
            self.match = dict(lp=lp,teams=[
                [self.names.get(self.decks[x]['name'],self.decks[x]['name']) if isinstance(x,str) else 'YDK 自选卡组',
                 ai.LABEL if v=='plus' else '原版 CPU'] for x,v in zip(body['decks'],versions)])
            self.id += 1
            self.cancel = False
            self.running = True
            self.message = '正在准备独立引擎'
            threading.Thread(target=self.run,args=(decks,versions,n,seed,lp),daemon=True).start()
            return self.id

    def run(self, decks, versions, n, seed, lp):
        try:
            if not (self.folder/'ready').exists():
                prepare(self.folder)
                prepare_workers(self.folder)
                (self.folder/'ready').touch()
            else:
                refresh_search_config(self.folder)
            manifest = local_manifest(self.folder,lp)
            for i in range(n):
                flip = i%2
                frames = []
                order = slice(None,None,-1 if flip else 1)
                # Seat-ordered copy for replay.py; the viewer always shows deck 1 on the left.
                record = dict(spec=dict(decks=decks[order],versions=versions[order],seed=seed+i),
                              manifest=manifest,responses=[],frames=[])
                with self.lock:
                    if self.cancel:
                        break
                    self.message = f'正在模拟第 {i+1} / {n} 局'
                    self.duel = Duel(self.folder)
                    game = dict(seed=seed+i,first=flip,frames=frames)
                    self.games.append(game)
                    self.records.append(record)
                def publish(frame):
                    view = frame
                    if flip:
                        view = dict(frame,sides=frame['sides'][::-1],active=frame['active']^1,
                                    team=frame['team']^1 if frame['team']>=0 else frame['team'])
                    with self.lock:
                        record['frames'].append(frame)
                        frames.append(view)
                        game['flags']=flags(frames)
                def respond(step, choice):
                    with self.lock:
                        record['responses'].append([step,choice])
                result = self.duel.play(decks[order],versions[order],seed+i,lp,None,publish,
                                        production=True,record=respond)
                if result:
                    if flip:
                        if result['winner']<2:
                            result['winner'] ^= 1
                        result['searched'].reverse()
                        result['bots'].reverse()
                    game.update(result)
            self.message = '模拟完成'
        except Exception as exc:
            if not self.cancel:
                self.message = f'模拟中断 · {exc}'
                print(self.message,flush=True)
        finally:
            with self.lock:
                if self.cancel:
                    self.message = '已停止模拟'
                self.running = False
                self.duel = None

    def stop(self):
        with self.lock:
            self.cancel = True
            if self.duel:
                self.duel.stop()

    def poll(self, index, offset):
        with self.lock:
            games = [{**{k:v for k,v in g.items() if k!='frames'},'length':len(g['frames']),
                      'turn':g['frames'][-1]['turn'] if g['frames'] else 0} for g in self.games]
            frames = self.games[index]['frames'][offset:offset+40] if 0<=index<len(games) else []
            codes = {c[0] for f in frames for side in f['sides']
                     for k in ('hand','monsters','spells','grave','banished','extraCards')
                     for c in side.get(k,[]) if c and c[0]}
            codes.update(s['field'][0] for f in frames for s in f['sides'] if s['field'])
            self.art.allowed.update(c for c in codes if c in self.cards)
            return dict(id=self.id, match=self.match, running=self.running, message=self.message, games=games, frames=frames,
                        cards={c:[*self.cards.get(c,['','']),bool(self.art.path(c))] for c in codes})


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self, data, mime='application/json', status=200, disposition=None):
        if not isinstance(data,bytes):
            data = json.dumps(data,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        if disposition:
            self.send_header('Content-Disposition',disposition)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','private, max-age=3600' if mime=='image/jpeg' else 'no-store')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        try:
            self.wfile.write(data)
        except (ConnectionError,OSError):
            pass

    def route(self):
        u = urlsplit(self.path)
        if self.headers.get('Host') != self.server.host or not u.path.startswith(self.server.prefix):
            return '',{}
        return u.path[len(self.server.prefix):],parse_qs(u.query)

    def do_GET(self):
        path,q = self.route()
        a = self.server.arena
        if path in ('index.html','style.css','view.js'):
            mime = {'index.html':'text/html','style.css':'text/css','view.js':'text/javascript'}[path]
            return self.reply((HERE/path).read_bytes(),mime+'; charset=utf-8')
        if path=='catalog':
            return self.reply(a.catalog())
        if path=='poll':
            try:
                return self.reply(a.poll(int(q['game'][0]),max(0,int(q['from'][0]))))
            except (ValueError,KeyError):
                return self.reply({},status=400)
        if path=='export':
            try:
                index = int(q['game'][0])
                with a.lock:
                    record = a.records[index] if 0<=index<len(a.records) else None
                    data = record and json.dumps(record,ensure_ascii=False,separators=(',',':')).encode()
            except (ValueError,KeyError):
                return self.reply({},status=400)
            if data:
                return self.reply(data,'application/json; charset=utf-8',
                                  disposition=f'attachment; filename="arena-{a.id}-{index+1}.json"')
        if path.startswith('art/') and path[4:].isdigit() and len(path)<16:
            file = a.art.path(int(path[4:]))
            if file and file.exists():
                return self.reply(file.read_bytes(),'image/jpeg')
        self.reply({},status=404)

    def do_POST(self):
        path,_ = self.route()
        if self.headers.get('Origin')!='http://'+self.server.host or self.headers.get('Content-Type')!='application/json':
            return self.reply({},status=403)
        try:
            size = int(self.headers.get('Content-Length',0))
            if not 0<size<=32768:
                raise ValueError('请求长度无效')
            body = json.loads(self.rfile.read(size))
            if path=='art':
                return self.reply(dict(status=self.server.arena.art.ensure(body['code'])))
            if path=='start':
                return self.reply(dict(id=self.server.arena.start(body)))
            if path=='stop':
                self.server.arena.stop()
                return self.reply({})
            self.reply({},status=404)
        except (ValueError,TypeError,KeyError) as exc:
            self.reply(dict(error=str(exc)),status=400)


def serve(folder):
    server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
    server.host = '127.0.0.1:'+str(server.server_port)
    server.prefix = '/'+secrets.token_urlsafe(20)+'/'
    server.arena = Arena(folder)
    return server


if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='lumens-arena-') as folder:
        with serve(Path(folder)) as server:
            url = 'http://'+server.host+server.prefix+'index.html'
            print('观战器已就绪。请保留此窗口，按 Ctrl+C 退出。',url,flush=True)
            webbrowser.open(url)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                server.arena.stop()
                while server.arena.running:
                    threading.Event().wait(.1)
