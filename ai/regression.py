"""Standalone simulation tests. Run via ai/test.ps1 with the game Python runtime."""
import asyncio
import json
import sys
import time
import ygo_host.duel.simulator as m
from ygo_ai.search.simulator import TIER_BUDGETS, lua_index
from ygo_engine.config import DeckList,TeamConfig
import ygo_engine.paths as paths
manifest = json.loads((paths.Path(internal)/'ygo_res/manifest.json').read_text(encoding='utf8'))
paths.REPO_ROOT=(paths.Path('../data/ygo-tt-rogue/runtime')/manifest['resources_id']).resolve()
paths.cdb_dir=lambda:paths.Path('../data/ygo-tt-rogue/BabelCDB').resolve()
paths.library_path=lambda:paths.Path(internal)/'ygo_res/vendor/build/ocgcore.dll'
print(paths.library_path(),paths.cdb_paths()[:1]);sys.stdout.flush()
w=m._Worker()

db = lua_index()
assert m._catalog() is not None
saved = db.pop('84815190')
assert m._traits(84815190) == (0,)*10
db['84815190'] = saved
for code in (39890958, 23265594):
    assert str(code) in db
    assert m._traits(code, m.Location.MZONE)[1] == 0
    assert m._traits(code, m.Location.SZONE)[1] > 0
baronne = db['84815190']
assert any('TYPE_IGNITION' in r[13] and r[1] == 0 for r in baronne)
assert any('TYPE_QUICK_O' in r[13] and r[1] == 1200 for r in baronne)
assert '16006416' in db and m._traits(16006416)[0] == 0  # own turn only
assert m._traits(9349094)[0] == 1200  # opponent's turn
assert m._traits(3356494)[0] == round(630 * .85)  # opponent's Main Phase
assert m._traits(2061963)[0] == round(720 * .55)  # battle-only monster negate
assert m._traits(6547248)[0] == round(825 * .35)  # Standby Phase
assert m._traits(49139666)[0] == round(750 * .85)  # own Battle / opponent Main
assert m._traits(46772449)[0] == round(750 * 55 / 100)  # own Main / opponent Battle
assert m._traits(44095762)[0] == round(630 * .80)  # attack declaration
assert m._traits(48626373, m.Location.MZONE, 2)[0] == 0
assert m._traits(48626373, m.Location.MZONE, 3)[0] == 825
assert m._traits(48626373, m.Location.MZONE, 0)[8]
assert m._traits(14558127, m.Location.HAND)[0] > 0
assert m._traits(14558127, m.Location.MZONE)[0] == 0
assert m._traits(46986414) == (0,)*10
for beast, layer in m._named_material.items():
    wrong=m._traits(beast,m.Location.MZONE,1,overlay=(14558127,))
    right=m._traits(beast,m.Location.MZONE,1,overlay=(layer,))
    assert wrong[0]==0 and right[0]>0 and not right[8],(beast,wrong,right)

def game(player,enemy,key,lp=8000,first=1,extra=()):
    a=TeamConfig(duelists=(DeckList(main=(46986414,)*18+tuple(player)),),starting_lp=lp)
    b=TeamConfig(duelists=(DeckList(main=(46986414,)*18+tuple(enemy),extra=tuple(extra)),))
    config=m.DuelConfig(teams=(a,b),first_team=first,shuffle_decks=False)
    setup=m.SeatSetup(dict(p1='Human',ai='CPU'),(lp,lp),8000,solo='p1')
    return m.RolloutTask(key,config,setup,'ai',(),b'',m.RolloutPolicy(),0,playout=True)

# A low-ATK, high-DEF special summon must still find direct lethal.
t=game([], [89631139,20932152,89631139], 'bt',600,0)
for i in range(22):
    snap=w.snapshot(t)
    if not snap.pending:break
    p=snap.pending.prompt
    if p.player==1 and p.kind=="idle":break
    o=next(x for x in p.options if x.kind in ('to_end','pass'))
    t=m.replace(t,prefix=t.prefix+(p.encode(o.index),),key=t.key+'x')

o=w.rollout(t)
print(o.result.line,o.result.state.winner)
assert o.result.state.winner=='us'
nonlethal=m.replace(game([], [89631139,20932152,89631139], 'nonlethal',8000,0),prefix=t.prefix)
out=w.rollout(nonlethal)
assert not out.result.error and out.result.state.theirs.lp==7300
step=out.ours[0]
menu=out.result.state._menus[0]
import pickle
assert pickle.loads(pickle.dumps(out)).result.state._menus[0]==menu
strict=((tuple(step.option_ids),('unrelated display text',),menu),)
rerun=w.rollout(m.replace(nonlethal,first_ids=strict))
assert not rerun.result.error and rerun.ours[0].option_ids==step.option_ids
wrong=(*menu[:-1], tuple((i,k,d+1,v,p,c) for i,k,d,v,p,c in menu[-1]))
rerun=w.rollout(m.replace(nonlethal,first_ids=((*strict[0][:2],wrong),)))
assert rerun.result.error=='structured route mismatch'
from types import SimpleNamespace as NS
d=NS(attack=700,defense=1400)
op=m.PublicOpponent(0,lambda team,loc:[d] if team==0 else [])
opt=NS(card=NS(controller=0,location=m.Location.MZONE,sequence=0,position=m.Position.FACEUP_DEFENSE,code=20932152),value=0)
assert op._raise(opt) and not op._raise(opt)
print('raise ok')

# Present a cantrip and then a two-card draw to the same hand trap.
captured = []
original_pick = m._Rollout._pick
def record_chain(self, request):
    if request.kind == 'chain' and request.view.get('chain'):
        captured.append(request)
    return original_pick(self, request)

try:
    m._Rollout._pick = record_chain
    # The opponent opens. Both chains belong to that same turn.
    out = w.rollout(game([55144522, 70368879], [14558127], 'draw-bait', first=0))
finally:
    m._Rollout._pick = original_pick
assert not out.result.error and len(captured) == 2
ash = next(i for i, label in enumerate(out.result.line) if 'Ash Blossom' in label)
assert ash and "Don't activate" in out.result.line[ash-1]
print('Draw bait:', out.result.line)
agent = NS(bot=NS(held_back=lambda *args: set()))
for request, code, bias in zip(captured, (70368879, 55144522), (-240, 160)):
    link = request.view['chain'][-1]
    assert link['card']['code'] == code
    activate, skip = request.options
    assert m.response_value(request, activate, m._team) == bias
    options = [(activate.id,), (skip.id,)]
    for margin, wins in [(10, set()), (500, set()), (-500, set()), (10, {0})]:
        scores = {0:margin, 1:0}
        m._conserve(agent, request, options, scores, wins, [])
        assert scores[0] == margin + (0 if wins else bias)
    def sample(candidate, pressure, rollout=0):
        state = NS(winner=None, horizon_reached=True, _pressure=pressure)
        return NS(candidate=candidate, rollout=rollout, state=state)
    pair = [sample(0, 0), sample(1, 250 if bias < 0 else 0)]
    assert m.response_delta(pair, 0, 1, bias) == 0
    pair[1].state._scenario=('break',())
    assert m.response_delta(pair, 0, 1, bias) == bias
    pair[0].state._scenario=('break',())
    pair[1].error='incomplete'
    assert m.response_delta(pair, 0, 1, bias) == bias
    pair[1].error=None
    pair[1].rollout = 1
    assert m.response_delta(pair, 0, 1, bias) == bias
    ally = dict(request.view, viewer='p1', chain=[link,dict(link,controller='p2')])
    assert not m.response_value(NS(view=ally), activate, m._team)
    upgraded = dict(link, card=dict(link['card'], upgrades=['custom']))
    assert not m.response_value(NS(view=dict(request.view, chain=[upgraded])), activate, m._team)
    assert not m.response_value(request, NS(kind='activate',details={'code':5318639}), m._team)
assert lua_index.threats['32807846'] == 120
assert lua_index.threats['18144506'] == 160
assert '84815190' not in lua_index.threats

from types import SimpleNamespace as NS
def value(code, count=0, off=0, copies=1):
    c=NS(code=code,alias=0,position=5,status=off,overlay_codes=(1,)*count,counters=())
    obj=NS(team=1,_mode="build",_spent=set(),_zone=lambda team,z:[c]*copies if z==m.Location.MZONE else [])
    return m._potential(obj,1,m.SideState())
print([value(48626373,n) for n in (0,3)],value(84815190),value(84815190,off=1),value(89631139))
assert value(48626373,3)>value(48626373)
assert value(84815190)>value(84815190,off=1)==value(89631139)==0
assert value(84815190,copies=2)==value(84815190)
assert value(73542331,1)>value(73542331)==0

# A hypothetical 2000 ATK omni-negate should beat a 3000 ATK vanilla
# on a contested board. Damage near lethal must still matter.
def compare_board(mode, atk, bonus=0, lp=8000):
    field = m.SideState(lp=lp, monsters=[m.MonsterState(atk=atk)])
    rival = m.SideState(lp=8000, monsters=[m.MonsterState(atk=1000)])
    st = m.SimState(ours=field, theirs=rival, horizon_reached=True)
    object.__setattr__(st, '_tactics', bonus)
    return m._rank(NS(result=NS(state=st)), mode)


for mode in ('build','react'):
    profile=m.PROFILES[mode]
    vanilla = compare_board(mode, 3000)
    negate = compare_board(mode, 2000, 1200*profile[4])
    print(mode, '3000 vanilla vs 2000 negate', vanilla, negate)
    assert negate > vanilla
    near = [compare_board(mode, 1000, lp=n) for n in (1499,1500,1501)]
    assert near[0]<near[1]<near[2]
    if mode=='build':
        assert near[1] - near[0] == 1 and near[2] - near[1] < 1

for turn, player, health, mode in ((1,'ai',8000,'build'), (2,'p1',8000,'react'),
                                  (4,'ai',8000,'break'), (5,'ai',900,'break')):
    req = NS(turn=turn, view=dict(viewer='ai', turn_player=player, team_lp=[health,8000]))
    assert m.profile_for(req, True) == mode
assert m.profile_for(NS(turn=2,view={}),False) == 'break'
assert m._traits(84815190)[0] > m._traits(48626373)[0] > m._traits(14558127)[0] > m._traits(5318639)[0]

def fake_card(code):
    return NS(code=code,alias=0,position=5,status=0,overlay_codes=(),counters=())


zones = {m.Location.MZONE:[fake_card(84815190)]}
probe = NS(team=1, _mode='build', _spent=set(), _links={},
           _zone=lambda team,z:zones.get(z,[]))
power = lambda: m._potential(probe, 1, m.SideState(lp=8000))
single = power()
zones[m.Location.SZONE] = [fake_card(81674782)]
assert power() > single
link = m._msg.Chaining(code=84815190, location=m.LocInfo(controller=1, location=4, sequence=0, position=1),
                       triggering_controller=1, triggering_location=4, triggering_sequence=0,
                       description=(84815190<<20)+1, chain_count=1)
m._events(probe,[link])
zones.pop(m.Location.SZONE)
assert power() == 0
zones.clear()
zones[m.Location.HAND] = [fake_card(32807846)]
assert power() == 0
zones[m.Location.DECK] = [NS(level=4,race=1)]
assert power() == 0

# Hand traps, set floodgates and duplicate coverage all affect the static board.
zones.clear()
zones[m.Location.HAND] = [fake_card(14558127)]
hand_power = m._potential(probe, 1, m.SideState(hand=1))
assert hand_power > 0
zones[m.Location.HAND].append(fake_card(14558127))
assert m._potential(probe, 1, m.SideState(hand=2)) == hand_power
zones[m.Location.HAND] = [fake_card(24224830)]  # Quick-play spell in hand.
assert m._potential(probe, 1, m.SideState(hand=1)) == 0
zones.clear()
floodgate = fake_card(82732705)
floodgate.type = m.CardType.TRAP
floodgate.position = m.Position.FACEDOWN_DEFENSE
zones[m.Location.SZONE] = [floodgate]
assert power() > 0
assert m._potential(probe,1,m.SideState(lp=1000))==0
floodgate.status = m.Status.DISABLED
assert power() == 0
zones.clear()

def score_test(mode, enemy_lp=8000, special=0, enemy=None, effects=0, reserve=0,
               development=0, healed=0, paid=0, draws=0, **ours):
    state=m.SimState(ours=m.SideState(**ours),theirs=m.SideState(lp=enemy_lp,**(enemy or {})),
                     horizon_reached=True)
    object.__setattr__(state,'_mode',mode)
    object.__setattr__(state,'_special_win',special)
    object.__setattr__(state,'_enemy_monster_effects',effects)
    object.__setattr__(state,'_break_reserve',reserve)
    object.__setattr__(state,'_development',development)
    object.__setattr__(state,'_enemy_healed',healed)
    object.__setattr__(state,'_own_lp_paid',paid)
    object.__setattr__(state,'_own_draws',draws)
    return m.evaluate(state)

assert score_test('build')==score_test('build',hand=5,spell_traps=5,set_traps=5)
assert score_test('break')==score_test('break',hand=5,monsters=[m.MonsterState(atk=9000)])
assert score_test('break',7999)>score_test('break',8000,special=2400)>score_test('break',8000)
assert score_test('break',enemy={'hand':5})==score_test('break')
assert score_test('break',7999)>score_test('break',8000,reserve=6000)>score_test('break')
assert score_test('react',lp=8000)>score_test('react',lp=7000)
assert score_test('react',enemy_lp=10,hand=5,spell_traps=3,set_traps=3)==score_test('react')
assert score_test('react',lp=800)>score_test('react',lp=400)
assert score_test('react',lp=3200,monsters=[m.MonsterState(atk=1800,attack_position=True)])>score_test('react',lp=3500)
assert score_test('react',lp=300,monsters=[m.MonsterState(atk=1800,attack_position=True)])>score_test('react',lp=1500)
assert score_test('react',lp=300)>score_test('react',lp=8000,development=1,
       monsters=[m.MonsterState(atk=3000,attack_position=True)]*5)
assert score_test('react',enemy={'monsters':[m.MonsterState(atk=1800,attack_position=True)]})<score_test('react')
for mode in ('build','break','react'):
    assert score_test(mode,enemy_lp=9000,healed=1000)==score_test(mode)
    assert score_test(mode,lp=9000)>score_test(mode,lp=8000)
    assert score_test(mode,lp=6000,paid=2000)==score_test(mode,lp=8000)
    assert score_test(mode,lp=1000,paid=1000)<score_test(mode,lp=2000)
assert score_test('break',enemy_lp=9000,healed=1000,draws=1)>score_test('break')
assert score_test('break',enemy_lp=8500,healed=1000)==score_test('break',enemy_lp=7500)
assert m._development(m.Counter(options=4,effects=5))==0
assert m._development(m.Counter(summons=1,search=1,draw=1))==325
blocker=m.MonsterState(defense=1800,face_down=True,attack_position=False)
assert m._break_blockers(m.SideState(lp=8000,monsters=[blocker]),m.SideState())==0
assert m._break_blockers(m.SideState(lp=1500,monsters=[blocker]),m.SideState())==180
burn=fake_card(24068492)
burn.position=m.Position.FACEDOWN_DEFENSE
zones[m.Location.SZONE]=[burn]
assert m._set_burn(probe,m.SideState(lp=8000))==0
assert m._set_burn(probe,m.SideState(lp=8000,monsters=[m.MonsterState(atk=1000)]))==275
burn.status=m.Status.DISABLED
assert m._set_burn(probe,m.SideState(lp=8000,monsters=[m.MonsterState(atk=1000)]))==0
assert m._traits(36361633)[0]>0
zones.clear()
small = score_test('break',enemy={'monsters':[m.MonsterState(atk=1000,attack_position=True)]})
large = score_test('break',enemy={'monsters':[m.MonsterState(atk=2500,attack_position=True)]})
assert small==score_test('break')-850 and large==score_test('break')-1375
zones[m.Location.MZONE] = [fake_card(84815190)]
zones[m.Location.HAND] = [fake_card(14558127)]
only_monsters = lambda: m._potential(probe,0,m.SideState(hand=1),(m.Location.MZONE,),'build')
assert only_monsters() == 1776
assert score_test('break',enemy={'monsters':[m.MonsterState(atk=2500,attack_position=True)]},
                  effects=only_monsters())==large-1776
zones[m.Location.MZONE][0].status = m.Status.DISABLED
assert only_monsters() == 0
zones.clear()
pooled = m._answer_budget
assert pooled([(900,1,0,1,4),(850,1,0,2,8)],1,8000)[0] == 900
assert pooled([(900,0,2000,1,4),(850,0,2000,2,8)],0,4000)[0] == 900
assert pooled([(900,0,2000,1,4),(850,0,2000,2,8)],0,4001)[0] > 900
assert pooled([(900,0,0,1,4),(850,0,0,2,8)],0,8000)[0] > pooled(
              [(900,0,0,1,4),(850,0,0,1,8)],0,8000)[0]
assert pooled([(900,2,0,1,4),(800,1,0,2,8),(800,1,0,4,8)],2,8000)[0] > 900
icarus=fake_card(53567095)
icarus.type=m.CardType.TRAP
icarus.position=m.Position.FACEDOWN_DEFENSE
zones[m.Location.SZONE]=[icarus]
assert power()==0
body=fake_card(46986414)
body.race=2
zones[m.Location.MZONE]=[body]
assert power()==0
body.race=512
assert power()>0
zones.clear()
assert score_test('break',7000,enemy={'monsters':[m.MonsterState(atk=1000,attack_position=True)],
                                     'spell_traps':1})==score_test('break',8000)-200
assert score_test('break',enemy={'spell_traps':1,'set_traps':1})==score_test('break')-350

trap = NS(id='o0',kind='sset',details={'code':56120475,'card_type':'trap'})
end = NS(id='o1',kind='end_turn',details={})
idle = NS(kind='idle',turn=1,view={'viewer':'ai','sides':[]}, options=[trap,end])
scores = {0:0,1:1}
m._conserve(agent,idle,[('o0',),('o1',)],scores,set(),[])
assert scores[1] >= scores[0]
idle.turn=3
scores = {0:0,1:1}
m._conserve(agent,idle,[('o0',),('o1',)],scores,set(),[])
assert scores[1] == 1
enemy = dict(team=0, monsters=[None]*5, spell_traps=[None]*5)
window = NS(turn=1,view=dict(viewer='ai',sides=[enemy]))
effect = NS(index=7,kind='activate',description=57450198<<20,card=NS(code=57450198))
prompt=NS(options=[effect])
assert m._self_hit(window,prompt)=={'o7'}
effect.description+=1
assert not m._self_hit(window,prompt)
effect.description-=1
enemy['monsters'][0]={'uid':'other'}
assert not m._self_hit(window,prompt)
c=NS(type=131074,code=69540484,alias=0,status=0,position=5)
d=NS(type=131074,code=2000000514,alias=69540484,status=0,position=5)
assert [m._space_cost([c,d],set(range(2,i+2))) for i in range(4)] == [530,680,980,1630]
d.status=1
assert m._space_cost([c,d],set())==50
d.status=0;d.alias=0
assert m._space_cost([c,d],set())==50

# Compare the same opponent hand and seed for both choices. Opening a
# floodgate must beat doing nothing on the same end board.
t = game([20932152,89631139,46986414]*2, [81674782], 'lock')
offered = w.rollout(t).ours[0].offered
values = []
for label in ('Activate Dimensional Fissure', 'End the turn'):
    option = 'o' + str(offered.index(label))
    plan = (((option,), offered),)
    outcomes = [w.rollout(m.replace(t, opponent=mode, first_ids=plan))
                for mode in ('passive', *m._orders)]
    assert all(not o.result.error for o in outcomes)
    worst, = m._robust(outcomes)
    values.append(m.evaluate(worst.result.state))
print('Fissure vs pass', values)
assert values[0] > values[1]

# Same decision and trial must produce the same draw for every policy.
from collections import Counter
deck_sample = []
base_load = m._Rollout._load


def capture(self, lua, name):
    error = base_load(self, lua, name)
    if name == 'hide.lua':
        deck_sample.append(tuple(c.code for c in self._zone(0, m.Location.DECK) if c))
    return error


cards = [69247929, 77542832, 5318639, 14558127, 20932152, 91152256, 53129443, 11091375, 49881766]
t = game(cards + [46986414]*5, [], 'deck')
m._Rollout._load = capture
try:
    for trial, mode in [(0, 'passive'), (1, 'break'), (0, 'v5_effect')]:
        assert not w.rollout(m.replace(t, rollout=trial, opponent=mode)).result.error
finally:
    m._Rollout._load = base_load
assert deck_sample[0] == deck_sample[2] != deck_sample[1]
assert Counter(deck_sample[0]) == Counter(deck_sample[1]) == Counter([46986414]*18 + cards)


# Reconstruct the Union opening with the same backrow for both positions.
armor = 39890958
assert value(armor) == value(23265594) == 0
assert m._traits(60082869)[0] < m._traits(4206964)[0] < m._traits(44095762)[0]
zones.clear()
equipped = fake_card(armor)
equipped.equip_target = None
zones[m.Location.SZONE] = [equipped]
assert power() == 0
equipped.equip_target = NS(controller=1, sequence=0)
assert power() > 0

t = game([38492752, 38049934, 30303854, 74845897, 52786469],
         [4206964, armor, armor, 60082869, 23265594], 'armor')
offered = w.rollout(t).ours[0].offered
plans = []
for i, action in enumerate(('Normal Summon', 'Set')):
    index = offered.index(action + ' Heavy Mech Support Armor')
    trial = w.rollout(m.replace(t, first_ids=(((f'o{index}',), offered),)))
    assert trial.result.line[1:3] == ['Set Dust Tornado', 'Set Trap Hole']
    plan = tuple((tuple(s.option_ids), tuple(s.offered)) for s in trial.ours[:4])
    plans.append(m.replace(t, first_ids=plan, candidate=-1, rollout=i))


attack,defense=[w.rollout(m.replace(plan,opponent='build:passive')).result.state for plan in plans]
original_run = m._base_run

# A worker can consume the primary trace without borrowing the route slot
# as a new draw seed. Exercise the real worker as well as the gate below.
primary_task=m.replace(plans[0],rollout=7,opponent='build:passive')
primary=w.rollout(primary_task)
assert m._strict_line(primary)
forced=w.rollout(m.replace(primary_task,first_ids=(),forced=primary.responses))
assert m._complete(forced) and forced.responses==primary.responses
assert forced.result.state.model_dump(exclude={'decisions'})==primary.result.state.model_dump(exclude={'decisions'})

# A timed-out later batch must not discard the earlier completed candidates.
chunks=[]
async def partial(self,jobs,budget):
    chunks.append(len(jobs))
    return list(jobs) if len(chunks)==1 else []

m._base_run=partial
try:
    tasks=[m.replace(t,playout=False,first_ids=(),candidate=i,horizon='end_of_turn') for i in range(36)]
    try:
        m._hybrid(NS(native=False),tasks,m.SearchBudget(time_cap_s=1)).send(None)
    except StopIteration as completed:
        assert chunks==[8,8,8,8,4] and [j.candidate for j in completed.value]==list(range(8))
finally:
    m._base_run=original_run

# Check packaged defaults and routing independently of how fast workers are.
assert [m._worker_cap(None, lambda: n) for n in (0,1,2,4,6,12)] == [4,1,2,4,6,6]
assert m._worker_cap('8', lambda: 2) == 8
assert m._worker_cap('0', lambda: 6) == 6
assert m._worker_cap('bad', lambda: 2) == 2
def unavailable_cpu():
    raise OSError
assert m._worker_cap(None, unavailable_cpu) == 4
assert TIER_BUDGETS and m.DECISION_TIME_CAP_S==30.0
for preset in TIER_BUDGETS.values():
    budget=m.SearchBudget(**preset)
    assert (budget.max_candidates,budget.playouts,budget.rollouts_per_candidate,
            budget.time_cap_s,budget.line_cap_s)==(36,192,2,29.15,29.95)


async def read_deadline(self, request):
    return self.simulator._deadline


original_decide=m._decide
m._decide=read_deadline
try:
    sim=m.ReplaySimulator.__new__(m.ReplaySimulator)
    before=time.monotonic()
    deadline=asyncio.run(m._timed(NS(simulator=sim),None))
    assert before+30 <= deadline <= time.monotonic()+30
finally:
    m._decide=original_decide

route_jobs=[m.replace(plans[0],rollout=i,first_ids=(),horizon='next_turn') for i in range(192)]
native_outputs=[
    NS(result=NS(rollout=i,state=m.SimState(ours=m.SideState(),theirs=m.SideState()),error=None),
       ours=[NS(option_ids=['same' if i<10 else f'open{i}'],offered=[]),
             NS(option_ids=[f'follow{i}'],offered=[])])
    for i in range(16)
]
seen_jobs=[]


async def collect(self,jobs,budget):
    seen_jobs.extend(jobs)
    return []

m._base_run=collect
try:
    for enabled, outputs, indices in (
        (True, native_outputs, [*range(6),*range(10,16)]),
        (True, [], list(range(12))),
        (False, [], list(range(29))),  # 32 routes, with 3 reserved for refinement.
    ):
        seen_jobs.clear()
        native_batches=[]
        async def native(jobs,budget):
            assert all(j.horizon=='end_of_turn' for j in jobs)
            native_batches.append(([j.rollout for j in jobs],budget.time_cap_s))
            return outputs if len(native_batches)==1 else []
        sim=NS(native=enabled,_mode='build',_run_native=native)
        asyncio.run(m._hybrid(sim,route_jobs,m.SearchBudget(time_cap_s=1)))
        assert [ids for ids,_ in native_batches]==(
            [list(range(32)),list(range(32,64))] if outputs else [list(range(32))] if enabled else [])
        if outputs:
            assert 0<native_batches[1][1]<=native_batches[0][1]<=.30
        assert [job.rollout for job in seen_jobs]==indices
        assert all(bool(job.first_ids)==bool(outputs) for job in seen_jobs)
finally:
    m._base_run=original_run

# Deadline expiry must not start a new Python or Rust job, even for verification.
try:
    m._hybrid(NS(native=True, _mode='build', _deadline=0),plans,m.SearchBudget()).send(None)
except StopIteration as expired:
    assert expired.value == []
else:
    raise AssertionError('expired decision started a job')

# A stronger multi-step line can fork at its second decision without changing the first.
prefix=NS(option_ids=['o8'], offered=['召唤','结束'])
fork=NS(option_ids=['o7'],offered=['任意翻译','盖放'])
menus=(('idle',1,'main1',(('o8','summon',0,0,0,None),)),
       ('idle',1,'main1',(('o4','activate',0,0,0,None),('o7','sset',0,0,0,None))))
object.__setattr__(attack,'_menus',menus)
sample=NS(ours=[prefix,fork], result=NS(playout=True,candidate=-1,state=attack,error=None))
alt,=m._refine([plans[0]],[sample])
assert alt.first_ids[0][:2]==m._line(sample)[0] and alt.first_ids[1][0]==('o4',)
sample.ours.append(NS(option_ids=['o3'],offered=['发动','进入战斗']))
object.__setattr__(attack,'_menus',menus+(('idle',1,'main1',(
    ('o3','activate',0,0,0,(40110009,1,m.Location.GRAVE,0,0)),
    ('o9','to_battle',0,0,0,None))),))
alt,=m._refine([plans[0]],[sample])
assert len(alt.first_ids)==3 and alt.first_ids[2][0]==('o9',)

# Extra counterexamples are meaningful, but cannot rank an untested peer.
def result(candidate, score, scenario, rollout=0, winner=None, complete=True):
    from copy import copy
    state=copy(attack)
    object.__setattr__(state,'_scenario',scenario)
    object.__setattr__(state,'winner',winner)
    object.__setattr__(state,'horizon_reached',complete)
    object.__setattr__(state,'_sample_adjust',score-m.evaluate(state))
    return NS(result=NS(playout=False,candidate=candidate,rollout=rollout,state=state,error=None))

same=('passive',())
counter=('break',())
a,b=result(0,100,same),result(1,0,same)
bad=result(0,-1000,counter)
assert m._robust([a,b,bad])==[a,b]
assert m._robust([bad,b,a])==[a,b]
also_bad=result(1,-200,counter)
assert m._robust([a,also_bad,b,bad])==[bad,also_bad]

# Reuse the measured seed-42 Blue Layer scores, leaving raw evidence intact.
blue=[result(n%2,score,scenario,n//2)
      for scenario,scores in ((same, (3710.4,4025.4,3253.8,4688.2)),
                              (counter, (262.8,781.4,3069.0,1955.8)),
                              (('v5_body',()), (262.8,2155.6,3069.0,3393.0)))
      for n,score in enumerate(scores)]
def points(outputs):
    return {o.result.candidate:round(m.evaluate(o.result.state),2) for o in outputs}

def primary_break():
    return points(o for o in blue if o.result.rollout==0 and m._scenario(o)==counter)

assert primary_break()=={0:262.8,1:781.4}
assert points(m._draw_scores(blue))=={0:1385.28,1:1251.16}
assert points(m._draw_scores(list(reversed(blue))))=={0:1385.28,1:1251.16}
assert primary_break()=={0:262.8,1:781.4}

# No selective second draw or credit for an unfinished response.
one_sided=[a,b,result(0,5000,same,1),result(1,0,same,1,complete=False)]
assert m._draw_scores(one_sided)==[a,b]
assert m._draw_scores([a,b,result(0,5000,same,1),result(1,0,counter,1)])==[a,b]
won=result(0,0,same,1,'us')
lost=result(0,0,same,1,'them')
other_draw=result(1,0,same,1)
assert points(m._draw_scores([a,b,won,other_draw]))=={0:100,1:0}
assert m._draw_scores([a,b,lost,other_draw])[0] is lost
assert m._draw_scores([result(0,0,same,0,'us'),b,won,other_draw])[0].result.state.winner=='us'
assert points(m._draw_scores([a,b,bad,also_bad,result(0,5000,same,1),other_draw]))=={0:-1000,1:-200}
primary_loss=result(0,0,counter,0,'them')
assert m._draw_scores([a,b,primary_loss,also_bad,result(0,5000,same,1),other_draw])[0] is primary_loss
from ygo_ai.search.evaluate import DEFAULT_WEIGHTS
root_scores,wins=m.SearchAgent._scores(NS(weights=DEFAULT_WEIGHTS),[
    lost.result,result(1,-4000,same).result,result(2,0,same,winner='us').result])
assert root_scores[0]<root_scores[1] and wins=={2}

# Explicit counteractions compare by semantics, not the engine's local index.
unit=NS(code=91152256,location=m.Location.HAND,sequence=0,position=0)
x=NS(kind='summon',card=unit,index=0,description=0,param=0)
y=NS(kind='activate',card=unit,index=1,description=10,param=0)
probe=NS(_counter='')
assert m._counter_move(probe,NS(options=[x,y])) is None
ka,kb=probe._replies_available
probe._counter=kb
assert m._counter_move(probe,NS(options=[NS(**(vars(y)|{'index':0})),x]))==0
assert probe._counter_done
assert m._counter_move(probe,NS(options=[x])) is None and not probe._counter_done
assert m._counter_move(probe,NS(options=[y,y])) is None and not probe._counter_done

# A fifth candidate cannot erase a complete finalist column, but missing,
# out-of-order or selective results cannot change the comparison.
base=[result(i,500-i*100,same) for i in range(5)]
for o in base:
    object.__setattr__(o.result.state,'_reply_keys',(ka,kb))
review=[m.replace(t,playout=False,candidate=i,rollout=0,opponent='passive',horizon='end_of_turn')
        for i in range(5)]
targets,keys=m._finalists(review,base,base,{})
ids={task.candidate for task in targets}
assert ids=={0,1,2,3} and keys==(ka,kb), (ids,keys)

# Two apparently identical hand copies shouldn't crowd out a different move.
# Keep their scores separate and use the spare copy only if there's room.
def hand_move(i, uid, *, label='Activate White Layer', kind='activate', **details):
    return NS(id=f'o{i}',kind=kind,label=label,
              details=dict({'code':73422829,'location':'hand','uid':uid},**details))

opt0,opt1=hand_move(0,'white-a'),hand_move(1,'white-b')
ambiguous=hand_move(2,'white-b')
ordered=[m.replace(task,first_ids=(f'o{i}',)) for i,task in enumerate(review)]
for unrelated in (hand_move(2,'white-c',kind='mset'),hand_move(2,'white-c',level=6),
                  hand_move(2,'white-c',label='Other effect'),hand_move(2,'white-c',location='field_spell')):
    options=[opt0,opt1,unrelated]
    assert m._hand_copies(NS(kind='idle',options=options))=={'o0':'o0','o1':'o0'}
assert not m._hand_copies(NS(kind='idle',options=[opt0,opt1,ambiguous]))
assert not m._hand_copies(NS(kind='chain',options=[opt0,opt1]))
families=m._hand_copies(NS(kind='idle',options=[opt0,opt1]))
targets,_=m._finalists(ordered,base,base,{},families)
assert [task.candidate for task in targets]==[0,2,3,4]
targets,_=m._finalists(ordered[:4],base[:4],base[:4],{},families)
assert [task.candidate for task in targets]==[0,2,3,1]

tested=[result(i,-1000+i*100,('passive',(ka,))) for i in range(4)]
assert m._robust([*base,*tested])==base
assert m._final_scores(base,ids,[])==base
assert m._final_scores(base,ids,[{o.result.candidate:o for o in reversed(tested)}])==tested
defeats={i:result(i,0,('passive',(ka,)),winner='them') for i in ids}
assert m._final_scores(base,ids,[defeats])==[*(defeats[i] for i in range(4)),base[-1]]
async def counter_batch(tasks):
    key=tasks[0].opponent.split('/',1)[1].split(':',1)[0]
    if key==ka:
        return list(reversed(tested))
    return [result(i,-2000,('passive',(kb,))) for i in (0,1,3)]
try:
    probe=NS()
    m._extend(probe,review,[],base,base,'react',counter_batch).send(None)
except StopIteration as done:
    selected,columns=done.value
    assert selected==ids and len(columns)==1 and probe._replies==[7,1]

# Matching the first option or matching displayed labels is not a route proof.
from copy import copy
def line_result(candidate, ids, scenario=same):
    state=copy(attack)
    object.__setattr__(state,'_scenario',scenario)
    object.__setattr__(state,'_menus',menus)
    return NS(ours=[NS(option_ids=(i,),offered=()) for i in ids],
              result=NS(playout=True,candidate=candidate,rollout=9,state=state,error=None))
head=line_result(-1,('o8','o7'))
assert not list(m.paired([head,line_result(-2,('o8','o4'))],m.logger))
assert not list(m.paired([head,line_result(-2,('o8','o7'),counter)],m.logger))
assert list(m.paired([head,line_result(-2,('o8','o7'))],m.logger))==[head]

async def test_replay_gate():
    from time import monotonic
    sim=NS(_mode='build',_deadline=monotonic()+30,_playouts={9:head})
    verify,adopt=m._verify,m._adopt
    answer=None
    async def replay(sim,id,budget):
        assert sim._verification=='build:passive'
        return answer
    async def adopt_line(agent,request,sim,budget,scores,lines,table,started):
        return await m._verify_checked(sim,9,budget)
    m._verify,m._adopt=replay,adopt_line
    try:
        def adopt():
            return m._adopt_checked(None,None,sim,None,None,None,None,None)
        assert await adopt() is None and sim._verification is None
        answer=head.result.state
        assert await adopt() is answer
        sim._deadline=0
        assert await adopt() is None
    finally:
        m._verify,m._adopt=verify,adopt

m.run_now(test_replay_gate())

# A low-scoring normal summon can still expose a multi-step engine route.
galaxy=game([], [98881931,63223260,89132148,50930991,97617181,93717133],
            'galaxy-continuation',extra=(28150174,))
p=w.snapshot(galaxy).pending.prompt
sat=next(o for o in p.options if o.kind=='summon' and o.card.code==63223260)
sat_id=m.option_id(sat.index)
ordinary=m.replace(galaxy,first=p.encode(sat.index),first_ids=(sat_id,),
                   playout=False,candidate=0,opponent='build:passive',horizon='end_of_turn')
base=w.rollout(ordinary)
assert m._complete(base) and base.result.state._root_step[0]==(sat_id,)
spare=m.replace(galaxy,rollout=11,candidate=-1,horizon='end_of_turn')


async def galaxy_branches(jobs):
    return [w.rollout(t) for t in jobs]


extended=m.run_now(m._guided_extensions(NS(),[ordinary],[spare],[base],[base],[],
                                         'build',galaxy_branches))
routes=list(m.paired(extended,m.logger))
assert routes and tuple(routes[0].ours[0].option_ids)==(sat_id,), (routes,[x.result for x in extended])
assert any('Photon Advancer' in x for x in routes[0].result.line)
assert any('Photon Papilloperative' in x for x in routes[0].result.line),routes[0].result.line

# Copying an observed score by itself is not evidence that a different
# continuation survived. Require both matching draws and an identical plan.
tail=('idle',1,'main2',(('o5','activate',0,0,0,None),('o9','end_turn',0,0,0,None)))
root=('idle',1,'main1',(('o0','to_battle',0,0,0,None),))
loss=result(0,0,counter,1,'them')
loss.ours=[NS(option_ids=['o5'],offered=['Activate','End the turn'])]
object.__setattr__(loss.result.state,'_root_step',(('o0',),('Enter the Battle Phase',),root))
object.__setattr__(loss.result.state,'_menus',(tail,))
assert m._continuation(loss)[-1][0]==('o9',)
light=line_result(-1,('o8','o7'))
other=line_result(-2,('o8','o7'))
assert m._surviving_pair([light,other],same,9)
assert not m._surviving_pair([light],same,9)
assert not m._surviving_pair([light,line_result(-2,('o8','o4'))],same,9)
assert not m._surviving_pair([light,line_result(-2,('o8','o7'),counter)],same,9)
object.__setattr__(other.result.state,'winner','them')
assert not m._surviving_pair([light,other],same,9)


async def retry_loss(missing=False):
    sim=NS(_rescue_routes=[])
    pending=[]
    primary=result(0,50,same)
    explicit=result(0,0,('passive',(ka,)),0,'them')

    async def run(jobs):
        out=[]
        for job in jobs:
            mode,policy=job.opponent.split(':')
            forced=tuple(mode.split('/')[1:])
            scenario=policy,forced
            pending.append((job.candidate,job.rollout,scenario))
            assert job.first_ids[-1][0]==('o9',) and job.playout and not job.first
            if missing and forced and job.candidate==-2:
                continue
            trial=line_result(job.candidate,('o0','o9'),scenario)
            trial.result.rollout=job.rollout
            out.append(trial)
        return out

    task=m.replace(ordinary,first_ids=('o0',))
    await m._guided_extensions(sim,[task],[],[primary,loss],[loss],[{0:explicit}],'break',run)
    assert {s for _,_,s in pending}=={same,counter,('passive',(ka,))}
    assert {k for k,_,_ in pending}=={-1,-2} and {i for _,i,_ in pending}=={0}
    assert bool(sim._rescue_routes) is not missing
    assert loss.result.state.winner==explicit.result.state.winner=='them'


m.run_now(retry_loss())
m.run_now(retry_loss(missing=True))

# On an empty field, prioritize a complete handoff comparison without adding
# jobs or treating an unfinished or differently sampled branch as survival.
handoff = NS(kind='idle', view={'viewer':'ai','sides':[{'team':1,'monsters':[None]}]},
             options=[NS(id=i,kind=k) for i,k in
                      [('o4','end_turn'),('o7','summon'),('o8','sset')]])
opts = m._handoff_options(handoff)
assert opts=={'o4':True,'o7':False}
root = m.replace(t,playout=False,horizon='end_of_turn',rollout=0)
passing,body,other = [m.replace(root,first_ids=(i,)) for i in ('o4','o7','o8')]
assert m._handoff_first([other,passing,body],opts)==[passing,body,other]
assert m._handoff_first([other,passing],opts)==[other,passing]
assert m._handoff_first([other,passing,m.replace(body,rollout=1)],opts)==[
    other,passing,m.replace(body,rollout=1)]

def check_handoff(pass_winner, body_winner=None, complete=True, scenario=same):
    base={0:382.5,1:110.5}
    states=[NS(winner=pass_winner,horizon_reached=True,_scenario=same),
            NS(winner=body_winner,horizon_reached=complete,_scenario=scenario)]
    m._handoff_score(opts,{0:'o4',1:'o7'},base,[
        NS(candidate=i,rollout=0,error=None,state=s) for i,s in enumerate(states)])
    return base[0]

assert check_handoff('them')==108.5
assert check_handoff(None)==382.5  # Safe passes still use the ordinary score.
assert check_handoff(None,'them')==382.5
assert check_handoff('them','them')==382.5
assert check_handoff('them',complete=False)==382.5
assert check_handoff('them',scenario=counter)==382.5
handoff.view['sides'][0]['monsters']=[{'uid':'on-field'}]
assert not m._handoff_options(handoff)

# Real engine: both first-turn branches complete before the opponent attacks.
duel=m.replace(game([14558127]*5,[88240808]*5,'handoff-combat',600,0),
               seat='p1',playout=False,opponent='build:passive')
for _ in range(22):
    prompt=w.snapshot(duel).pending.prompt
    if prompt.player==0 and prompt.kind=='idle':
        break
    option=next(o for o in prompt.options if o.kind=='pass')
    duel=m.replace(duel,prefix=duel.prefix+(prompt.encode(option.index),),key=duel.key+'x')
assert prompt.player==0 and prompt.kind=='idle'
outputs=[]
for i,kind in enumerate(('to_end','mset')):
    option=next((o for o in prompt.options if o.kind==kind),None)
    assert option,[(o.kind,o.card.code if o.card else None) for o in prompt.options]
    out=w.rollout(m.replace(duel,candidate=i,first=prompt.encode(option.index),
                            first_ids=(m.option_id(option.index),)))
    assert not out.result.error, (kind,out.result.error,out.result.line)
    outputs.append(out.result)
assert all(r.state.winner is None and r.state.horizon_reached for r in outputs)
assert not outputs[0].state.ours.monsters and outputs[1].state.ours.monsters
print('Union attack vs set', m.evaluate(attack), m.evaluate(defense))
assert attack._combat < defense._combat == 0
assert m.evaluate(defense) > m.evaluate(attack)


# Two level-five Constellars against a face-up Battle Ox. Both attacks,
# Main Phase 2 and ending immediately are legal at the same decision.
star=game([5053103],[70908596,82913020,35631584],'star',8000,0,(73964868,))
raises=0
for i in range(65):
    p=w.snapshot(star).pending.prompt
    j=0
    if p.kind=='select_place':
        j=(0,)
    if p.kind=='select_card':
        j=(raises,)
        raises+=1
    if p.kind=="idle":
        if not p.player and i>2:j=next(x.index for x in p.options if x.kind=='to_end')
        if p.player:
            order=[('summon',70908596),('activate',82913020),('activate',70908596),('to_battle',None)]
            opt=next(x for kind,code in order for x in p.options
                     if x.kind==kind and (not code or x.card.code==code))
            j=opt.index
    if p.kind=='battle':break
    star=m.replace(star,key=star.key+'x',prefix=star.prefix+(p.encode(j),))
jobs=[m.replace(star,first=p.encode(x.index),first_ids=(m.option_id(x.index),),
                playout=False,candidate=x.index,opponent='break:passive',horizon='end_of_turn')
      for x in p.options]
assert raises==2 and [x.kind for x in p.options]==['attack','attack','to_main2','to_end']
sim=NS(native=False,_request_kind='battle')
async def star_batch(self,batch,budget):
    return [w.rollout(t) for t in batch]

original_run=m._base_run
try:
    m._base_run=star_batch
    full=[m.replace(t,rollout=d,opponent='passive') for t in jobs for d in (0,1)]
    tested=m.run_now(m._hybrid(sim,full,m.SearchBudget(time_cap_s=18)))
finally:
    m._base_run=original_run
best=max(tested,key=m._risk_rank)
assert best.result.candidate in (0,1) and best.result.state._hit
assert 'Special Summon Constellar Pleiades' in best.result.line
assert 'Go to Main Phase 2' in best.result.line
route=sim._routes[('o0',)]
assert len(route)>3
assert m._complete(w.rollout(m.replace(jobs[0],first_ids=route)))
stale=(*route[0][:2],('battle',99,*route[0][-1][2:]))
assert w.rollout(m.replace(jobs[0],first_ids=(stale,*route[1:]))).result.error=='continuation mismatch'
# Recheck a carried route against deliberately weaker MP2 play. Never
# substitute the stronger line when only one draw has been reproduced.
sim._carry=route
fork=next(plan for plan in m._battle_plans(best,()) if plan[-1][-1][2]=='main2'
          and any(x[0]==plan[-1][0][0] and x[1]=='end_turn' for x in plan[-1][-1][-1]))
weak=[w.rollout(m.replace(jobs[0],first_ids=fork,rollout=d)) for d in (0,1)]
async def incomplete(batch):
    return [w.rollout(batch[0])]
# Discover a missed Main 2 line without any prior plan.
grid={jobs[0].candidate:{(d,('passive',())) for d in (0,1)}}
expanded=list(weak)
async def short_grid(batch):
    rows=await galaxy_branches(batch)
    return rows[:1] if any(t.rollout for t in batch) else rows
assert not m.run_now(m._branch_search([jobs[0]],expanded,'break',grid,short_grid))
assert expanded==weak
assert m.run_now(m._branch_search([jobs[0]],expanded,'break',grid,galaxy_branches))
assert m._route_rank(expanded)>m._route_rank(weak)
assert all('Special Summon Constellar Pleiades' in o.result.line for o in expanded)
# A previous turn plan earns continuity only for the common action prefix.
assert not m.run_now(m._resume(sim,[jobs[0]],weak,'break',incomplete))
strong=[w.rollout(m.replace(jobs[0],first_ids=route,rollout=d)) for d in (0,1)]
assert not m._common_routes(strong[:1],strong[:1])
missing_policy={jobs[0].candidate:{(0,('v5_body',()))}}
assert not m._common_routes(strong[:1],strong,missing_policy)
assert not m.run_now(m._resume(sim,[jobs[0]],weak,'break',galaxy_branches,missing_policy))
shared=m._common_routes(strong[:1],strong)[route[0][0]]
assert shared[:len(route)]==route
def tie(other,wins=(),prefix=shared):
    scores={0:100,1:other}
    m._plan_tie(NS(_carry=route,_stable={route[0][0]:prefix}),[route[0][0],('o1',)],scores,wins)
    return scores[0]
assert tie(100)>100 and tie(101)==tie(100,[1])==tie(100,prefix=route[:1])==100
split=m._common_routes(strong[:1],[strong[0],weak[1]])[route[0][0]]
assert len(split)<len(route) and split==route[:len(split)]
assert m.run_now(m._resume(sim,[jobs[0]],list(weak),'break',galaxy_branches))
sim._carry=fork
assert not m.run_now(m._resume(sim,[jobs[0]],list(strong),'break',galaxy_branches))
sim._carry=route
key=m._position_key(dict(team_lp=[8000,8000]))
changed=(*route[0][:2],(*route[0][-1][:3],('different',),route[0][-1][-1]))
assert w.rollout(m.replace(jobs[0],first_ids=(changed,))).result.error=='continuation mismatch'
assert key!=m._position_key(dict(team_lp=[7900,8000]))
assert not m.run_now(m._recheck(sim,[jobs[0]],weak,'break',incomplete))
updated=list(weak)
assert m.run_now(m._recheck(sim,[jobs[0]],updated,'break',galaxy_branches))
assert m._route_rank(updated)>m._route_rank(weak)
print('Constellar battle',[(o.result.candidate,round(m.evaluate(o.result.state))) for o in tested],best.result.line[:8])

# A trap set after fusion still provides end-board value. Its next-turn
# activation never appears in this continuation.
maid=game([], [77515704,40110009,40398073,88819587], 'maid',4000,1,(41232647,))
for _ in range(15):
    p=w.snapshot(maid).pending.prompt
    if p.kind=='idle':break
    maid=m.replace(maid,key=maid.key+'x',prefix=maid.prefix+(p.encode(0),))
x=next(o for o in p.options if o.kind=='activate' and o.card.code==40110009)
raw=w.rollout(m.replace(maid,first=p.encode(x.index),first_ids=(m.option_id(x.index),),
                        playout=False,candidate=x.index,opponent='build:passive'))
assert m._complete(raw) and 'Set Dragonmaid Downtime' in raw.result.line
assert 'Activate Dragonmaid Downtime' not in raw.result.line

grid=[result(0,500,same,d,'them' if d==1 else None) for d in range(3)]
assert not m._risk_sample(grid[:2],['passive'])
assert not m._risk_sample(grid,['passive','break'])
assert m.evaluate(m._risk_sample(grid,['passive']).result.state)==-1300
assert m.evaluate(grid[0].result.state)==500
assert not m._risk_sample([*grid[:2],result(0,0,same,2,'them')],['passive'])

# Two level fours can make Emeral, but Raigeki and a normal summon
# threaten lethal either way. Compare only matching opponent samples.
danger=game([12580477,5053103],[43422537,5053103,5053103],'danger',1600,1,(581014,))
player,cpu=danger.config.teams
cpu=cpu.model_copy(update=dict(starting_lp=1600))
danger=m.replace(danger,config=danger.config.model_copy(update=dict(teams=(player,cpu))))
for _ in range(25):
    p=w.snapshot(danger).pending.prompt
    j=0
    if p.kind=='idle':
        if any(x.kind=='spsummon' for x in p.options):break
        j=next(x.index for k in ('activate','summon') for x in p.options if x.kind==k)
    if p.kind=='select_place':j=(0,)
    danger=m.replace(danger,key=danger.key+'x',prefix=danger.prefix+(p.encode(j),))
jobs=[m.replace(danger,hide=False,first=p.encode(x.index),first_ids=(m.option_id(x.index),),
                playout=False,candidate=x.index,opponent='passive',horizon='end_of_turn')
      for x in p.options if x.kind in ('spsummon','to_end')]
assert len(jobs)==2
samples=[w.rollout(m.replace(t,rollout=d,opponent='build:'+s)) for t in jobs
         for d in (0,1) for s in ('passive',*m._orders)]
ranked=m._draw_scores(samples)
print('Emeral',[(o.result.line,o.result.error,o.result.state and (o.result.state.winner,o.result.state.ours.lp),
                 getattr(o.result.state,'_resistance',None)) for o in ranked],flush=True)
assert len(ranked)==2 and all(m._complete(o) for o in ranked)
assert not any(o.result.state.winner=='them' for o in ranked)

# Synthetic repeated copies force Kaus beyond the old candidate limit.
t=game([10667321,89631139], [70908596,82913020]+[14759024]*15+[46986414]*4+[33302589,78364470],
       'castor',6000,0,(73964868,581014,47579719))
for _ in range(36):
    p=w.snapshot(t).pending.prompt
    if p.player and p.kind=='select_card':break
    j=0
    if not p.player:
        if p.kind=='idle':j=next(x.index for k in ('activate','to_end') for x in p.options if x.kind==k)
        if p.kind=='select_card':j=(next(x.index for x in p.options if x.card.code==89631139),)
    elif p.kind=='idle':
        j=next(x.index for code in (78364470,33302589) for x in p.options if x.kind=='summon' and x.card.code==code)
    if p.kind=='select_place':j=(0,)
    t=m.replace(t,key=t.key+'x',prefix=t.prefix+(p.encode(j),))
x=next(x for x in p.options if x.card.code==70908596)
job=m.replace(t,first=p.encode((x.index,)),first_ids=(m.option_id(x.index),),playout=False,candidate=0,opponent='build:passive+rise',horizon='end_of_turn')
requests=[]
saved_request=m._Rollout._request
def check_deck_view(state):
    assert state.ref(89631139) == state.ref(89631139, None)
    assert state.ref(0) is None
    original = state.deck_codes
    try:
        state.deck_codes = {'p1': [89631139, 89631139], 'p2': [89631139], 'ai': [89631139]}
        cards = state.deck_list('p1', 2)
        cards.clear()
        assert state.deck_list('p1', 2) == [state.ref(89631139, 'p1')] * 2
        assert state.deck_list('p2', 1) == [state.ref(89631139, 'p2')]
        state.deck_codes['p1'][0] = 46986414
        assert sorted(c.code for c in state.deck_list('p1', 2)) == [46986414, 89631139]
        assert state.deck_list('p1', 1) is None
        assert state.deck_list('ai', 1) is None
    finally:
        state.deck_codes = original

def capture(self,built):
    if not requests:
        check_deck_view(self.state)
    request=saved_request(self,built)
    requests.append(request)
    return request
try:
    m._Rollout._request=capture
    raised=w.rollout(job)
finally:
    m._Rollout._request=saved_request
assert m._complete(raised) and 'Special Summon Constellar Pleiades' in raised.result.line
request=requests[0]
answers=m._distinct(request,['o3'],36,exclude=set())
assert len(answers)==3 and answers[0]==('o3',) and job.first_ids in answers,answers
assert job.first_ids not in m._distinct(request,['o3'],36,exclude=set(job.first_ids))
assert x.index>=14
baseline=[w.rollout(m.replace(job,opponent='break:'+s,rollout=d))
          for d in (0,1) for s in ('passive',*m._orders)]
checked=[]
async def check_selection(batch):
    checked.append(batch[0].opponent.split('+')[-1])
    return [w.rollout(task) for task in batch]
original=list(baseline)
m.run_now(m._selection_search([job],baseline,'break',incomplete))
assert baseline==original
m.run_now(m._selection_search([job],baseline,'break',check_selection))
assert 'rise' in checked and 'lower' in checked,checked
assert m._risk_rank(m._draw_scores(baseline)[0])>m._risk_rank(m._draw_scores(original)[0])
assert 'Special Summon Constellar Pleiades' in baseline[0].result.line
assert 'Blue-Eyes White Dragon' in baseline[0].result.line
print('Selection rechecks',checked,baseline[0].result.line[:11],flush=True)
print('Castor deck choices',len(request.options),answers,raised.result.line[:11],flush=True)

# Equal-ATK trade opens a path to lethal. The ordinary rollout attacks
# the weaker target and stops, missing both the trade and direct attack.
clash=game([10667321,89631139,5053103],[10667321,89631139]*2+[5053103],'clash',2500,0)
for _ in range(50):
    p=w.snapshot(clash).pending.prompt
    if p.kind=='battle':break
    j=0
    if p.kind=='idle':
        j=next(x.index for k in ('activate','summon','to_battle','to_end') for x in p.options if x.kind==k)
    if p.kind=='select_card':j=(next(x.index for x in p.options if x.card.code==89631139),)
    if p.kind=='select_place':j=(0,)
    clash=m.replace(clash,key=clash.key+'x',prefix=clash.prefix+(p.encode(j),))
moves=[m.replace(clash,first=p.encode(x.index),first_ids=(m.option_id(x.index),),playout=False,candidate=x.index,opponent='break:passive',horizon='end_of_turn') for x in p.options]
async def simulate(tasks):
    return [w.rollout(t) for t in tasks]
lines=[w.rollout(m.replace(moves[0],rollout=d,opponent='break:'+s)) for d in (0,1) for s in ('passive',*m._orders)]
initial=list(lines)
assert not m.run_now(m._recheck(NS(_request_kind='battle'),moves,lines,'break',incomplete))
assert lines==initial
picked=m.run_now(m._recheck(NS(_request_kind='battle'),moves,lines,'break',simulate))
print('clash',len(picked),[(o.result.state.winner,o.result.line[:7]) for o in lines[:2]],flush=True)
assert picked and len(lines)==8 and all(o.result.state.winner=='us' for o in lines)
assert all(o.result.line[0]=='Blue-Eyes White Dragon' and 'directly' in o.result.line[-1] for o in lines)
# Replay the same trade and deliberately pass the remaining direct attack.
# The general branch search must rediscover the kill and confirm both draws.
winning=m._turn_plan(lines[0])
for j,(ids,labels,menu) in enumerate(winning[2:],2):
    if menu[0]=='battle' and any(o[0] in ids and o[1]=='attack' for o in menu[-1]):
        skip=next(o[0] for o in menu[-1] if o[1] in ('to_end','to_main2'))
        break
else:
    raise AssertionError('no direct attack fork')
trade=(*winning[:j],((skip,),labels,menu))
missed=[w.rollout(m.replace(moves[0],first_ids=trade,rollout=d)) for d in (0,1)]
assert all(m._complete(o) and not o.result.state.winner for o in missed)
keys={moves[0].candidate:{(d,('passive',())) for d in (0,1)}}
assert m.run_now(m._branch_search(moves,missed,'break',keys,simulate))
assert all(o.result.state.winner=='us' for o in missed)
target=m.replace(clash,key='trade-target',prefix=clash.prefix+(moves[0].first,))
p=w.snapshot(target).pending.prompt
target_job=m.replace(target,first=p.encode((0,)),first_ids=('o0',),playout=False,candidate=0,opponent='break:passive',horizon='end_of_turn')
targets=[w.rollout(m.replace(target_job,rollout=d,opponent='break:'+s)) for d in (0,1) for s in ('passive',*m._orders)]
m.run_now(m._recheck(NS(_request_kind='select_card'),[target_job],targets,'break',simulate))
assert all(o.result.state.winner=='us' for o in targets)

# No.38 intercepts the first spell. After that Lightning can discard
# Grapha to clear No.38 instead of discarding a normal monster.
dw=game([10667321,89631139]*2+[24094653],[34230233,93554166,70368879],'bait',4000,0)
one,two=dw.config.teams
deck=one.duelists[0].model_copy(update=dict(extra=(63767246,)))
one=one.model_copy(update=dict(duelists=(deck,)))
dw=m.replace(dw,config=dw.config.model_copy(update=dict(teams=(one,two))))
for _ in range(42):
    p=w.snapshot(dw).pending.prompt
    if p.player and p.kind=='idle':break
    j=0
    if p.kind=='idle':
        j=next(x.index for k in ('spsummon','activate','sset','to_end') for x in p.options if x.kind==k and (k not in ('activate','sset') or x.card.code==(10667321 if k=='activate' else 24094653)))
    if p.kind=='select_card':j=(next(x.index for x in p.options if x.card.code==89631139),)
    if p.kind=='select_place':j=(0,)
    dw=m.replace(dw,key=dw.key+'x',prefix=dw.prefix+(p.encode(j),))
spells=[m.replace(dw,first=p.encode(x.index),first_ids=(m.option_id(x.index),),playout=False,candidate=x.index,opponent='break:passive',horizon='end_of_turn',hide=False) for x in p.options if x.kind=='activate']
samples=[w.rollout(m.replace(t,rollout=d,opponent='break:'+s)) for t in spells for d in (0,1) for s in ('passive',*m._orders)]
chosen=m.run_now(m._recheck(NS(_request_kind='idle'),spells,samples,'break',simulate))
assert len(spells)==2 and len(samples)==16
best=max(m._draw_scores(samples),key=m._risk_rank)
assert best.result.candidate in chosen and best.result.state.theirs.lp==4000
assert not best.result.state.theirs.monsters and not best.result.state.theirs.spell_traps
assert best.result.line[:2]==['Activate Dark World Lightning','Grapha, Dragon Lord of Dark World']
chains=[]
absorb_bait=m._Rollout._absorb
def record_bait(self,step):
    chains.extend((e.triggering_controller,e.code) for e in step.messages if isinstance(e,m._msg.Chaining))
    return absorb_bait(self,step)
m._Rollout._absorb=record_bait
try:
    bait=next(t for t in spells if t.candidate==best.result.candidate)
    replay=w.rollout(m.replace(bait,first_ids=chosen[bait.candidate]))
finally:
    m._Rollout._absorb=absorb_bait
assert m._complete(replay) and not replay.result.state.theirs.monsters
assert chains[:4]==[(1,70368879),(0,63767246),(1,93554166),(1,34230233)],chains
print('Lightning',best.result.line[:2],flush=True)
strong=result(0,0,same,winner='them').result.state
object.__setattr__(strong,'_resistance',11999)
weak=result(1,0,same,winner='them').result.state
safe=result(1,0,same).result.state
assert m._survival_points([weak]*7+[safe])>m._survival_points([strong]*8)

def setup_prompt(cards,extra,goal,key):
    t=game([],cards,key,8000,1,extra)
    for _ in range(36):
        p=w.snapshot(t).pending.prompt
        if p.kind==goal: return t,p
        j=0
        if p.kind=='idle':
            j=next(o.index for k in ('spsummon','activate','summon') for o in p.options if o.kind==k)
        if p.kind=='select_card':j=(0,)
        if p.kind=='select_place':j=(0,)
        t=m.replace(t,key=t.key+'x',prefix=t.prefix+(p.encode(j),))
    raise AssertionError(goal)
def jobs_for(t,p):
    return [m.replace(t,first=p.encode(x.index),first_ids=(m.option_id(x.index),),playout=False,candidate=x.index,opponent='build:passive',horizon='end_of_turn',hide=False) for x in p.options]
cases=[([93490856,20001443],(84815190,),'select_unselect','long'),([78868119,21565445]+[46986414]*5+[99243014],(33467872,),'option','diva'),([72776252]+[46986414]*5+[39354437],(),'effect_yn','ice')]
for spec in cases:
    t,p=setup_prompt(*spec)
    jobs=jobs_for(t,p)
    base=[w.rollout(m.replace(task,rollout=d,opponent='build:'+s)) for task in jobs
          for s in ('passive',*m._orders) for d in (0,1)]
    assert all(m._complete(o) for o in base)
    if p.kind=='select_unselect':
        intent=(2,'Special Summon Baronne de Fleur')
        req=NS(turn=2,prompt='Select the card(s) to use as Synchro Material',
               options=[NS(id='o0',kind='card',label='Swordsoul Token'),NS(id='o1',kind='finish',label='Cancel')])
        def check_cancel(go,stop,prior=()):
            scores={0:go,1:stop}
            m._material_scores(req,[('o0',),('o1',)],scores,set(),[o.result for o in base],intent,prior)
            return scores[1]
        assert check_cancel(5453,6962)<5453 and check_cancel(-1000000,0)==0
        def fresh_cancel(go,stop):
            scores={0:go,1:stop}
            m._material_scores(req,[('o0',),('o1',)],scores,set(),[],intent,())
            return scores[1]
        # Tellarknight step 226: a 400-point edge must not undo the chosen summon.
        assert fresh_cancel(392.4,791.5)<392.4
        assert fresh_cancel(0,2000)==2000
        assert fresh_cancel(-1000000,0)==0
        req.options[1].label='Finish'
        assert check_cancel(5453,6962,[intent])==6962
        before=m._risk_rank(m._draw_scores(base)[0])
        m.run_now(m._selection_search(jobs,base,'build',simulate))
        after=m._draw_scores(base)[0]
        assert m._risk_rank(after)>=before and after.result.state.ours.monsters
    else:
        m.run_now(m._selection_search(jobs,base,'build',simulate))
        best=max(m._draw_scores(base),key=m._risk_rank)
        assert best.result.candidate==0
        if p.kind=='option':
            assert best.result.line[:2]==['Normal Summon Deep Sea Diva','Yes']
        else:
            assert best.result.state.ours.hand>base[-1].result.state.ours.hand
    print('continuation',spec[-1],base[0].result.line[:3],flush=True)

ice=game([20001443],[39354437,53742162],'erosion',8000,1)
summoned=False
for _ in range(50):
    p=w.snapshot(ice).pending.prompt
    if summoned and p.kind=='chain' and p.player==1 and any(x.card and x.card.code==53742162 for x in p.options):break
    j=0
    if p.kind=='idle':
        summoned=not p.player
        j=next(x.index for k in ('summon','sset','to_end') for x in p.options if x.kind==k)
    if p.kind=='select_place':j=(0,)
    if p.kind=='chain':j=next(x.index for x in p.options if x.kind=='pass')
    ice=m.replace(ice,key=ice.key+'x',prefix=ice.prefix+(p.encode(j),))
trap=jobs_for(ice,p)[0]
yes,no=[w.rollout(m.replace(trap,opponent='react:passive+'+s)) for s in ('yes','no')]
assert yes.result.line[0]=='Yes' and no.result.line[0]=='No'
confirmed=w.rollout(m.replace(trap,first_ids=m._turn_plan(yes),opponent='react:passive+no'))
assert m._complete(confirmed) and confirmed.result.line[0]=='Yes'

# On the opponent's turn, Mirror Force saves the blocker and the LP that the
# same attack would otherwise take. Inspect only the opponent's actual turn.
guard=game([5053103],[88819587,44095762],'defend-board',8000,1)
for _ in range(70):
    p=w.snapshot(guard).pending.prompt
    if p.kind=='chain' and p.player==1 and any(o.card and o.card.code==44095762 for o in p.options):
        break
    j=0
    if p.kind=='idle':
        order=('summon','sset','to_end') if p.player else ('summon','to_battle','to_end')
        j=next(o.index for k in order for o in p.options if o.kind==k)
    elif p.kind=='chain':
        j=next(o.index for o in p.options if o.kind=='pass')
    elif p.kind=='battle':
        j=next(o.index for o in p.options if o.kind=='attack')
    elif p.kind in ('select_place','select_card'):
        j=(p.options[0].index,)
    guard=m.replace(guard,key=guard.key+'x',prefix=guard.prefix+(p.encode(j),))
assert p.kind=='chain' and p.player==1
responses=[w.rollout(m.replace(job,opponent='react:passive',horizon='end_of_turn')) for job in jobs_for(guard,p)]
assert len(responses)==2 and all(m._complete(o) and not o.result.state.winner for o in responses)
safe=min(responses,key=lambda o:-o.result.state.ours.lp)
lost=next(o for o in responses if o is not safe)
assert safe.result.state.ours.monsters and not lost.result.state.ours.monsters
assert m._risk_rank(safe)>m._risk_rank(lost)
print('defense preserves board and LP', safe.result.state.ours.lp, lost.result.state.ours.lp, flush=True)

# Solemn Judgment must prefer stopping a summon even when passing leaves
# more LP this turn. Use a single small attacker to isolate that tradeoff.
judge=game([5053103],[46986414,41420027],'defend-summon',8000,1)
for _ in range(70):
    p=w.snapshot(judge).pending.prompt
    if p.kind=='chain' and p.player==1 and any(o.card and o.card.code==41420027 for o in p.options):
        break
    j=0
    if p.kind=='idle':
        order=('sset','to_end') if p.player else ('summon','to_end')
        j=next(o.index for k in order for o in p.options if o.kind==k)
    elif p.kind=='chain':
        j=next(o.index for o in p.options if o.kind=='pass')
    elif p.kind in ('select_place','select_card'):
        j=(p.options[0].index,)
    judge=m.replace(judge,key=judge.key+'x',prefix=judge.prefix+(p.encode(j),))
assert p.kind=='chain' and p.player==1
answers={x.kind:w.rollout(m.replace(job,opponent='react:passive'))
         for x,job in zip(p.options,jobs_for(judge,p))}
stop,allow=answers['activate'],answers['pass']
assert all(m._complete(o) and not o.result.state.winner for o in answers.values())
st,go=stop.result.state,allow.result.state
assert st.ours.lp<go.ours.lp and len(st.theirs.monsters)<len(go.theirs.monsters)
assert st._development<go._development
assert m._risk_rank(stop)>m._risk_rank(allow)
print('defense stops summon despite LP cost',st.ours.lp,go.ours.lp,flush=True)

upstart=game([], [70368879],'upstart-recovery',8000,0)
for _ in range(30):
    p=w.snapshot(upstart).pending.prompt
    if p.kind=='idle' and p.player==1:
        break
    j=next(o.index for o in p.options if o.kind in ('pass','to_end'))
    upstart=m.replace(upstart,key=upstart.key+'x',prefix=upstart.prefix+(p.encode(j),))
answers={x.kind:w.rollout(m.replace(job,opponent='break:passive'))
         for x,job in zip(p.options,jobs_for(upstart,p))
         if x.kind=='to_end' or x.kind=='activate' and x.card.code==70368879}
draw,skip=answers['activate'],answers['to_end']
assert all(m._complete(o) and not o.result.state.winner for o in answers.values())
st,go=draw.result.state,skip.result.state
assert st.theirs.lp==go.theirs.lp+1000 and st._enemy_healed==1000 and st._own_draws==1
assert m._risk_rank(draw)>m._risk_rank(skip)
print('Upstart Goblin: successful draw beats passing',st.theirs.lp,go.theirs.lp,flush=True)

# Play to completion without committing to a live host. Feed every actual
# turn boundary, bypassing the normal search checkpoint only in this test.
from types import FunctionType
stock_absorb = getattr(m, '_absorb_base', m._Rollout._absorb)
continuous = FunctionType(stock_absorb.__code__,dict(m.__dict__, NewTurn=()))

def play(self, step):
    for msg in step.messages:
        if isinstance(msg, m.NewTurn):
            self.turn_team = msg.player
            self._turn_start_lp()
    return continuous(self,step)

def matches():
    import time
    start=time.monotonic()
    before=m._Rollout._absorb
    m._Rollout._absorb=play
    try:
        for i in range(16):
            decks = [[69247929,91152256,11091375,44095762,5318639,89631139],
                     [49881766,77542832,53129443,83764718,20932152,46986414]]
            if i>=8: decks.reverse()
            t=game(*decks, 'auto'+str(i),4000,i%2)
            t=m.replace(t,hide=False,opponent=('passive','v5_body','break','v5_effect')[(i//2)%4],
                        rollout=i, max_decisions=600)
            r=w.rollout(t).result
            print(i,r.error,r.state.winner if r.state else None,r.state.decisions if r.state else 0)
            sys.stdout.flush()
            assert not r.error and r.state and r.state.winner
    finally:
        m._Rollout._absorb=before
    print('seconds',time.monotonic()-start)
matches()

# Opponent model: Dark Hole on an empty enemy field only clears its own cards.
from ygo_host.duel.sim_opponent import _wasted_wipe
from ygo_host.duel.sim_opponent import Location
lua_index()
saved_wipes=lua_index.wipes
lua_index.wipes=frozenset({53129443})
class _Field:
    def __init__(self,cards): self.cards=cards
    def _card(self,player,zone,seq): return self.cards.get((player,zone,seq))
hole=NS(kind='activate',card=NS(code=53129443,controller=1,location=Location.HAND))
assert _wasted_wipe(_Field({}),hole)
assert not _wasted_wipe(_Field({(0,Location.MZONE,2):object()}),hole)
assert not _wasted_wipe(_Field({(0,Location.SZONE,1):object()}),hole)
assert not _wasted_wipe(_Field({}),NS(kind='activate',card=NS(code=12580477,controller=1,location=Location.HAND)))
assert not _wasted_wipe(_Field({}),NS(kind='summon',card=hole.card))
lua_index.wipes=saved_wipes
print('wipe ok')

# Own-turn rollouts stop at our end phase and score that board.
seen = []
base_choice = m._Rollout._their_choice
def watch(self, d):
    if self.turn_team != self.team and d.prompt.kind == 'idle':
        seen.append(d.prompt.kind)
    return base_choice(self, d)
m._Rollout._their_choice = watch
try:
    o = w.rollout(game([], [20932152], 'own-end', 8000, 1))
finally:
    m._Rollout._their_choice = base_choice
st = o.result.state
assert not o.result.error and st.horizon_reached and st.winner is None
assert not seen and not hasattr(st, '_forecast')
print('own end ok', o.result.line)


# Four unique pieces are progress. A duplicate cannot stand in for the fifth.
pieces = (33396948,7902349,70903634,44519536)
for full in (False, True):
    deck = TeamConfig(duelists=(DeckList(main=(46986414,)*12 +
                    (8124921 if full else pieces[0],46986414,55144522,*pieces)),))
    task = game([],[],'exodia-'+str(full))
    task = m.replace(task,config=task.config.model_copy(update=dict(teams=(task.config.teams[0],deck))),
                     hide=False,opponent='build:passive')
    prompt=w.snapshot(task).pending.prompt
    pick=next(o for o in prompt.options if o.kind=='activate' and o.card.code==55144522)
    hold=next(o for o in prompt.options if o.kind=='to_end')
    def run_exodia(option):
        return w.rollout(m.replace(task,playout=False,first=prompt.encode(option.index),
                                   first_ids=(m.option_id(option.index),)))
    keep,draw=run_exodia(hold),run_exodia(pick)
    assert m._complete(keep) and m._complete(draw), (keep.result,draw.result)
    assert keep.result.state._special_win==2400 and keep.result.state.winner is None
    if full:
        assert draw.result.state.winner=='us' and m._risk_rank(draw)>m._risk_rank(keep)
        verified=w.rollout(m.replace(task,forced=draw.responses))
        assert m._complete(verified) and verified.result.state.winner=='us'
    else:
        assert draw.result.state.winner is None and draw.result.state._special_win==2400

# Starting on the opponent's turn allows responses but no next-turn plays.
turns=[]
original=m._Rollout._our_choice
def own_prompt(self,decision):
    turns.append(self.turn_team)
    return original(self,decision)
m._Rollout._our_choice=own_prompt
try:
    for trial in (0,1):
        task=m.replace(game([55144522,70368879],[14558127,20932152], 'react-stop',first=0),
                       rollout=trial,opponent='react:passive',horizon='next_turn')
        react=w.rollout(task)
        assert m._complete(react) and not hasattr(react.result.state,'_forecast')
        verified=w.rollout(m.replace(task,forced=react.responses))
        assert m._complete(verified) and verified.responses==react.responses
finally:
    m._Rollout._our_choice=original
assert turns and set(turns)=={0}
print('current-turn boundaries and Exodia verified')
