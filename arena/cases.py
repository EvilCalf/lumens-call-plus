"""Find and check minimal replay cases that reach named AI decision points."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from threading import Event, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, prepare
from arena.replay import BOARD, verify
from lumens_zh.paths import Game

CASES = Path(__file__).parent/'cases'
OPPONENT, LP, SPEED, JOBS, TURNS = 'blue_eyes', 8000, 'normal', 12, 6


def names(cards):
    return [c[1] for c in cards if c]


def previous(frames, i):
    """The candidate seat's last decision before frame i in the same turn."""
    for j in range(i-1,-1,-1):
        if frames[j]['team']==0:
            return frames[j] if frames[j]['turn']==frames[i]['turn'] else None
    return None


def following(frames, i):
    for f in frames[i+1:]:
        if f['team']==0:
            return f if f['turn']==frames[i]['turn'] else None
    return None


def swordsoul_cancel(frames, i):
    """Material prompt where the AI cancels the Special Summon it just chose."""
    f, before = frames[i], previous(frames,i)
    return (f['kind']=='select_unselect' and f['label']=='Cancel' and before is not None
            and before['label'].startswith('Special Summon '))


def atlantean_summon(frames, i):
    """Idle prompt with Normal Summons available right after a search added a card this turn."""
    f, before = frames[i], previous(frames,i)
    if f['kind']!='idle' or before is None or not before['label'].startswith('Activate '):
        return False
    old, new = before['sides'][0], f['sides'][0]
    return (new['deck']<old['deck'] and set(names(new['hand']))-set(names(old['hand'])) and
            any(o.startswith('Normal Summon ') for o in f['options']))


def icejade_search(frames, i):
    """Card choice whose pick moves from the deck to the hand."""
    f, after = frames[i], following(frames,i)
    if f['kind']!='select_card' or after is None or ' + ' in f['label']:
        return False
    old, new = f['sides'][0], after['sides'][0]
    return (new['deck']==old['deck']-1 and f['label'] in names(new['hand'])
            and f['label'] not in names(old['hand']))


def tellarknight_xyz(frames, i):
    """Main Phase 2 prompt that offers an Extra Deck Special Summon."""
    f = frames[i]
    extra = set(names(f['sides'][0].get('extraCards',[])))
    return (f['kind']=='idle' and f['phase']=='main2' and
            any(o.startswith('Special Summon ') and o[15:] in extra for o in f['options']))


MATCHERS = {'swordsoul_cancel':('swordsoul_tenyi',swordsoul_cancel),
            'atlantean_summon':('atlantean',atlantean_summon),
            'icejade_search':('icejade',icejade_search),
            'tellarknight_xyz':('tellarknight',tellarknight_xyz)}


def catalog():
    return {d['id']:{k:d[k] for k in ('main','extra')} for d in json.loads(
        (Game().tree/'content/game/enemy_decks.json').read_text(encoding='utf-8-sig'))}


def search(folder, name, seeds, timeout):
    deck, match = MATCHERS[name]
    decks = catalog()
    for seed in seeds:
        frames, responses, found = [],[],[]
        duel, expired = Duel(folder),Event()
        def frame(f):
            if f['team']==0:
                frames.append(f)
                # Search matchers look one decision ahead, so test the previous frame.
                for i in (len(frames)-2,len(frames)-1):
                    if i>=0 and not found and match(frames,i):
                        found.append(frames[i])
            if found or f['turn']>TURNS:
                duel.stop()
        def expire():
            expired.set()
            duel.stop()
        timer = Timer(timeout,expire)
        timer.start()
        try:
            duel.play([decks[deck],decks[OPPONENT]],['plus','original'],seed,LP,SPEED,frame,
                      fixed_work=JOBS,record=lambda step,choice:responses.append([step,choice]),
                      log_tag=name)
        except (RuntimeError,ValueError,OSError):
            pass
        finally:
            timer.cancel()
        print(name,'seed',seed,'found' if found else 'no match',flush=True)
        if found:
            step = found[0]['step']
            keep = ('step','label','kind','options',*BOARD)
            return dict(case=dict(name=name,step=step,label=found[0]['label']),
                        spec=dict(decks=[decks[deck],decks[OPPONENT]],versions=['plus','original'],seed=seed),
                        manifest=dict(lp=LP,speed=SPEED,max_jobs=JOBS),responses=responses[:step+1],
                        frames=[{k:f[k] for k in keep} for f in frames if f['step']<=step])
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--find',nargs='*',choices=sorted(MATCHERS),help='search seeds and write these cases')
    p.add_argument('--seeds',type=int,default=12)
    p.add_argument('--timeout',type=int,default=300)
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix='lumens-cases-') as tmp:
        folder = Path(tmp)
        prepare(folder)
        if a.find is not None:
            CASES.mkdir(exist_ok=True)
            for name in a.find or sorted(MATCHERS):
                record = search(folder,name,range(1,a.seeds+1),a.timeout)
                if record is None:
                    print(name,'not found; try more --seeds',flush=True)
                    continue
                (CASES/(name+'.json')).write_text(json.dumps(record,ensure_ascii=False,separators=(',',':')),
                                                  encoding='utf-8')
        failed = 0
        for path in sorted(CASES.glob('*.json')):
            record = json.loads(path.read_text(encoding='utf-8'))
            mismatch = verify(folder,{},None,record,timeout=a.timeout)
            failed += mismatch is not None
            print(path.stem,'step',record['case']['step'],record['case']['label'],
                  'exact' if mismatch is None else f'diverged {mismatch}',flush=True)
    sys.exit(1 if failed else 0)


if __name__=='__main__':
    main()
