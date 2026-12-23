from pathlib import Path
import json, sqlite3, collections
out = Path(__file__).resolve().parent/'data'
out.mkdir(exist_ok=True)
base = out.parents[2]/'data/ygo-tt-rogue'
def save(name,data):
    (out/name).write_text(json.dumps(data,ensure_ascii=False),encoding='utf8')
import sys
sys.path.insert(0,str(out.parents[1]))
from lumens_zh.paths import Game
game = Game().tree/'content/game'
decks = json.loads((game/'enemy_decks.json').read_text('utf-8-sig'))
save('decks.json',decks)
cards = {}
db = base/'BabelCDB'
for file in sorted(db.glob('*.cdb'),key=lambda x:x.name!='cards.cdb'):
    with sqlite3.connect(file.as_uri()+'?mode=ro',uri=True) as con:
        for row in con.execute('select id,alias,setcode,type,atk,def,level,race,attribute,category from datas'):
            cards.setdefault(row[0],row[1:])
save('cards.json',cards)
counts = collections.Counter()
with (base/'universe-map.json').open(encoding='utf-8-sig') as f, (out/'index.jsonl').open('w',encoding='utf8') as dest:
    header = json.loads(next(f))
    for line in f:
        u=json.loads(line)
        counts[u['status']]+=1
        if u['status'] in ('saved','lost'):
            print(json.dumps({k:u.get(k) for k in ('id','status','mode','difficulty','corruption','stageReached','stages')}),file=dest)
missing = sorted({i for d in decks for i in d['main']+d['extra']} - cards.keys())
stats=dict(runtime=game.parents[1].name,decks=len(decks),cards=len(cards),missing=missing,universes=counts,synced_at=header['synced_at'])
save('meta.json',stats)
print(stats)

def teams(obj):
    if isinstance(obj,dict):
        forsaken=obj.get('forsaken')
        if isinstance(forsaken,dict) and forsaken.get('team'):
            yield forsaken['team']
        for child in obj.values():
            yield from teams(child)
    if isinstance(obj,list):
        for child in obj:
            yield from teams(child)

players={}
for path in sorted((base/'saves').glob('*.json')):
    for team in teams(json.loads(path.read_text('utf-8-sig'))):
        snap=team['snapshot']
        for seat,player in enumerate(snap['players']):
            def zone(key):
                return [{k:c[k] for k in ('passcode','upgrades','upgrade_counts','upgrade_amounts') if k in c}
                        for c in player[key]]
            uid=team['universe_id']
            players[uid,seat]=dict(universe=uid,seat=seat,stage=snap['stage'],core=player.get('core_id'),
                                   main=zone('deck'),extra=zone('extra_deck'))
save('players.json',list(players.values()))
print([(d['universe'],len(d['main']),len(d['extra'])) for d in players.values()])
