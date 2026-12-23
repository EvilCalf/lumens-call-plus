"""Windows self-play worker. All decisions are made online."""
import hashlib
import argparse,json,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from arena.engine import Duel,prepare
from arena.decks import catalog
from lumens_zh.paths import Game

parser=argparse.ArgumentParser()
parser.add_argument('--games',type=int,default=2)
parser.add_argument('--start',type=int,default=0)
parser.add_argument('--policy',type=Path)
parser.add_argument('--players',action='store_true')
parser.add_argument('--lp',type=int,default=8000)
args=parser.parse_args()
policy=json.loads(args.policy.read_text('utf8')) if args.policy else dict(version=0,weights={})
fingerprint=hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest()
out=root/'training/data'
out.mkdir(exist_ok=True)
decks=catalog(Game())
ids=sorted(decks)
if args.players:
    for d in json.loads((out/'players.json').read_text('utf8')):
        key=f"player-{d['universe']}-{d['seat']}"
        decks[key]={zone:[c['passcode'] for c in d[zone]] for zone in ('main','extra')}
        decks[key]['name']=key
    ids=[k for k in decks if k.startswith('player-')]

with tempfile.TemporaryDirectory(dir=out) as tmp:
    folder=Path(tmp)
    prepare(folder)
    for n in range(args.start,args.start+args.games):
        seed=97000+policy['version']*100000+n//2
        path=out/f"v{policy['version']}-{n}.json"
        if path.exists():
            raise FileExistsError(path)
        i=(seed-97000)%len(ids)
        pair=[ids[i],ids[(i+17)%len(ids)]]
        if n%2:
            pair.reverse()
        steps=[]
        def frame(f):
            if 'rl' in f:
                steps.append(dict(team=f['team'],**f['rl']))
        result=Duel(folder).play([decks[k] for k in pair],['original']*2,seed,args.lp,'fast',frame,policy=policy)
        if result['winner']==3:
            print('Skipped decision limit',n,flush=True)
            continue
        if result['winner'] not in (0,1,2) or not steps:
            raise RuntimeError((result,len(steps)))
        episode=dict(policy_hash=fingerprint,version=policy['version'],seed=seed,lp=args.lp,pair=pair,winner=result['winner'],steps=steps)
        temp=folder/'episode'
        temp.write_text(json.dumps(episode),encoding='utf8')
        temp.replace(path)
        print(path.name,pair,result['winner'],len(steps),flush=True)
