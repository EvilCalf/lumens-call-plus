"""Probe the real Rust shortlist and Python fallback without installing the Mod."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from threading import Event, Timer

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.engine import Duel, INTERNAL, prepare
from arena.server import Arena
from lumens_zh import lua_traits
from lumens_zh.paths import Game, ROOT


def check(folder, pool_only=False, workers=None):
    prepare(folder)
    arena=Arena(folder)
    decks=[arena.deck(key) for key in ('super_quantum','blue_eyes')]
    if pool_only:
        check_production(folder,decks,workers)
        return
    prefix=[]
    for mode in ('native','off','empty'):
        duel=Duel(folder)
        expired=Event()
        sample=None

        def frame(f):
            nonlocal sample
            if f['team']!=0 or (not f['native']['calls'] if mode=='native' else f['step']!=len(prefix)-1):
                return
            sample=dict(mode=mode,**{k:f[k] for k in ('step','label','source','native','legal','ms','batches')})
            duel.stop()

        def stop():
            expired.set()
            duel.stop()

        timer=Timer(100,stop)
        timer.start()
        try:
            duel.play(decks,['plus','original'],42,4000,'normal',frame,
                      prefix=() if mode=='native' else tuple(prefix),
                      record=(lambda _, choice:prefix.append(choice)) if mode=='native' else None,
                      log_tag=mode,probe=mode)
        finally:
            timer.cancel()
        if expired.is_set() or sample is None:
            raise RuntimeError(f'{mode}: no eligible prompt before timeout or duel end')
        print(json.dumps(sample,ensure_ascii=False),flush=True)
        assert sample['legal'] and sum(done for _,done in sample['batches']), sample
        if mode=='native':
            assert sample['native']['usable'], sample
        elif mode=='off':
            assert not sample['native']['calls'], sample
        else:
            assert sample['native']['calls'] and not sample['native']['outputs'], sample


def check_production(folder,decks,workers=None):
    game=Game()
    mirror=folder/'_internal'
    shutil.copytree(INTERNAL,mirror,ignore=shutil.ignore_patterns(lua_traits.NAME))
    shutil.copy2(folder/lua_traits.NAME,mirror/lua_traits.NAME)
    exe=folder/'ygo-host.exe'
    (folder/'plus.bin').rename(exe)
    env=os.environ.copy()
    for name in ('YGO_INPROCESS','YGO_UPDATE_DIR','YGO_NATIVE'):
        env.pop(name,None)
    env.update(YGO_ROOT=str(game.runtime),YGO_CARD_DB_DIR=str(game.card_db_dir),
               OCGCORE_LIB=str(mirror/'ygo_res/vendor/build/ocgcore.dll'),
               YGO_NATIVE_SIM='1',YGO_NATIVE_SIM_LOG='1',LOCALAPPDATA=str(folder))
    config=dict(runtime=env['YGO_ROOT'],db=env['YGO_CARD_DB_DIR'],probe='pool',
                plus=True,seat='p1',lp=4000,decks=decks,seed=42,workers=workers)
    out=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                        '-File','boot.ps1',str(mirror)],cwd=ROOT/'arena',env=env,
                       input=f'{exe}\n{json.dumps(config)}\n'.encode(),stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE,timeout=70+45*len(workers or ()))
    if out.returncode:
        raise RuntimeError(out.stderr.decode('utf8',errors='replace'))
    samples=[json.loads(line[1:]) for line in out.stdout.splitlines() if line.startswith(b'@')]
    assert len(samples)==1 and samples[0]['mode']=='production_pool', out.stdout
    print(json.dumps(samples[0],ensure_ascii=False),flush=True)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pool',action='store_true',help='use the production pipe workers in an isolated copy')
    parser.add_argument('--workers',type=int,nargs='+',choices=range(1,13),
                        help='compare pipe pool sizes sequentially with --pool')
    args=parser.parse_args()
    if args.workers and not args.pool:
        parser.error('--workers requires --pool')
    folder=tempfile.TemporaryDirectory(prefix='lumens-native-')
    try:
        check(Path(folder.name),args.pool,args.workers)
    finally:
        for attempt in range(4):
            try:
                folder.cleanup()
                break
            except PermissionError:
                if attempt==3:
                    raise
                time.sleep(.25)
