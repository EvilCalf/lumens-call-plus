"""Short, same-prefix search benchmark for the spectator path."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys
import tempfile
from threading import Event, Timer
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, prepare
from lumens_zh.paths import Game


def summarize(frames):
    ns, counts, errors = Counter(), Counter(), Counter()
    error_ns = Counter()
    searched = [f for f in frames if f['batches']]
    first, warm = {}, []
    for f in searched:
        if f['team'] in first:
            warm.append(f)
        else:
            first[f['team']] = f['ms']
    for f in frames:
        ns.update(f['profile']['ns'])
        counts.update(f['profile']['counts'])
        errors.update(f['profile'].get('errors', {}))
        error_ns.update(f['profile'].get('error_ns', {}))
    def p95(frames):
        values = sorted(f['ms'] for f in frames)
        return values[math.ceil(len(values)*.95)-1] if values else None
    total = sum(ns.values())
    trace = sum(f['profile'].get('trace_ns',0) for f in frames)
    def throughput(part):
        elapsed = sum(sum(f['profile']['ns'].values()) for f in part)
        done = sum(f['profile']['counts'].get('complete',0) for f in part)
        return round(done*1e9/elapsed,2) if elapsed else None
    return dict(decisions=len(frames), searched=len(searched), first_search_ms=first,
                p95_ms=p95(searched), warm_p95_ms=p95(warm), attempted=sum(
                    counts[k] for k in ('complete','partial','error')), counts=dict(counts),
                complete_per_search_s=throughput(searched), warm_complete_per_search_s=throughput(warm),
                search_seconds=round(total/1e9,3), errors=dict(errors.most_common()),
                trace_inclusive_seconds=round(trace/1e9,4),
                error_seconds={k:round(v/1e9,4) for k,v in error_ns.most_common()},
                exclusive_pct={k:round(v*100/total,2) for k,v in ns.most_common()} if total else {})


def run(folder,args):
    entries = json.loads((Game().tree/'content/game/enemy_decks.json').read_text(encoding='utf-8-sig'))
    catalog = {d['id']:{k:d[k] for k in ('main','extra')} for d in entries}
    matches = [args.decks,*args.match]
    for match in matches:
        if unknown := set(match)-catalog.keys():
            raise ValueError(f'unknown built-in decks: {sorted(unknown)}')
    start = time.perf_counter()
    prepare(folder)
    print(json.dumps(dict(prepare_seconds=round(time.perf_counter()-start,3),
                          matches=matches,seed=args.seed,speed=args.speed),ensure_ascii=False),flush=True)

    def measure(match, index, label, cap, frozen, reference):
        decks = [catalog[d] for d in match]
        duel, expired = Duel(folder),Event()
        frames = []
        def frame(f):
            if f['team']<0:
                return
            frames.append(f)
            if label=='fixed_jobs':
                reference[f['step']] = f
                if len(frames)>=args.decisions:
                    duel.stop()
            elif f['step']>=len(frozen)-1:
                duel.stop()
        def record(step,choice):
            if label=='fixed_jobs':
                assert step==len(frozen)
                frozen.append(choice)
        def expire():
            expired.set()
            duel.stop()
        timer = Timer(args.timeout,expire)
        timer.start()
        started = time.perf_counter()
        try:
            duel.play(decks,['plus','plus'],args.seed,4000,args.speed,frame,
                      prefix=() if label=='fixed_jobs' else tuple(frozen),fixed_work=cap,
                      record=record,metrics_only=True,profile='core_detail' if args.core_detail else True,
                      log_tag=f'{label}-{index}-')
        except (OSError,RuntimeError) as exc:
            if expired.is_set():
                raise TimeoutError(f'{label}: {match}') from exc
            raise
        finally:
            timer.cancel()
        if expired.is_set():
            raise TimeoutError(label)
        stats = summarize(frames)
        if len(frames)!=args.decisions or not stats['attempted']:
            raise RuntimeError(f'{label}: incomplete sample ({len(frames)} prompts, {stats["attempted"]} simulations)')
        if label!='fixed_jobs':
            shared=[f for f in frames if f['step'] in reference]
            fields = ('choice','scores','batches','source')
            differences = {k:sum(f[k]!=reference[f['step']][k] for f in shared) for k in fields}
            stats.update(shared_prompts=len(shared),differences=differences)
        stats.update(mode=label,job_cap=cap,decks=match,
                     core_detail=args.core_detail,wall_seconds=round(time.perf_counter()-started,3))
        return stats

    for index,match in enumerate(matches):
        frozen, reference = [], {}
        for label,cap in (('fixed_jobs',args.jobs),('wall_clock',0)):
            stats = measure(match,index,label,cap,frozen,reference)
            print(json.dumps(stats,ensure_ascii=False,indent=None if args.compact else 2),flush=True)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--decks',nargs=2,default=['red_eyes_beatdown','blue_eyes'])
    p.add_argument('--match',nargs=2,action='append',default=[],help='add a deck matchup to the same benchmark')
    p.add_argument('--compact',action='store_true',help='emit one JSON line per result')
    p.add_argument('--core-detail',action='store_true',help='profile native setup and inclusive prefix replay time')
    p.add_argument('--speed',choices=('fast','normal'),default='fast')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--decisions',type=int,default=16)
    p.add_argument('--jobs',type=int,default=12)
    p.add_argument('--timeout',type=int,default=90)
    args = p.parse_args()
    if min(args.jobs,args.decisions,args.timeout)<1:
        p.error('expected positive jobs, decisions and timeout')
    workspace = tempfile.TemporaryDirectory(prefix='lumens-perf-')
    try:
        run(Path(workspace.name),args)
    finally:
        # Windows can briefly retain a child log handle after process exit.
        for attempt in range(4):
            try:
                workspace.cleanup()
                break
            except PermissionError as exc:
                if getattr(exc,'winerror',None) not in (5,32) or attempt==3:
                    raise
                time.sleep(.1*(attempt+1))
