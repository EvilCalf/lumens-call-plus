"""Restartable archive with a bounded worker pool and a single SQLite writer."""
from email.utils import parsedate_to_datetime
import argparse, json, sqlite3, time, urllib.request, urllib.error, random
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path

base = Path(__file__).resolve().parent/'data'
db = sqlite3.connect(base/'teams.sqlite')
db.execute('CREATE TABLE IF NOT EXISTS teams(id INTEGER PRIMARY KEY,status TEXT,n INTEGER,payload TEXT)')
db.execute('CREATE TABLE IF NOT EXISTS missing(id INTEGER PRIMARY KEY)')
done = {x[0] for x in db.execute('SELECT id FROM teams UNION SELECT id FROM missing')}
with (base/'index.jsonl').open() as f:
    rows = {x['id']:x for x in map(json.loads,f)}
url = 'https://ygo-tt-relay.lumenscall.workers.dev/universes/{}/team'

def parse(i,d):
    if d.get('universeId')!=i or d.get('status')!=rows[i]['status'] or 'snapshot' not in d:
        raise ValueError((i,list(d)))
    snap=d['snapshot']
    if snap is None:
        return []
    result=[]
    for seat,p in enumerate(snap['players']):
        def zone(cards):
            return [{k:c[k] for k in ('passcode','upgrades','upgrade_counts','upgrade_amounts') if k in c}
                    for c in cards]
        if not p.get('deck'):
            continue
        result.append(dict(universe=i,status=d['status'],seat=seat,stage=snap.get('stage'),
            core=p.get('core_id'),main=zone(p['deck']),extra=zone(p.get('extra_deck') or []),
            extra_reported='extra_deck' in p,relics=p.get('relics',[])))
    return result


def plan(percent):
    rng=random.Random(66452)
    queue=[]
    target=0
    for status in ('saved','lost'):
        ids=[i for i,r in rows.items() if r['status']==status]
        quota=(len(ids)*percent+50)//100
        target+=quota
        rng.shuffle(ids)
        pending=[i for i in ids if i not in done]
        remaining=max(0,quota-(len(ids)-len(pending)))
        queue.extend(pending[:remaining])
        print(status,'target',quota,'pending',remaining)
    rng.shuffle(queue)
    return target,queue

def fetch(i):
    req=urllib.request.Request(url.format(i),headers={'User-Agent':'LumensCallPlus/1.0 (deck archive)','Accept':'application/json'})
    with urllib.request.urlopen(req,timeout=25) as response:
        return parse(i,json.load(response))

def retry_seconds(value):
    if not value:
        return 0
    try:
        return max(0,int(value))
    except ValueError:
        try:
            return max(0,parsedate_to_datetime(value).timestamp()-time.time())
        except (ValueError,TypeError,OverflowError):
            return 0

def run(workers,percent):
    target,queue=plan(percent)
    initial=target-len(queue)
    start=time.monotonic()
    minimum_interval=0.5 if workers>1 else 2.0
    interval=minimum_interval
    next_send=cooldown=start
    backoff=60
    streak=0
    completed=decks=errors=0
    active={}
    stop=False
    print('workers',workers,'starting',initial,'/',target,flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while queue or active:
            if (base/'pause-download').exists():
                stop=True
            can_send=queue and not stop and len(active)<workers
            delay=max(next_send,cooldown)-time.monotonic()
            if can_send and delay<=0:
                i=queue.pop()
                active[pool.submit(fetch,i)]=i
                next_send=time.monotonic()+interval
                continue
            if not active:
                if stop or not queue:
                    break
                time.sleep(min(delay,1.0))
                continue
            timeout=min(delay,1.0) if can_send else 1.0
            for task in wait(active,timeout=timeout,return_when=FIRST_COMPLETED).done:
                i=active.pop(task)
                try:
                    players=task.result()
                except urllib.error.HTTPError as e:
                    print(i,'HTTP',e.code,'Retry-After',e.headers.get('Retry-After'),flush=True)
                    if e.code==429:
                        queue.append(i)
                        now=time.monotonic()
                        if now>=cooldown:
                            interval=min(8.0,interval*2)
                            cooldown=now+backoff
                            backoff=min(1800,backoff*2)
                        cooldown=max(cooldown,now+retry_seconds(e.headers.get('Retry-After')))
                        streak=0
                        print(f'Global cooldown {cooldown-now:.0f}s; automatic retry at {1/interval:.3g} req/s',flush=True)
                        continue
                    if e.code!=404:
                        errors+=1
                        stop=stop or e.code in (401,403) or errors>=4
                        continue
                    with db:
                        db.execute('INSERT OR IGNORE INTO missing VALUES(?)',(i,))
                except (OSError,ValueError,KeyError,TypeError,AttributeError) as e:
                    print(i,str(e)[:160],flush=True)
                    errors+=1
                    stop=stop or errors>=4
                    continue
                else:
                    with db:
                        db.execute('INSERT OR IGNORE INTO teams VALUES(?,?,?,?)',
                                   (i,rows[i]['status'],len(players),json.dumps(players)))
                    decks+=len(players)
                errors=0
                if time.monotonic()>=cooldown:
                    streak+=1
                    if streak>=120:
                        interval=max(minimum_interval,interval*0.8)
                        backoff=60
                        streak=0
                completed+=1
                count=initial+completed
                rate=completed/max(.001,time.monotonic()-start)
                print(f'{count}/{target} {count/target:.2%} +{decks} decks {rate:.2f}/s ETA {(target-count)/rate/60:.1f}min',flush=True)
    print('finished' if initial+completed==target else 'incomplete; resume to retry')
    return initial+completed==target

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--workers',type=int,default=1,choices=range(1,11))
    parser.add_argument('--percent',type=int,default=100,choices=range(1,101))
    args=parser.parse_args()
    raise SystemExit(0 if run(args.workers,args.percent) else 1)
