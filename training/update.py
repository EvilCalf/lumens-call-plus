"""One on-policy REINFORCE update per batch. CPU reference or PyTorch CUDA."""
import hashlib
import argparse,json,math
from collections import defaultdict
from pathlib import Path

def cpu(samples,w):
    grad=defaultdict(float)
    for rows,index,reward in samples:
        z=[sum(w.get(k,0.) for k in row) for row in rows]
        peak=max(z)
        p=[math.exp(v-peak) for v in z]
        total=sum(p)
        for i,row in enumerate(rows):
            for k in row:
                grad[k]+=reward*((i==index)-p[i]/total)
    return grad

def cuda(samples,w):
    import torch
    import torch.nn.functional as F
    keys=sorted({k for rows,_,_ in samples for row in rows for k in row})
    ids={k:i+1 for i,k in enumerate(keys)}
    params=torch.tensor([0.]+[w.get(k,0.) for k in keys],device='cuda',requires_grad=True)
    size=max(len(rows) for rows,_,_ in samples)
    width=len(samples[0][0][0])
    x=torch.tensor([[[ids[k] for k in row] for row in rows]+[[0]*width]*(size-len(rows))
                    for rows,_,_ in samples],device='cuda')
    logits=params[x].sum(-1).masked_fill(x[:,:,0]==0,-torch.inf)
    actions=torch.tensor([i for _,i,_ in samples],device='cuda')
    rewards=torch.tensor([r for _,_,r in samples],device='cuda')
    objective=-(F.cross_entropy(logits,actions,reduction='none')*rewards).sum()
    objective.backward()
    return dict(zip(keys,params.grad[1:].tolist()))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--policy',type=Path)
    parser.add_argument('--cuda',action='store_true')
    parser.add_argument('--lr',type=float,default=.01)
    args=parser.parse_args()
    policy=json.loads(args.policy.read_text('utf8')) if args.policy else dict(version=0,weights={})
    w=policy['weights']
    v=policy['version']
    fingerprint=hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest()
    samples=[]
    games=set()
    for path in sorted(Path('data').glob(f'v{v}-*.json')):
        ep=json.loads(path.read_text('utf8'))
        if ep.get('policy_hash',fingerprint)!=fingerprint:
            raise ValueError(f'Policy mismatch: {path}')
        key=(ep['seed'],tuple(ep['pair']))
        if ep['version']!=v or key in games or ep['winner'] not in (0,1,2):
            raise ValueError(path)
        games.add(key)
        for step in ep['steps']:
            reward=0 if ep['winner']==2 else (1 if ep['winner']==step['team'] else -1)
            samples.append((step['features'],step['index'],reward))
    if not samples:
        raise ValueError('No matching episodes')
    grad=(cuda if args.cuda else cpu)(samples,w)
    for k,g in grad.items():
        w[k]=w.get(k,0.)+args.lr*g/len(games)
    policy['version']+=1
    with open(f'policy-{v+1}.json','x',encoding='utf8') as f:
        json.dump(policy,f,allow_nan=False)
    print('games',len(games),'actions',len(samples),'max gradient',max(map(abs,grad.values())))
