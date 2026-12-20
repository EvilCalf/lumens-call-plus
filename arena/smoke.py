"""Run from repo root with python/python.exe -X utf8 arena/smoke.py."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen, Request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from arena.server import serve


def check(server,quant=False):
    origin = 'http://'+server.host
    base = origin + server.prefix
    def api(path,body=None):
        req = Request(base+path, data=json.dumps(body).encode() if body is not None else None,
                      headers={'Content-Type':'application/json','Origin':origin})
        with urlopen(req,timeout=10) as response:
            return json.load(response)

    decks = {x[0] for x in api('catalog')}
    assert {'blue_eyes','red_eyes_beatdown'} <= decks
    api('start',dict(decks=['super_quantum' if quant else 'red_eyes_beatdown','blue_eyes'],
                     versions=['plus','original'],lp=4000,seed=42,speed='normal' if quant else 'fast',count=1))
    end = time.monotonic()+(480 if quant else 240)
    frames = []
    while time.monotonic()<end:
        state = api(f'poll?game=0&from={len(frames)}')
        frames.extend(state['frames'])
        if quant and frames and (frames[-1]['turn']>1 or frames[-1]['label']=='End the turn'):
            api('stop',{})
            opening=[f for f in frames if f['turn']==1 and f['team']==0]
            times=[f['ms'] for f in opening]
            side=opening[-1]['sides'][0]
            print('Steps, mean ms, peak ms:',len(times),sum(times)/len(times),max(times))
            print('Board:',[c[1] for c in side['monsters']+side['spells']+[side['field']] if c])
            assert max(times)<10000
            assert any(f['forks'] for f in opening)
            assert any(len(f['replies'])==2 and f['replies'][1] for f in opening)
            assert side['extra']<opening[0]['sides'][0]['extra']
            return
        if not state['running'] and not state['frames']:
            break
        time.sleep(.25)
    assert state['message']=='模拟完成',state['message']
    game = state['games'][0]
    assert frames[-1]['team']==-1 and len(frames)==game['length']
    for i in (0,1):
        assert game['searched'][i] and any(f['team']==i and f['scores'] for f in frames)
    assert all(len(f['sides'])==2 for f in frames)
    assert any(any(s['monsters']) for f in frames for s in f['sides'])
    print(game)


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as folder:
        with serve(Path(folder)) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                check(server,'--quant' in sys.argv)
            finally:
                server.arena.stop()
                server.shutdown()
                while server.arena.running:
                    time.sleep(.1)
