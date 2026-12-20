"""Isolated game-Python process. One engine and one search agent per seat."""
import marshal
import os
import sys
import time
import types
import zlib
import _struct
import _frozen_importlib as bootstrap

sys.modules['struct'] = _struct
internal = sys._MEIPASS = sys.path[1]
binary = sys.stdin.buffer.readline().strip().decode()
image = open(binary, 'rb').read()
start = image.rindex(b'PYZ\0')
entries = dict(marshal.loads(image[start+int.from_bytes(image[start+8:start+12], 'big'):]))


class Archive:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in entries:
            return bootstrap.spec_from_loader(fullname, self, is_package=bool(entries[fullname][0]))

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        pkg, offset, size = entries[module.__name__]
        base = os.path.join(internal, *module.__name__.split('.'))
        module.__file__ = os.path.join(base, '__init__.py') if pkg else base + '.py'
        if pkg:
            module.__path__ = [base]
        exec(marshal.loads(zlib.decompress(image[start+offset:start+offset+size])), module.__dict__)


sys.meta_path.insert(0, Archive())
import json
config = json.loads(sys.stdin.buffer.readline())
plus = config['plus']
import ygo_engine.paths as paths
paths.REPO_ROOT = paths.Path(config['runtime'])
paths.cdb_dir = lambda: paths.Path(config['db'])
paths.library_path = lambda: paths.Path(internal)/'ygo_res/vendor/build/ocgcore.dll'
import ygo_host.duel.simulator as m
from ygo_engine.config import DeckList, TeamConfig
from ygo_ai.search.agent import SearchAgent

if plus:
    from ygo_ai.search.simulator import lua_index
    sys._MEIPASS = os.path.dirname(binary)
    if not lua_index():
        raise RuntimeError('Lua index unavailable')
    sys._MEIPASS = internal

profile = None
if config.get('profile'):
    from contextlib import contextmanager
    from functools import wraps
    from ygo_ai.search import agent as agent_module, evaluate as evaluation
    from ygo_engine.duel import CoreDuel
    from ygo_host.duel import ai_bridge

    @contextmanager
    def span(bucket):
        start = time.perf_counter_ns()
        profile['stack'].append(0)
        try:
            yield
        finally:
            elapsed = time.perf_counter_ns()-start
            own = elapsed-profile['stack'].pop()
            if profile['stack']:
                profile['stack'][-1] += elapsed
            totals = profile['ns']
            totals[bucket] = totals.get(bucket,0)+own

    def instrument(owner, name, bucket, count=None):
        original = getattr(owner,name)
        @wraps(original)
        def measured(*args, **kwargs):
            if profile is None:
                return original(*args, **kwargs)
            if count:
                counts = profile['counts']
                counts[count] = counts.get(count,0)+1
            with span(bucket):
                return original(*args, **kwargs)
        setattr(owner,name,measured)

    for name,bucket,count in [
            ('rollout','rollout_other',None), ('snapshot','snapshot','snapshot'),
            ('_core_snapshot','snapshot','snapshot_miss'),
            ('_harness_snapshot','snapshot','snapshot_miss'), ('core','core_init','core_init')]:
        instrument(m._Worker,name,bucket,count)
    instrument(CoreDuel,'_run','core_progress')
    instrument(CoreDuel,'load_script','lua_load')
    for name,bucket in [
            ('_sim_state','state'), ('_respond','respond'), ('_absorb','absorb'),
            ('_our_choice','our_choice'), ('_their_choice','their_choice'),
            ('_zone','zone_queries'), ('_load','rollout_load'),
            ('_request','request_other'), ('_pick','pick_other'),
            ('_zone_choice','zone_choice')]:
        if hasattr(m._Rollout,name):
            instrument(m._Rollout,name,bucket)
    for owner,name,bucket in [
            (m,'_board','board_query'), (m,'mask_duel_view','mask_view'),
            (m,'with_known','known_cards'), (m,'to_request','bridge_other'),
            (m,'_base_pick','base_pick'), (ai_bridge,'board_text','board_text'),
            (m.PromptBuilder,'build','build_menu'), (m.DuelState,'reconcile','reconcile'),
            (m.DuelState,'full_view','full_view'), (m.DuelState,'deck_list','deck_list'),
            (m.DuelState,'ref','card_ref')]:
        if hasattr(owner,name):
            instrument(owner,name,bucket)
    for module in (evaluation,m,agent_module):
        if hasattr(module,'evaluate'):
            instrument(module,'evaluate','score')

# Preserve ordinary scoring and search, without starting the host's worker pool.
worker, simulation = m._Worker(), m._Worker()
async def local_run(self, tasks, budget):
    end = min(time.monotonic() + budget.time_cap_s, self._deadline)
    answers = []
    fixed = config.get('fixed_work')
    work = tasks[:self.work_left] if fixed else tasks
    for task in work:
        if not fixed and time.monotonic() >= end:
            break
        answers.append(simulation.rollout(task))
    if profile is not None:
        for output in answers:
            r = output.result
            status = ('error' if r.error or r.state is None else
                      'complete' if r.state.winner is not None or r.state.horizon_reached else 'partial')
            counts = profile['counts']
            counts[status] = counts.get(status,0)+1
    self.work_left -= len(answers)
    self.batches.append((len(tasks), len(answers)))
    return answers


if plus:
    m._base_run = local_run
else:
    m.ReplaySimulator._run = local_run
base = m._absorb_base if plus else m._Rollout._absorb
continuous = types.FunctionType(base.__code__, dict(vars(m), NewTurn=()))


def emit(**data):
    print('@' + json.dumps(data, separators=(',', ':')), flush=True)


class Player(SearchAgent):
    async def decide(self, request):
        if config.get('profile') and config.get('fixed_work'):
            # Freeze scheduler time, not its budget values: extending a fast
            # budget above one second would enable additional search branches.
            original_clock = m.time
            started = time.monotonic()
            class ReplayClock:
                def monotonic(self):
                    return started

                def __getattr__(self, name):
                    return getattr(original_clock,name)
            m.time = ReplayClock()
            try:
                return await super().decide(request)
            finally:
                m.time = original_clock
        if config.get('fixed_work') and plus:
            sim._deadline = time.monotonic()+3600
            sim._forks, sim._replies = 0, []
            return await m._decide(self, request)
        return await super().decide(request)

    async def _adopt_line(self, *args, **kwargs):
        answer = await super()._adopt_line(*args, **kwargs)
        if answer is not None:
            self.line_adopted = True
        return answer

    def _hold_back(self, request, options, scores, wins, results):
        super()._hold_back(request, options, scores, wins, results)
        self.scores = [(list(options[i]), value if config.get('profile') else round(value, 1))
                       for i, value in scores.items()
                       if 0 <= i < len(options) and abs(value) < 1e10]
        if config.get('metrics_only'):
            return
        from ygo_ai.search.evaluate import explain
        self.traces = [
            dict(ids=list(options[r.candidate]), sample=r.rollout, line=list(r.line[:16]),
                 terms=explain(r.state), complete=bool(r.state.winner or r.state.horizon_reached))
            for r in results if not r.error and r.state and 0 <= r.candidate < len(options)
        ][:24]


class ObservedSimulator(m.ReplaySimulator):
    def planned(self, *args, **kwargs):
        ids = super().planned(*args, **kwargs)
        self.planned_ids = ids
        return ids


def card(c):
    if c:
        ref = c['card'] or {}
        return [ref.get('base_code') or ref.get('code'), ref.get('name'), c['attack'], c['defense'],
                c['position'], c['face_down'], len(c['overlay'] or []), c['negated']]


def board(state):
    v = state.full_view().model_dump(mode='json')
    sides = []
    for team in range(2):
        s, d = v['sides'][team], v['duelists'][team]
        sides.append(dict(lp=v['team_lp'][team], deck=d['deck_count'], extra=len(d['extra']),
                          extraCards=list(map(card,d['extra'])),
                          hand=list(map(card, d['hand'])), monsters=list(map(card, s['monsters'])),
                          spells=list(map(card, s['spell_traps'])), field=card(s['field_spell']),
                          grave=list(map(card, s['graveyard'])), banished=list(map(card, s['banished']))))
    return dict(sides=sides, turn=v['turn'], phase=v['phase'], active=int(v['turn_player']=='ai'),
                chain=[x['card']['name'] for x in v['chain'] if x.get('card')])


class Match(m._Rollout):
    def _absorb(self, step):
        for msg in step.messages:
            if isinstance(msg, m.NewTurn):
                self.turn_team = msg.player
                self._turn_start_lp()
        return continuous(self, step)

    def _request(self, built):
        self.built = built
        return super()._request(built)

    def _pick(self, request):
        global profile
        sim.observe(request.request_id, tuple(self.responses), m.response_encoder(self.builder, self.built, None))
        agent.scores = []
        agent.traces = []
        agent.line_adopted = False
        sim.planned_ids = None
        sim.batches = []
        sim.work_left = config.get('fixed_work') or 0
        before = time.monotonic()
        sim._deadline = before + 9.35
        measurement = None
        if config.get('profile'):
            profile = dict(stack=[],ns={},counts={})
            try:
                with span('search_other'):
                    answer = m.run_now(agent.decide(request))
                measurement = dict(ns=profile['ns'],counts=profile['counts'])
            finally:
                profile = None
        else:
            answer = m.run_now(agent.decide(request))
        source = ('new_line' if agent.line_adopted else
                  'cached_line' if sim.planned_ids and list(sim.planned_ids)==list(answer.option_ids) else
                  'scored' if agent.scores else 'fallback')
        if config.get('metrics_only'):
            self.action = dict(source=source, batches=sim.batches,
                               ms=round((time.monotonic()-before)*1000))
            if measurement is not None:
                self.action['profile'] = measurement
                self.action['scores'] = agent.scores
            return list(answer.option_ids), answer.value
        names = {o.id:o.label for o in request.options}
        def label(ids):
            return ' + '.join(names.get(i,i) for i in ids)
        self.action = dict(label=label(answer.option_ids) or str(answer.value or request.kind),
                           forks=getattr(sim,'_forks',0), replies=getattr(sim,'_replies',[]),
                           source=source,traces=agent.traces,
                           batches=sim.batches,
                           scores=[[label(ids), score] for ids,score in agent.scores],
                           ms=round((time.monotonic()-before)*1000))
        return list(answer.option_ids), answer.value

    def _our_choice(self, decision):
        self.action = None
        choice = super()._our_choice(decision)
        frame = None
        if self.action:
            frame = (dict(self.action,team=self.team) if config.get('metrics_only') else
                     dict(board(self.state), **self.action, team=self.team))
        emit(step=len(self.responses), kind=decision.prompt.kind, choice=choice, frame=frame)
        if config.get('compare'):
            override = json.loads(sys.stdin.buffer.readline())
            if isinstance(override,list):
                override = tuple(override)
            if override != choice:
                sim.commit(None)
                return override
        return choice

    def _their_choice(self, decision):
        emit(step=len(self.responses), kind=decision.prompt.kind, wait=True)
        value = json.loads(sys.stdin.buffer.readline())
        return tuple(value) if isinstance(value,list) else value


lp = config['lp']
teams = tuple(TeamConfig(duelists=(DeckList(main=tuple(d['main']),extra=tuple(d['extra'])),),
                         starting_lp=lp) for d in config['decks'])
duel = m.DuelConfig(teams=teams, seed=config['seed'], first_team=0, shuffle_decks=True)
setup = m.SeatSetup(dict(p1='A',ai='B'),(lp,lp),lp,solo='p1')
task = m.RolloutTask('watch',duel,setup,config['seat'],(),b'',m.RolloutPolicy(),0,
                     playout=True,hide=False,max_decisions=800)
snap = worker.snapshot(task)
core = worker.core(snap.core_config or duel)
try:
    match = Match(worker, task, snap, core)
    sim = ObservedSimulator(config=duel,setup=setup,seat=task.seat,policy=task.policy,
                            pool=m.InlinePool(),native=False)
    budget = dict(fast=m.SearchBudget(playouts=0,rollouts_per_candidate=1,time_cap_s=1),
                  normal=m.SearchBudget(playouts=6,rollouts_per_candidate=2,time_cap_s=7,line_cap_s=9),
                  full=None)[config['speed']]
    if config.get('fixed_work') and not config.get('profile'):
        budget = budget.model_copy(update=dict(time_cap_s=3600,line_cap_s=3600))
    agent = Player(match.bot,budget=budget)
    agent.attach_simulator(sim)
    result = match.run().result
    if result.error:
        raise RuntimeError(result.error)
    winner = {'us':match.team,'them':1-match.team,'draw':2,None:3}[result.state.winner]
    emit(winner=winner, final=board(match.state), searched=agent.stats['searched'])
finally:
    core.close()
