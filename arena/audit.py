"""Sample league games for process review, without modifying league results."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import sqlite3
import subprocess
import sys
import tempfile
from threading import Event, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, INTERNAL, prepare
from arena.league import digest, encode
from arena.replay import verify
from lumens_zh import ai, lua_traits
from lumens_zh.paths import Game


def losses(rows):
    """Every finished game the candidate lost, in schedule order."""
    return [(g,r,'loss') for g,r in sorted(rows,key=lambda row:row[0]['id'])
            if r['status']=='finished' and r['winner'] not in (g['seat'],2)]


def sample(rows, count, risks, seed):
    finished = sorted(((g,r) for g,r in rows if r['status']=='finished'),key=lambda row:row[0]['id'])
    random_rows = random.Random(seed).sample(finished, min(count,len(finished)))
    selected = [(g,r,'random') for g,r in random_rows]
    seen = {g['id'] for g,_,_ in selected}
    def priority(row):
        g,r = row
        return (r['status']=='finished', -max((m for side in r['ms'] for m in side),default=0),g['id'])
    selected.extend((g,r,'risk') for g,r in sorted(rows,key=priority)
                    if g['id'] not in seen)
    return selected[:len(random_rows)+risks]


def flags(frames):
    """Triage only: a frame is before the action, not a proof of avoidable loss."""
    notes = []
    attacks = set()
    pending, canceled, previous = {}, {}, {}
    for i,f in enumerate(frames):
        seat = f['team']
        if seat < 0:
            continue
        side, rival = f['sides'][seat],f['sides'][1-seat]
        turn = f['turn'],seat
        label = f['label']
        if label.startswith('Attack with '):
            attacks.add(turn)
        tags = []
        alternatives = [name for name,_ in f['scores'] if name!=label]
        if label.startswith('Special Summon '):
            if canceled.get(turn)==(label,f['sides']):
                tags.append('retry_canceled_summon')
            pending[turn]=label
        elif label=='Cancel' and turn in pending:
            canceled[turn]=(pending.pop(turn),f['sides'])
        elif f['phase'] not in ('main1','main2') or label.startswith(('Activate ','Normal Summon ')):
            pending.pop(turn,None)
        if label=='End the turn' and f['active']==seat and f['phase'] in ('main1','main2'):
            if sum(bool(c) for c in side['monsters'])>=2 and any(
                    name.startswith('Special Summon ') for name in alternatives):
                tags.append('ended_with_summon')
            old=previous.get(turn)
            if old and side.get('deck',0)<old.get('deck',0):
                old_names={c[1] for c in old.get('hand',[]) if c}
                added={c[1] for c in side.get('hand',[]) if c and c[1]}-old_names
                if any(prefix+name in alternatives for name in added
                       for prefix in ('Normal Summon ','Special Summon ','Activate ','Set ')):
                    tags.append('unused_new_card')
        previous[turn]=side
        if (f['turn']>1 and label=='End the turn' and f['active']==seat and
                f['phase']=='main1' and turn not in attacks and
                not any(rival['monsters']) and any(c and c[2]>0 and c[4] in ('attack',1) for c in side['monsters']) and
                any(name=='Enter the Battle Phase' for name,_ in f['scores'])):
            tags.append('passed_open_battle')
        following = frames[i+1] if i+1<len(frames) else None
        if (following and following['turn']==f['turn'] and f['active']==seat and
                label.startswith('Activate ') and any(side['monsters']) and
                not any(following['sides'][seat]['monsters']) and
                following['sides'][seat]['extra']>side['extra']):
            tags.append('own_field_emptied_extra_return')
        if f['ms']>30000:
            tags.append('decision_over_30s')
        if f.get('reason') in ('no_result','no_score','deadline'):
            tags.append('fallback_'+f['reason'])
        if tags:
            notes.append(dict(frame=i,step=f.get('step'),tags=tags,team=seat,
                              turn=f['turn'],source=f.get('source'),label=label,
                              alternatives=alternatives[:8]))
    return notes


def local_manifest(folder, lp):
    """What environment() checks, for a game played outside the league with images prepared in folder."""
    game = Game()
    decks = {d['id']:{k:d[k] for k in ('main','extra')} for d in json.loads(
        (game.tree/'content/game/enemy_decks.json').read_text(encoding='utf-8-sig'))}
    return dict(decks=digest(encode(decks).encode()), runtime=game.runtime.name,
                core=digest((INTERNAL/'ygo_res/vendor/build/ocgcore.dll').read_bytes()),
                card_db={p.name:digest(p.read_bytes()) for p in sorted(game.card_db_dir.glob('*.cdb'))},
                harness={n:digest((Path(__file__).parent/n).read_bytes()) for n in ('engine.py','seat.py')},
                candidate=ai.PLUS, index=digest((folder/lua_traits.NAME).read_bytes()),
                baseline=ai.fingerprint((folder/'original.bin').read_bytes()), revision='original',
                lp=lp, speed=None, max_jobs=0)


def environment(manifest, folder):
    """Rebuild the league's images in folder; returns decks and the baseline version name."""
    game = Game()
    decks = {d['id']:{k:d[k] for k in ('main','extra')} for d in json.loads(
        (game.tree/'content/game/enemy_decks.json').read_text(encoding='utf-8-sig'))}
    if (digest(encode(decks).encode()) != manifest['decks'] or
            game.runtime.name!=manifest['runtime'] or
            digest((INTERNAL/'ygo_res/vendor/build/ocgcore.dll').read_bytes())!=manifest['core'] or
            {p.name:digest(p.read_bytes()) for p in game.card_db_dir.glob('*.cdb')}!=manifest['card_db'] or
            any(digest((Path(__file__).parent/n).read_bytes())!=manifest['harness'][n]
                for n in ('engine.py','seat.py'))):
        raise ValueError('league cards, runtime, core or replay harness has changed')
    prepare(folder)
    if ai.PLUS!=manifest['candidate'] or digest((folder/lua_traits.NAME).read_bytes())!=manifest['index']:
        raise ValueError('league candidate or Lua index has changed')
    rev = manifest['revision']
    if rev=='original':
        if ai.fingerprint((folder/'original.bin').read_bytes())!=manifest['baseline']:
            raise ValueError('league baseline has changed')
        return decks,'original'
    sources = {n:subprocess.check_output(['git','show',f'{rev}:ai/{n}'],cwd=ai.ROOT)
               for n in ('build.py','hybrid.py','strategy.py')}
    image = ai.build((folder/'original.bin').read_bytes(),sources=sources,expected=manifest['baseline'])
    (folder/'baseline.bin').write_bytes(image)
    return decks,'baseline'


def run(db, output, count, risks, seed, timeout, lost=False, workers=1):
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as conn:
        manifest = json.loads(conn.execute('SELECT data FROM manifest').fetchone()[0])
        rows = [(json.loads(s),json.loads(r)) for s,r in conn.execute(
            'SELECT spec,result FROM games WHERE result IS NOT NULL ORDER BY id')]
    chosen = losses(rows) if lost else sample(rows,count,risks,seed)
    if not chosen:
        raise ValueError('no eligible completed league rows')
    output.mkdir(parents=True,exist_ok=True)
    # Resume: skip games already written by an earlier run.
    chosen = [c for c in chosen if not (output/(c[0]['id']+'.json')).exists()]
    with tempfile.TemporaryDirectory(prefix='lumens-audit-') as tmp:
        folder = Path(tmp)
        decks,old = environment(manifest,folder)
        def review(item):
            g,original,stratum = item
            path = output/(g['id']+'.json')
            duel, expired = Duel(folder),Event()
            frames, responses = [],[]
            def expire():
                expired.set()
                duel.stop()
            timer = Timer(timeout,expire)
            versions = [old,old]
            versions[g['seat']] = 'plus'
            result = error = None
            timer.start()
            try:
                result = duel.play([decks[d] for d in g['decks']],versions,g['seed'],
                                   manifest['lp'],manifest['speed'],frames.append,
                                   fixed_work=manifest['max_jobs'],record=lambda step,choice:responses.append([step,choice]))
            except (RuntimeError,ValueError,OSError) as exc:
                error = str(exc)
            finally:
                timer.cancel()
            notes = flags(frames)
            record = dict(spec=g,stratum=stratum,seed=seed,manifest=manifest,
                          league_status=original['status'],league_winner=original['winner'],
                          replay=result,timeout=expired.is_set(),error=error,
                          flags=notes,responses=responses,frames=frames)
            mismatch = verify(folder,decks,old,record,timeout=timeout)
            record.update(exact_replay=mismatch is None,divergence=mismatch)
            with path.open('x',encoding='utf-8') as out:
                json.dump(record,out,ensure_ascii=False,separators=(',',':'))
            print(g['id'],stratum,len(frames),'frames',len(notes),'flags',
                  'timeout' if expired.is_set() else result or error,
                  'exact' if mismatch is None else f'diverged {mismatch}',flush=True)
        # Each review starts its own seat processes; images in folder are read-only.
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for future in [pool.submit(review,c) for c in chosen]:
                future.result()


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('db',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--random',type=int,default=6)
    p.add_argument('--risk',type=int,default=3)
    p.add_argument('--seed',type=int,default=142)
    p.add_argument('--timeout',type=int,default=300)
    p.add_argument('--losses',action='store_true',help='replay every finished game the candidate lost')
    p.add_argument('--workers',type=int,default=1)
    a = p.parse_args()
    if min(a.random,a.risk)<0 or (a.random+a.risk<1 and not a.losses) or a.timeout<1 or not 1<=a.workers<=16:
        p.error('invalid sample counts, timeout or workers')
    run(a.db,a.output,a.random,a.risk,a.seed,a.timeout,a.losses,a.workers)
