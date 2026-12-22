"""Replay an audit record's responses and report the first board that differs."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from threading import Event, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel

BOARD = ('team','turn','phase','active','chain','sides')


def difference(a, b):
    for key in BOARD:
        if key=='sides':
            for i,(x,y) in enumerate(zip(a['sides'],b['sides'])):
                for zone in sorted(set(x)|set(y)):
                    if x.get(zone)!=y.get(zone):
                        return f'sides[{i}].{zone}'
        elif a.get(key)!=b.get(key):
            return key
    return None


def divergence(recorded, replayed, until):
    """First recorded step up to until whose pre-action board is not reproduced."""
    seen = {f['step']:f for f in replayed if f.get('step') is not None}
    for f in recorded:
        step = f.get('step')
        if step is None or step>until:
            continue
        other = seen.get(step)
        if other is None:
            return dict(step=step,field='missing',label=f.get('label'))
        field = difference(f,other)
        if field:
            return dict(step=step,field=field,label=f.get('label'))
    return None


def verify(folder, decks, old, record, until=None, timeout=300):
    """None if the recorded responses reproduce every recorded board."""
    responses = record['responses']
    if [s for s,_ in responses]!=list(range(len(responses))):
        raise ValueError('responses are not a contiguous step sequence')
    if not responses:
        return dict(step=0,field='missing',label=None)
    until = len(responses)-1 if until is None else until
    if not 0<=until<len(responses):
        raise ValueError('step outside recorded responses')
    g, manifest = record['spec'],record['manifest']
    # Spectator records name both seats and may carry YDK decks inline.
    versions = g.get('versions')
    if versions is None:
        versions = [old,old]
        versions[g['seat']] = 'plus'
    frames, error = [],None
    duel, expired = Duel(folder),Event()
    def expire():
        expired.set()
        duel.stop()
    timer = Timer(timeout,expire)
    timer.start()
    try:
        # Prefix steps never search, so a spectator record's game-default budget maps to any debug speed.
        duel.play([d if isinstance(d,dict) else decks[d] for d in g['decks']],versions,g['seed'],
                  manifest['lp'],manifest['speed'] or 'fast',
                  frames.append,prefix=[c for _,c in responses[:until+1]],fixed_work=manifest['max_jobs'],
                  replay=True,stop_after=until,log_tag='replay')
    except (RuntimeError,ValueError,OSError) as exc:
        error = str(exc)
    finally:
        timer.cancel()
    found = divergence(record['frames'],frames,until)
    if found is None and (error or expired.is_set()):
        last = max((f['step'] for f in frames if f.get('step') is not None),default=-1)
        found = dict(step=last+1,field='error',label=None,error=error or 'timeout')
    return found


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('record',type=Path,help='audit JSON file')
    p.add_argument('--step',type=int,help='last step to replay; default is every recorded step')
    p.add_argument('--tamper',metavar='STEP=JSON',help='replace one recorded response before replaying')
    p.add_argument('--timeout',type=int,default=300)
    a = p.parse_args()
    from arena.audit import environment
    record = json.loads(a.record.read_text(encoding='utf-8'))
    if a.tamper:
        step,value = a.tamper.split('=',1)
        record['responses'][int(step)][1] = json.loads(value)
    with tempfile.TemporaryDirectory(prefix='lumens-replay-') as tmp:
        folder = Path(tmp)
        decks,old = environment(record['manifest'],folder)
        found = verify(folder,decks,old,record,a.step,a.timeout)
    print(json.dumps(found or dict(exact=True),ensure_ascii=False))
    sys.exit(1 if found else 0)


if __name__=='__main__':
    main()
