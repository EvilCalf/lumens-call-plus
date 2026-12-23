"""Serial policy versions with isolated, parallel self-play processes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('--workers',type=int,default=4)
parser.add_argument('--games',type=int,default=16,help='attempts per worker per round')
parser.add_argument('--rounds',type=int,default=1)
parser.add_argument('--policy',type=Path)
parser.add_argument('--cuda',action='store_true')
parser.add_argument('--pool',default='all',choices=['all','basic','saved','lost','enemy'])
args=parser.parse_args()
if min(args.rounds,args.games,args.workers)<1 or args.games*args.workers>1000000:
    parser.error('Invalid batch size')
policy=args.policy.resolve() if args.policy else None
for _ in range(args.rounds):
    v=json.loads(policy.read_text(encoding='utf8'))['version'] if policy else 0
    target=ROOT/f'policy-{v+1}.json'
    if target.exists() or any((ROOT/'data').glob(f'v{v}-*.json')):
        raise SystemExit(f'Existing round {v}. Check data and model before resuming.')
    params=['--policy',str(policy)] if policy else []
    def worker(index):
        cmd=[sys.executable,'native_play.py','--pool',args.pool,'--games',str(args.games),
             '--start',str(index*args.games),*params]
        subprocess.run(cmd,cwd=ROOT,check=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(worker,range(args.workers)))
    subprocess.run([sys.executable,'update.py',*params,*(['--cuda'] if args.cuda else [])],
                   cwd=ROOT,check=True)
    policy=target
    print('Model',target,flush=True)
