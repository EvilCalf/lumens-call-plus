"""Run from repo root with python/python.exe -X utf8 arena/smoke.py."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen, Request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.decks import catalog
from arena.engine import Duel, prepare, prepare_workers
from arena.replay import verify
from arena.server import serve
from lumens_zh.paths import Game


def check_scripts(folder):
    decks = catalog(Game())
    prepare(folder)
    prepare_workers(folder)
    for pair in (('dark_world','labrynth'), ('ojama','final_countdown')):
        duel = Duel(folder)
        found, searched = {}, set()
        def frame(f):
            if f['team']>=0:
                bot = f['ai']
                own = pair[f['team']]
                tier = 'boss' if bot['version']=='plus' else decks[own]['tier']
                assert (bot['deck'],bot['profile'],bot['tier'],bot['script']) == (
                    own,own,tier,'ygo_ai.bots.decks.'+own), bot
                found[f['team']] = bot
                if any(done for _,done in f['batches']):
                    searched.add(f['team'])
                if len(searched)==2:
                    duel.stop()
        watchdog = threading.Timer(180,duel.stop)
        watchdog.start()
        try:
            duel.play([decks[d] for d in pair],['plus','original'],42,8000,None,frame,
                      production=True,log_tag=pair[0])
        finally:
            watchdog.cancel()
        assert len(found)==len(searched)==2, (pair,found,searched)
        print('Game profiles and deck scripts verified:',found,flush=True)


def check(server,quant=False,stop_early=False,require_native=False):
    origin = 'http://'+server.host
    base = origin + server.prefix
    def api(path,body=None):
        req = Request(base+path, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type':'application/json','Origin':origin})
        with urlopen(req,timeout=10) as response:
            return json.load(response)

    def stop(duel):
        api('stop',{})
        for _ in range(100):
            if not server.arena.running:
                break
            time.sleep(.1)
        assert not server.arena.running and server.arena.message=='已停止模拟'
        check_processes(duel)
        print(f'Stopped and reaped {duel.process_counts()[0]} processes')

    def check_processes(duel):
        assert duel and len(duel.processes)==2
        assert all(p.poll() is not None for p in duel.processes)
        total,active=duel.process_counts()
        assert total>2 and active==0, (total,active)

    decks = {x[0] for x in api('catalog')}
    assert {'blue_eyes','red_eyes_beatdown'} <= decks
    settings = dict(decks=['super_quantum' if quant else 'red_eyes_beatdown','blue_eyes'],
                    versions=['plus','original'],lp=4000,seed=42,count=1)
    if stop_early:
        try:
            api('start',dict(settings,speed='fast'))
        except HTTPError as exc:
            assert exc.code==400
        else:
            raise AssertionError('spectator accepted a search budget override')
    api('start',settings)
    end = time.monotonic()+(480 if quant else 240)
    frames = []
    duel = None
    while time.monotonic()<end:
        duel = server.arena.duel or duel
        state = api(f'poll?game=0&from={len(frames)}')
        frames.extend(state['frames'])
        if stop_early and duel and any(f.get('batches') for f in frames):
            stop(duel)
            # Reverse the seats on a second run and cancel after its own
            # worker starts, to exercise reuse of the isolated mirrors.
            api('start',dict(settings,versions=['original','plus']))
            limit=time.monotonic()+60
            while time.monotonic()<limit:
                other=server.arena.duel
                restarted=api('poll?game=0&from=0')
                if other and other is not duel and any(f.get('batches') for f in restarted['frames']):
                    assert all(f['ai']['version']==('original','plus')[f['team']]
                               for f in restarted['frames'] if f['team']>=0)
                    stop(other)
                    return
                time.sleep(.1)
            raise AssertionError('restarted duel did not launch production workers')
        if quant and frames and (frames[-1]['turn']>1 or frames[-1]['label']=='End the turn'):
            stop(duel)
            opening=[f for f in frames if f['turn']==1 and f['team']==0]
            assert opening, 'no first-turn decisions'
            times=[f['ms'] for f in opening]
            side=opening[-1]['sides'][0]
            print('Steps, mean ms, peak ms:',len(times),sum(times)/len(times),max(times))
            print('Board:',[c[1] for c in side['monsters']+side['spells']+[side['field']] if c])
            assert all(f['ai']['version']=='plus' and f['ai']['backend']=='PipeExecutor'
                       and f['legal'] for f in opening)
            native=[f['native'] for f in opening]
            assert all(0 <= n['usable'] <= n['outputs'] <= n['tasks'] for n in native), native
            assert any(f['batches'] for f in opening)
            usable=sum(n['usable'] for n in native)
            print('Rust calls:',sum(n['calls'] for n in native),'usable routes:',usable,
                  'extra deck used:',side['extra']<opening[0]['sides'][0]['extra'])
            if require_native:
                assert usable, 'no usable Rust route under the opening deadline'
            return
        if not state['running'] and not state['frames']:
            break
        time.sleep(.25)
    assert state['message']=='模拟完成',state['message']
    game = state['games'][0]
    assert not stop_early and not quant, 'requested opening check did not run'
    check_processes(duel)
    assert frames[-1]['team']==-1 and len(frames)==game['length']
    for i in (0,1):
        assert game['searched'][i] and any(f['team']==i and f['scores'] for f in frames)
        assert all(f['ai']['version']==settings['versions'][i] and
                   f['ai']['backend']=='PipeExecutor' and f['legal']
                   for f in frames if f['team']==i)
    assert [bot['deck'] for bot in game['bots']]==settings['decks']
    assert all(bot['profile']==bot['deck'] for bot in game['bots'])
    assert all(len(f['sides'])==2 for f in frames)
    assert any(f.get('source') and f.get('traces') for f in frames if f['team']==0)
    assert any(any(s['monsters']) for f in frames for s in f['sides'])
    with urlopen(Request(base+'export?game=0'),timeout=10) as response:
        record = json.load(response)
    mismatch = verify(server.arena.folder,{},None,record)
    assert mismatch is None, mismatch
    print(game,'exported replay exact')


if __name__=='__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--quant',action='store_true',help='report the timed Super Quant opening and Rust outputs')
    mode.add_argument('--stop',action='store_true',help='stop and restart after production workers launch')
    mode.add_argument('--scripts',action='store_true',help='verify built-in tiers and scripts in production matches')
    parser.add_argument('--require-native',action='store_true',
                        help='fail if the --quant opening has no usable Rust route')
    args = parser.parse_args()
    if args.require_native and not args.quant:
        parser.error('--require-native requires --quant')
    with tempfile.TemporaryDirectory() as folder:
        if args.scripts:
            check_scripts(Path(folder))
            sys.exit(0)
        with serve(Path(folder)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                check(server,args.quant,args.stop,args.require_native)
            finally:
                server.arena.stop()
                server.shutdown()
                while server.arena.running:
                    time.sleep(.1)
