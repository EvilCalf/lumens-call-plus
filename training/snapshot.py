"""Export card numbers only. Never include account, player or universe identifiers."""
import json, sqlite3, gzip, random
from pathlib import Path

root=Path(__file__).resolve().parent
data=root/'data'
cards=json.loads((data/'cards.json').read_text(encoding='utf8'))
decks={}
seen=set()
def add(group,main,extra):
    key=(tuple(sorted(main)),tuple(sorted(extra)))
    if not main or key in seen or any(str(i) not in cards for i in main+extra):
        return
    seen.add(key)
    decks.setdefault(group,[]).append(key)

for d in json.loads((data/'decks.json').read_text(encoding='utf8')):
    add('enemy',d['main'],d['extra'])
with sqlite3.connect((data/'teams.sqlite').as_uri()+'?mode=ro',uri=True) as db:
    for status,payload in db.execute('SELECT status,payload FROM teams WHERE n>0 ORDER BY id'):
        for d in json.loads(payload):
            add(status,*([c['passcode'] for c in d[z]] for z in ('main','extra')))
# A normal monster pool allows an engine smoke test without any effect prompts.
pool=[int(k) for k,v in cards.items() if v[2]==17 and 1<=v[5]<=4 and 1200<=v[3]<=2000]
rng=random.Random(17)
for _ in range(4):
    add('basic',rng.sample(pool,40),[])
print({k:len(v) for k,v in decks.items()})
for name,obj in [('decks',decks),('cards',cards)]:
    raw=json.dumps(obj,separators=(',',':')).encode()
    (root/(name+'.json.gz')).write_bytes(gzip.compress(raw,mtime=0))
