"""Compare baseline and working AI on common opening prompts, without installing either."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, prepare, ai
from arena.server import Arena


def compare(folder, revision, fixed_work, tactics=False):
    prepare(folder)
    sources = {name: subprocess.check_output(
        ['git', 'show', f'{revision}:ai/{name}'], cwd=ai.ROOT)
        for name in ('build.py', 'hybrid.py', 'strategy.py')}
    original = (folder/'original.bin').read_bytes()
    baseline=ai.build(original,sources=sources,expected=None)
    fingerprint=ai.fingerprint(baseline)
    print('baseline',revision,ai.VERSIONS.get(fingerprint,fingerprint),flush=True)
    (folder/'baseline.bin').write_bytes(baseline)
    arena = Arena(folder)
    decks = [arena.deck(key) for key in (('red_eyes_beatdown','dragonmaid') if tactics
                                       else ('super_quantum','blue_eyes'))]
    last_turn = 4 if tactics else 1
    prefix = []
    previous = {}
    for version in ('baseline', 'plus'):
        duel = Duel(folder)

        def frame(f):
            if f['turn'] > last_turn:
                duel.stop()
                return
            if not tactics and f['team'] != 0:
                return
            step = f['step']
            chosen = f['label']
            extra = f['sides'][f['team']]['extra']
            high = sorted(f['scores'], key=lambda x: -x[1])[:3]
            print(version, step, f"T{f['turn']}/{f['team']}", 'extra', extra, f['source'], chosen,
                  'jobs', sum(done for _,done in f['batches']), high, flush=True)
            if version == 'baseline':
                previous[step] = f['choice']
            elif previous.get(step) != f['choice']:
                print('  differs on the same engine prefix', flush=True)
            if chosen == 'End the turn' and f['turn']==last_turn and version == 'baseline':
                duel.stop()
            elif version == 'plus' and step >= len(prefix)-1:
                duel.stop()

        def record(step, choice):
            if version == 'baseline':
                assert step == len(prefix)
                prefix.append(choice)

        timed_out = Event()

        def expire():
            timed_out.set()
            duel.stop()

        watchdog=Timer(150 if not tactics else 300,expire)
        watchdog.start()
        try:
            duel.play(decks, [version, version if tactics else 'original'], 42, 8000 if tactics else 4000,
                      'normal', frame, prefix=prefix if version=='plus' else (), fixed_work=fixed_work,
                      record=record)
        finally:
            watchdog.cancel()
        if timed_out.is_set():
            raise TimeoutError(f'{version}: comparison did not finish')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--revision', default='c759a50')
    parser.add_argument('--wall-clock', action='store_true')
    parser.add_argument('--max-jobs', type=int, default=48)
    parser.add_argument('--tactics', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='lumens-compare-') as work:
        if args.max_jobs < 1:
            parser.error('--max-jobs must be positive')
        compare(Path(work), args.revision, 0 if args.wall_clock else args.max_jobs, args.tactics)
