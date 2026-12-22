"""Resumable, balanced benchmark over the built-in deck catalog."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import contextmanager
import hashlib
import json
import msvcrt
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, INTERNAL, prepare
from lumens_zh import ai, lua_traits
from lumens_zh.paths import Game


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def schedule(ids, rounds, seed):
    """Round robin: each pair gets both deck orders and both AI assignments."""
    order = sorted(ids)
    rng = random.Random(seed)
    rng.shuffle(order)
    if len(order) % 2:
        order.append(None)
    if not 1 <= rounds < len(order):
        raise ValueError(f'rounds must be between 1 and {len(order)-1}')
    for r in range(rounds):
        for i, (left, right) in enumerate(zip(order[:len(order)//2], reversed(order[len(order)//2:]))):
            if left is None or right is None:
                continue
            block = f'{r:03}-{i:03}'
            draw_seed = rng.randrange(2**31)
            for flip in range(2):
                decks = (left,right) if not flip else (right,left)
                for seat in range(2):
                    yield dict(id=f'{block}-{flip}{seat}', block=block, decks=decks,
                               seed=draw_seed, seat=seat)
        order = [order[0], order[-1], *order[1:-1]]


def mirror_schedule(ids, count, seed):
    """Draw decks before assigning one shared deal seed per seat swap."""
    order=sorted(ids)
    if not 1<=count<=len(order):
        raise ValueError(f'mirror deck count must be between 1 and {len(order)}')
    rng=random.Random(seed)
    for i,deck in enumerate(rng.sample(order,count)):
        block=f'mirror-{i:03}'
        draw_seed=rng.randrange(2**31)
        for seat in range(2):
            yield dict(id=f'{block}-{seat}',block=block,decks=(deck,deck),
                       seed=draw_seed,seat=seat,mirror=True)


@contextmanager
def writer_lock(path):
    """Windows releases the byte lock even if the runner is terminated."""
    with path.with_suffix(path.suffix+'.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError('another runner is using this benchmark database') from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def plan(db, manifest, games):
    db.executescript('''
        CREATE TABLE IF NOT EXISTS manifest (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT);
        CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY, spec TEXT NOT NULL, result TEXT);
    ''')
    with db:
        old = db.execute('SELECT data FROM manifest').fetchone()
        if old:
            if old[0] != encode(manifest):
                raise ValueError('benchmark inputs changed; use a new database')
        else:
            db.execute('INSERT INTO manifest VALUES(1,?)', (encode(manifest),))
            db.executemany('INSERT INTO games(id,spec) VALUES(?,?)',
                           [(g['id'],encode(g)) for g in games])


def report(db):
    rows = [(json.loads(s),json.loads(r) if r else None)
            for s,r in db.execute('SELECT spec,result FROM games ORDER BY id')]
    points, by_block, by_deck, by_seat = [], {}, {}, [[],[]]
    statuses, stats, limits = {}, [[],[]], [{},{}]
    for g,r in rows:
        status = r['status'] if r else 'pending'
        statuses[status] = statuses.get(status,0)+1
        if status != 'finished':
            continue
        seat = g['seat']
        score = .5 if r['winner']==2 else float(r['winner']==seat)
        points.append(score)
        by_block.setdefault(g['block'],[]).append(score)
        by_deck.setdefault(g['decks'][seat],[]).append(score)
        by_seat[seat].append(score)
        for index in range(2):
            stats[index].extend(r['ms'][seat if index==0 else 1-seat])
            for k,n in r.get('limits',[{},{}])[seat if index==0 else 1-seat].items():
                limits[index][k] = limits[index].get(k,0)+n
    sizes={g['block']:2 if g.get('mirror') else 4 for g,_ in rows}
    blocks=[sum(v)/len(v) for key,v in by_block.items() if len(v)==sizes[key]]
    def mean(v):
        return round(sum(v)/len(v),4) if v else None
    def latency(v):
        v.sort()
        if not v:
            return {}
        return {k:v[min(len(v)-1, (len(v)*p+99)//100-1)]
                for k,p in [('p50_ms',50),('p95_ms',95),('p99_ms',99)]} | {
                    'samples':len(v),'over_10s':sum(t>10000 for t in v)}
    ci = None
    if len(blocks)>=2:
        rng = random.Random(0)
        draws = sorted(sum(rng.choices(blocks,k=len(blocks)))/len(blocks) for _ in range(2000))
        ci = [round(draws[i],4) for i in (50,1949)]
    return dict(total=len(rows), status=statuses, candidate_score=mean(points),
                paired_score=mean(blocks), complete_blocks=len(blocks), block_bootstrap_ci95=ci,
                first_second=[mean(v) for v in by_seat], covered_decks=len(by_deck),
                deck_scores={k:[len(v),mean(v)] for k,v in sorted(by_deck.items())},
                latency=dict(candidate=latency(stats[0]),baseline=latency(stats[1])),
                limits=dict(candidate=dict(sorted(limits[0].items())),baseline=dict(sorted(limits[1].items()))))


def run(args, db):
    game = Game()
    entries = json.loads((game.tree/'content/game/enemy_decks.json').read_text(encoding='utf-8-sig'))
    decks = {d['id']:{k:d[k] for k in ('main','extra')} for d in entries}
    if len(decks)!=len(entries):
        raise ValueError('duplicate built-in deck IDs')
    games = list(mirror_schedule(decks,args.mirrors,args.seed) if args.mirrors else
                 schedule(decks,args.rounds,args.seed))
    with tempfile.TemporaryDirectory(prefix='lumens-league-') as tmp:
        folder = Path(tmp)
        prepare(folder)
        if args.baseline != 'original':
            rev = subprocess.check_output(['git','rev-parse','--verify',args.baseline+'^{commit}'],
                                          cwd=ai.ROOT,text=True).strip()
            sources = {n:subprocess.check_output(['git','show',f'{rev}:ai/{n}'],cwd=ai.ROOT)
                       for n in ('build.py','hybrid.py','strategy.py')}
            baseline = ai.build((folder/'original.bin').read_bytes(),sources=sources,
                                expected=ai.V64 if rev.startswith('55b0188') else None)
            (folder/'baseline.bin').write_bytes(baseline)
        else:
            rev,baseline = 'original',(folder/'original.bin').read_bytes()
        manifest = dict(schema=1, decks=digest(encode(decks).encode()), catalog=len(decks),
                        runtime=game.runtime.name, core=digest((INTERNAL/'ygo_res/vendor/build/ocgcore.dll').read_bytes()),
                        card_db={p.name:digest(p.read_bytes()) for p in sorted(game.card_db_dir.glob('*.cdb'))},
                        baseline=ai.fingerprint(baseline), revision=rev, candidate=ai.PLUS,
                        index=digest((folder/lua_traits.NAME).read_bytes()),
                        harness={n:digest((Path(__file__).parent/n).read_bytes())
                                 for n in ('league.py','engine.py','seat.py')},
                        rounds=args.rounds, seed=args.seed, lp=args.lp, speed=args.speed,
                        max_jobs=args.max_jobs, timeout=args.timeout, workers=args.workers,
                        info='version-default', engine='arena-python')
        if args.mirrors:
            manifest.update(mirrors=args.mirrors)
        plan(db,manifest,games)
        pending = [json.loads(row[0]) for row in db.execute('SELECT spec FROM games WHERE result IS NULL ORDER BY id')]
        if args.limit:
            pending = pending[:args.limit]
        print(f'{len(decks)} built-in decks; {len(games)} scheduled; {len(pending)} queued',flush=True)
        stop = threading.Event()
        active, lock = set(),threading.Lock()

        def play(g):
            if stop.is_set():
                return None
            # Images and index are read-only; each match gets independent stderr files.
            duel = Duel(folder)
            with lock:
                if stop.is_set():
                    return None
                active.add(duel)
            timeout = threading.Event()
            def expire():
                timeout.set()
                duel.stop()
            timer = threading.Timer(args.timeout,expire)
            t = time.monotonic()
            ms, sources, limits, jobs, turn = [[],[]],[{},{}],[{},{}],[0,0],0
            def frame(f):
                nonlocal turn
                seat = f['team']
                if seat < 0:
                    turn = f['turn']
                    return
                ms[seat].append(f['ms'])
                source = f['source']
                sources[seat][source] = sources[seat].get(source,0)+1
                for key in (f.get('limit'),f.get('reason') and 'fallback:'+f['reason']):
                    if key:
                        limits[seat][key] = limits[seat].get(key,0)+1
                jobs[seat] += sum(done for _,done in f['batches'])
            versions = ['baseline' if rev!='original' else 'original']*2
            versions[g['seat']] = 'plus'
            timer.start()
            result, reason = None,None
            try:
                result = duel.play([decks[x] for x in g['decks']],versions,g['seed'],
                                   args.lp,args.speed,frame,fixed_work=args.max_jobs,metrics_only=True,
                                   log_tag=g['id'])
            except (RuntimeError,ValueError,OSError) as exc:
                reason = str(exc)
            finally:
                timer.cancel()
                with lock:
                    active.discard(duel)
            if stop.is_set():
                return None
            status = ('timeout' if timeout.is_set() else 'error' if not result else
                      'limit' if result['winner']==3 else 'finished')
            return dict(status=status,winner=result['winner'] if result else None, reason=reason,
                        turn=turn, ms=ms, sources=sources, limits=limits, jobs=jobs, seconds=round(time.monotonic()-t,2))

        pool = ThreadPoolExecutor(max_workers=args.workers)
        queue = iter(pending)
        futures = {}
        def submit():
            g = next(queue,None)
            if g:
                futures[pool.submit(play,g)] = g
        try:
            for _ in range(args.workers):
                submit()
            while futures:
                done,_ = wait(futures,return_when=FIRST_COMPLETED)
                for f in done:
                    g = futures.pop(f)
                    result = f.result()
                    if result is not None:
                        with db:
                            db.execute('UPDATE games SET result=? WHERE id=?',(encode(result),g['id']))
                        print(g['id'],*g['decks'],result['status'],result['winner'],result['seconds'],flush=True)
                    submit()
        except KeyboardInterrupt:
            print('Interrupted; completed results are saved.',flush=True)
        finally:
            stop.set()
            with lock:
                for duel in active:
                    duel.stop()
            pool.shutdown(cancel_futures=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('db', type=Path, help='SQLite result file')
    p.add_argument('--report',action='store_true')
    p.add_argument('--baseline',default='55b0188',help='Git revision or original')
    p.add_argument('--rounds',type=int,default=2)
    p.add_argument('--mirrors',type=int,default=0,help='sample N decks and play each against itself with an AI seat swap')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--lp',type=int,choices=(4000,8000),default=8000)
    p.add_argument('--speed',choices=('fast','normal','full'),default='fast')
    p.add_argument('--max-jobs',type=int,default=0,help='fixed Python simulations per decision; 0 uses wall time')
    p.add_argument('--timeout',type=int,default=300,help='wall seconds per game')
    p.add_argument('--workers',type=int,default=2)
    p.add_argument('--limit',type=int,default=0,help='run only this many pending games')
    a = p.parse_args()
    if a.report:
        with sqlite3.connect(a.db.resolve().as_uri()+'?mode=ro',uri=True) as db:
            print(json.dumps(report(db),indent=2))
        return
    if not 1<=a.workers<=16 or a.timeout<1 or min(a.limit,a.max_jobs,a.mirrors)<0 or (a.max_jobs and a.speed=='full'):
        p.error('invalid worker count, timeout, limit, or fixed-work setting')
    a.db.parent.mkdir(parents=True,exist_ok=True)
    with writer_lock(a.db),sqlite3.connect(a.db) as db:
        run(a,db)
        print(json.dumps({k:v for k,v in report(db).items() if k!='deck_scores'},indent=2))


if __name__ == '__main__':
    main()
