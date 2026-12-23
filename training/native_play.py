"""Standalone API 11 self-play. Unsupported prompts invalidate the whole episode."""
import hashlib
import argparse, json, random, struct, math
from pathlib import Path
from collections import Counter
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from sum_prompt import choose_sum
from core import Core, ROOT, load

class Skip(Exception):
    pass

def u32(m,i):
    return struct.unpack_from('<I',m,i)[0]

def idle(m):
    pos=2
    menu=[]
    for t,(kind,width) in enumerate(zip(('summon','spsummon','reposition','mset','sset','activate'),
                                         (10,10,7,10,10,19))):
        count=u32(m,pos)
        pos+=4
        for i in range(count):
            menu.append((kind,u32(m,pos),i*65536+t))
            pos+=width
    if len(m)!=pos+3:
        raise Skip('idle layout')
    if m[pos]: menu.append(('to_battle',0,6))
    if m[pos+1]: menu.append(('end_turn',0,7))
    return menu

def announce_card(m,cards):
    ops=struct.unpack_from(f'<{m[2]}Q',m,3)
    for code,card in cards.items():
        if card.alias or card.type&0x4000:
            continue
        stack=[]
        for op in ops:
            if op<0x4000000000000000:
                stack.append(op)
            elif op==0x4000010000000000:
                stack.append(code==stack.pop())
            elif op==0x4000010100000000:
                group=stack.pop()
                stack.append(any(card.sets[j] and (card.sets[j]&4095)==(group&4095)
                                 and (card.sets[j]&group&0xf000)==(group&0xf000)
                                 for j in range(4)))
            elif op==0x4000010300000000:
                stack.append(bool(card.race & stack.pop()))
            elif op==0x4000010400000000:
                stack.append(bool(card.attribute & stack.pop()))
            elif op==0x4000010200000000:
                stack.append(bool(card.type & stack.pop()))
            elif op==0x4000000500000000:
                stack.append(bool(stack.pop() | stack.pop()))
            elif op==0x4000000400000000:
                stack.append(bool(stack.pop() & stack.pop()))
            elif op==0x4000000700000000:
                stack.append(not stack.pop())
            else:
                raise Skip('unsupported card constraint')
        if len(stack)==1 and stack[0]:
            return code
    raise Skip('no allowed card')

def fallback(m,cards):
    t=m[0]
    if t==142:
        return announce_card(m,cards)
    if t in (140,141):
        allowed=int.from_bytes(m[3:],'little')
        result=0
        for _ in range(m[2]):
            result|=allowed & -allowed
            allowed&=allowed-1
        return result.to_bytes(8 if t==140 else 4,'little')
    if t==23:
        try:
            return choose_sum(m)
        except ValueError as error:
            raise Skip(str(error)) from error
    if t==10:
        pos=6+19*u32(m,2)
        if u32(m,pos): return 1
        if m[-2]: return 2
        if m[-1]: return 3
        return 0
    if t in (12,13,14,143): return 0
    if t==132: return 1
    if t==16: return 0 if m[3] else -1
    if t in (18,24):
        places=[]
        mask=u32(m,3)
        for bit in range(32):
            if not (mask>>bit)&1:
                places.extend([m[1]^(bit//16),4 if bit%16<8 else 8,bit%8])
        if len(places)<3*m[2]: raise Skip('zones')
        return bytes(places[:3*m[2]])
    if t==19: return m[6]&-m[6]
    if t in (15,20):
        n=min(u32(m,3),u32(m,11))
        return struct.pack('<II',2,n)+bytes(range(n))
    if t==26:
        if m[2] or (m[3] and not u32(m,12)): return -1
        return struct.pack('<II',1,0)
    if t in (21,25): return bytes([255])
    raise Skip(f'prompt {t}')

def duel(c,pair,seed,lp,policy):
    rng=random.Random(seed+123)
    steps=[]
    life=[lp,lp]
    turn=0
    phase=''
    c.start(seed,pair,lp)
    for _ in range(6000):
        status=c.DuelProcess(c.ptr)
        if c.errors: raise Skip(c.errors[0][:70])
        msg=None
        for m in c.messages():
            t=m[0]
            if t==1: raise Skip('invalid response')
            if t==5: return m[1],steps
            if t==40: turn+=1
            if t==41: phase='main1' if m[1]==4 else 'main2'
            if t in (91,92,94,100):
                n=u32(m,2)
                life[m[1]]=n if t==94 else life[m[1]]+(n if t==92 else -n)
            msg=m
        if status==2: continue
        if status==0 or not msg: raise Skip('no outcome')
        if msg[0]!=11:
            c.respond(fallback(msg,c.cards))
            continue
        seat=msg[1]
        menu=idle(msg)
        if not menu: raise Skip('empty menu')
        count=c.DuelQueryCount
        ctx=[phase,min(turn,5),count(c.ptr,seat,2),count(c.ptr,seat,4),
             count(c.ptr,1-seat,4),life[seat]<life[1-seat]]
        features=[[k,f'{k}@{code}']+[f'{k}/{i}/{v}' for i,v in enumerate(ctx)]
                  for k,code,_ in menu]
        logits=[sum(policy['weights'].get(k,0.) for k in row) for row in features]
        peak=max(logits)
        idx=rng.choices(range(len(menu)),[math.exp(x-peak) for x in logits])[0]
        if len(menu)>1:
            steps.append(dict(team=seat,features=features,index=idx))
        c.respond(menu[idx][2])
    raise Skip('step limit')

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--pool',choices=['basic','enemy','saved','lost','all'],default='all')
    parser.add_argument('--games',type=int,default=8)
    parser.add_argument('--start',type=int,default=0)
    parser.add_argument('--policy',type=Path)
    parser.add_argument('--lp',type=int,default=8000)
    parser.add_argument('--check',action='store_true')
    args=parser.parse_args()
    policy=json.loads(args.policy.read_text('utf8')) if args.policy else dict(version=0,weights={})
    v=policy['version']
    fingerprint=hashlib.sha256(json.dumps(policy,sort_keys=True).encode()).hexdigest()
    decks=load('decks')
    pool=[(f'{k}-{i}',d) for k,group in decks.items() for i,d in enumerate(group)
          if (k!='basic' if args.pool=='all' else k==args.pool)]
    c=Core()
    out=ROOT/'data'
    out.mkdir(exist_ok=True)
    stats=Counter()
    for n in range(args.start,args.start+args.games):
        seed=10000000+v*1000000+n//2
        pair=random.Random(seed).sample(pool,2)[::1 if n%2==0 else -1]
        path=out/f'v{v}-native-{args.pool}-{n}.json'
        if not args.check and path.exists(): raise FileExistsError(path)
        c.ptr=None
        try:
            winner,steps=duel(c,[d for _,d in pair],seed,args.lp,policy)
            if not steps or winner not in (0,1,2): raise Skip('incomplete')
            if args.check:
                stats['complete']+=1
                continue
            ep=dict(policy_hash=fingerprint,version=v,seed=seed,pair=[k for k,_ in pair],winner=winner,steps=steps,lp=args.lp)
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps(ep),encoding='utf8')
            tmp.replace(path)
            stats['complete']+=1
        except Skip as error:
            stats[str(error)]+=1
        finally:
            if c.ptr: c.DestroyDuel(c.ptr)
    print(stats)
    if not stats['complete']: raise SystemExit(1)

if __name__=='__main__':
    main()
