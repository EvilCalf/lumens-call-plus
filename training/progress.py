from pathlib import Path
import sqlite3,json
base=Path(__file__).resolve().parent/'data'
with sqlite3.connect((base/'teams.sqlite').as_uri()+'?mode=ro',uri=True) as db:
    print('status, checked, with decks, decks')
    for row in db.execute('select status,count(*),sum(n>0),sum(n) from teams group by status'):
        print(*row)
    print('404',db.execute('select count(*) from missing').fetchone()[0])
    tmp=base/'online.tmp'
    with tmp.open('w',encoding='utf8') as f:
        for payload, in db.execute('select payload from teams where n>0 order by id'):
            for p in json.loads(payload):
                assert all(isinstance(c['passcode'],int) for c in p['main']+p['extra'])
                print(json.dumps(p),file=f)
    tmp.replace(base/'online.jsonl')
