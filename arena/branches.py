"""Compare actions and reference routes on one recorded deal through the current turn."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from threading import Event, Timer
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, prepare
from arena.replay import divergence


def plan(record, step, indices):
    responses = record['responses']
    if not 0 <= step < len(responses) or [s for s,_ in responses[:step+1]] != list(range(step+1)):
        raise ValueError('missing or non-contiguous prefix')
    root = next((f for f in record['frames'] if f.get('step') == step), None)
    if not root or not root.get('options'):
        raise ValueError('choose a recorded prompt with selectable options')
    options = root['options']
    if indices is None:
        return root, [None]
    if options.count(root['label']) != 1:
        raise ValueError('ambiguous recorded choice')
    original = options.index(root['label'])
    choices = list(dict.fromkeys([original, *(indices or range(len(options)))]))
    if len(choices) < 2 or any(not 0 <= i < len(options) for i in choices):
        raise ValueError('need at least one distinct legal alternative')
    return root, choices


def resources(side):
    return dict(lp=side['lp'], hand=len(side['hand']),
                monsters=sum(bool(c) for c in side['monsters']),
                backrow=sum(bool(c) for c in side['spells']) + bool(side['field']))


def cancellation(trace):
    root = trace[0]
    cancelled = None
    for action in trace[1:]:
        if action['turn'] != root['turn']:
            break
        if action['team'] != root['team']:
            continue
        if action['kind'] == root['kind']:
            if cancelled is not None:
                return dict(step=cancelled, next_choice=action['label'])
            break
        if action['label'] == 'Cancel':
            cancelled = action['step']
    return None


def run(folder, record, root, index, original, jobs, timeout, route=()):
    spec = record['spec']
    step, team = root['step'], root['team']
    turns = 1
    branch = dict(index=index, options=root['options'], team=team, transitions=turns, route=route)
    frames, responses = [], []
    duel, expired = Duel(folder), Event()

    def expire():
        expired.set()
        duel.stop()

    timer = Timer(timeout, expire)
    timer.start()
    try:
        result = duel.play(spec['decks'], spec['versions'], spec['seed'], record['manifest']['lp'],
                           'normal', frames.append, fixed_work=jobs, replay=True, branch=branch,
                           prefix=[c for _,c in record['responses'][:step]],
                           record=lambda s,c: responses.append([s,c]))
    finally:
        timer.cancel()
    if expired.is_set() or not result:
        raise ValueError('branch timed out')
    mismatch = divergence(record['frames'], frames, step)
    if mismatch:
        raise ValueError(f'prefix diverged: {mismatch}')
    trace = [f for f in frames if f.get('step') is not None and f['step'] >= step]
    if not trace or trace[0]['step'] != step or trace[0]['kind'] != root['kind']:
        raise ValueError('branch action not reached')
    if (trace[0]['source'] == 'forced') != (index is not None or bool(route)):
        raise ValueError('wrong branch mode')
    if route and sum(f.get('source')=='forced' for f in trace if f['team']==team)!=len(route):
        raise ValueError('reference route did not finish within this turn')
    if index is not None and (responses[step] == record['responses'][step]) != original:
        raise ValueError('unexpected encoded action')
    end = frames[-1]
    winner = result['winner']
    if winner == 3 and end['turn'] != root['turn'] + turns:
        raise ValueError('incomplete horizon')
    return dict(outcome={team:'win',1-team:'loss',2:'draw',3:'open'}[winner],
                cancellation=cancellation(trace), turn=end['turn'], us=resources(end['sides'][team]),
                them=resources(end['sides'][1-team]), responses=responses[step:],
                label=trace[0]['label'], original=responses[step] == record['responses'][step],
                actions=[{k:f.get(k) for k in ('step','team','label','source','scores','continuation',
                                               'kind','options','traces')} for f in trace])


def verdict(rows):
    if len(rows) < 2 or any('error' in r for r in rows):
        return 'incomplete'
    if rows[0]['outcome'] == 'loss' and any(r['outcome'] in ('win','open','draw') for r in rows[1:]):
        return 'loss_avoided_within_horizon'
    if rows[0]['outcome'] != 'win' and any(r['outcome'] == 'win' for r in rows[1:]):
        return 'alternative_win_on_this_deal'
    return 'inconclusive'


def first_choice_difference(rows, team):
    if len(rows)!=2:
        return None
    moves=[[a for a in r.get('actions',()) if a['team']==team] for r in rows]
    for natural, reference in zip(*moves):
        if natural['label']!=reference['label'] or natural['options']!=reference['options']:
            scored=[value for label,value in natural.get('scores',()) if label==reference['label']]
            return dict(step=natural['step'], natural=natural['label'], reference=reference['label'],
                        comparable_menu=natural['options']==reference['options'],
                        reference_scores=scored)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path)
    parser.add_argument('--step', type=int)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--options', nargs='+', type=int, default=[])
    mode.add_argument('--natural', action='store_true', help='search the root instead of forcing an option')
    mode.add_argument('--route', type=Path, help='compare natural search to a JSON list of own menu choices')
    parser.add_argument('--jobs', type=int, default=12)
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--detail', action='store_true')
    args = parser.parse_args()
    record = json.loads(args.case.read_text(encoding='utf-8'))
    step = args.step if args.step is not None else record['case']['step']
    if args.jobs < 1 or args.timeout < 1 or any(v not in ('plus','original') for v in record['spec']['versions']):
        parser.error('use positive limits and inline plus/original cases')
    route = ()
    if args.route:
        route = json.loads(args.route.read_text(encoding='utf-8'))
        if not isinstance(route,list) or not route or any(
                not isinstance(move,dict) or not isinstance(move.get('options'),list)
                or type(move.get('index')) is not int or not 0<=move['index']<len(move['options'])
                for move in route):
            parser.error('route must contain ordered objects with options and a valid index')
    root, choices = plan(record, step, None if args.natural or route else args.options)
    rows = []
    with tempfile.TemporaryDirectory(prefix='lumens-branches-') as tmp:
        folder = Path(tmp)
        prepare(folder)
        cases=[(None,()),(None,route)] if route else [(index,()) for index in choices]
        for index,forced in cases:
            start = monotonic()
            row = dict(index=index, original=not rows if route else index==choices[0])
            if route:
                row['line']='reference' if forced else 'natural'
            try:
                row.update(run(folder, record, root, index, row['original'], args.jobs, args.timeout,forced))
            except (ValueError, RuntimeError, OSError) as exc:
                row['error'] = str(exc)
            row['seconds'] = round(monotonic()-start, 2)
            rows.append(row)
            shown=row if args.detail else {k:v for k,v in row.items() if k not in ('actions','responses')}
            print(json.dumps(shown, ensure_ascii=False), flush=True)
    status = 'observed' if args.natural and 'error' not in rows[0] else verdict(rows)
    summary=dict(step=step,seed=record['spec']['seed'],jobs=args.jobs,verdict=status)
    if route:
        summary['first_difference']=first_choice_difference(rows,root['team'])
    print(json.dumps(summary,ensure_ascii=False))
    return int(status == 'incomplete')


if __name__ == '__main__':
    sys.exit(main())
