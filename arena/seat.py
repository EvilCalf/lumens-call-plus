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
production = config.get('production', False)
if production:
    # The frozen explorer executable is captured as the pipe-worker command
    # at import time. It must be the isolated copy, never the installed host.
    sys.executable = binary
import ygo_engine.paths as paths
paths.REPO_ROOT = paths.Path(config['runtime'])
paths.cdb_dir = lambda: paths.Path(config['db'])
paths.library_path = lambda: paths.Path(internal)/'ygo_res/vendor/build/ocgcore.dll'
import ygo_host.duel.simulator as m
from asyncio import Runner
from ygo_engine.config import DeckList, TeamConfig
from ygo_ai import factory
from ygo_ai.config import AISettings, BackendKind
from ygo_ai.search.agent import SearchAgent
from ygo_ai.search.simulator import attach_simulator
from ygo_ai.types import DuelContext, EnemyProfile, Tier
from ygo_host.duel.runner import AiProfile, HostConfig, default_agent_factory

if config.get('ai_log'):
    # Diagnostics only: the seat log receives the AI's host.log lines.
    import logging
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format='%(message)s')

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
    if config['profile'] == 'core_detail':
        from ygo_engine.duel import OcgDuel
        instrument(OcgDuel,'__init__','native_create','native_create')
        instrument(OcgDuel,'new_card','deal_cards','deal_cards')
        instrument(CoreDuel,'close','core_close','core_close')
        instrument(m._Worker,'cards','card_source')
        # _run_turns starts the core, then consumes the trace before branching.
        run_turns = m._run_turns
        def timed_turns(rollout):
            if profile is None:
                return run_turns(rollout)
            original = rollout.core_trace
            def entries():
                yield from original
                profile['trace_ns'] += time.perf_counter_ns()-before
            rollout.core_trace = entries()
            before = time.perf_counter_ns()
            try:
                return run_turns(rollout)
            finally:
                rollout.core_trace = original
        m._run_turns = timed_turns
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
    end = time.monotonic() + budget.time_cap_s
    answers = []
    fixed = config.get('fixed_work')
    work = tasks[:self.work_left] if fixed else tasks
    for task in work:
        if not fixed and time.monotonic() >= end:
            break
        if profile is not None:
            started = time.perf_counter_ns()
        output = simulation.rollout(task)
        answers.append(output)
        if profile is not None:
            r = output.result
            status = ('error' if r.error or r.state is None else
                      'complete' if r.state.winner is not None or r.state.horizon_reached else 'partial')
            counts = profile['counts']
            counts[status] = counts.get(status,0)+1
            if status == 'error':
                reason = ' '.join(str(r.error).split())[:120] if r.error else 'missing state'
                errors = profile['errors']
                errors[reason] = errors.get(reason,0)+1
                elapsed = profile['error_ns']
                elapsed[reason] = elapsed.get(reason,0) + (time.perf_counter_ns()-started)
    self.work_left -= len(answers)
    self.batches.append((len(tasks), len(answers)))
    if not fixed and len(answers) < len(tasks):
        self.stats['cap_hits'] += 1
        return None
    return answers


base = m._Rollout._absorb
# Profiling can wrap the stock method in a closure. The continuous match
# needs the original bytecode, not the wrapper that delegates to it.
base = getattr(base,'__wrapped__',base)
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
    async def _run(self, tasks, budget):
        if config.get('fixed_work') or config.get('profile'):
            return await local_run(self, tasks, budget)
        outputs = await super()._run(tasks, budget)
        self.batches.append((len(tasks),len(outputs or ())))
        return outputs

    def planned(self, *args, **kwargs):
        ids = super().planned(*args, **kwargs)
        self.planned_ids = ids
        return ids

    async def _run_native(self, tasks, budget):
        if not production:
            return await super()._run_native(tasks,budget)
        self.native_sample['calls'] += 1
        self.native_sample['tasks'] += len(tasks)
        outputs=await super()._run_native(tasks,budget)
        self.native_sample['outputs'] += len(outputs or ())
        self.native_sample['usable'] += sum(
            bool(o.ours and o.result.state and not o.result.error) for o in outputs or ())
        return outputs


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
        boundary = False
        for msg in step.messages:
            if isinstance(msg, m.NewTurn):
                self.turn_team = msg.player
                self._turn_start_lp()
                if config.get('branch') and len(self.responses) > config['replay']:
                    self.transitions = getattr(self,'transitions',0)+1
                    boundary = self.transitions >= config['branch']['transitions']
        return continuous(self, step) or boundary

    def _request(self, built):
        self.built = built
        return super()._request(built)

    def _pick(self, request):
        global profile
        sim.observe(request.request_id, tuple(self.responses), m.response_encoder(self.builder, self.built, None))
        if len(self.responses) < config.get('replay',0):
            # The recorded response overrides this cheap rollout pick in _our_choice.
            self.action = dict(label='replay',source='prefix',scores=[],batches=[],ms=0)
            return super()._pick(request)
        policy = config.get('policy')
        if policy and request.kind == 'idle' and len(request.options) > 1:
            import math, random
            if not hasattr(self, 'policy_rng'):
                self.policy_rng = random.Random(config['seed']*2+self.team)
            view = board(self.state)
            own = view['sides'][self.team]
            other = view['sides'][1-self.team]
            context = [view['phase'], min(view['turn'],5), len(own['hand']),
                       sum(map(bool,own['monsters'])), sum(map(bool,other['monsters'])),
                       own['lp'] < other['lp']]
            features = []
            for option in request.options:
                kind = str(option.kind)
                code = (option.details or {}).get('code',0)
                features.append([kind, f'{kind}@{code}'] +
                                [f'{kind}/{i}/{v}' for i,v in enumerate(context)])
            logits = [sum(policy['weights'].get(k,0.) for k in row) for row in features]
            peak = max(logits)
            probs = [math.exp(v-peak) for v in logits]
            index = self.policy_rng.choices(range(len(probs)), weights=probs)[0]
            option = request.options[index]
            self.action = dict(label=option.label,source='policy',scores=[],batches=[],ms=0,
                               rl=dict(features=features,index=index))
            sim.commit(None)
            return [option.id], None
        branch = config.get('branch')
        if branch and branch.get('route') and self.team==branch['team']:
            n=getattr(self,'reference_moves',0)
            if n<len(branch['route']):
                move=branch['route'][n]
                labels=[o.label for o in request.options]
                if labels!=move['options'] or request.kind!=move.get('kind',request.kind):
                    raise ValueError(f'reference route menu changed at move {n+1}')
                option=request.options[move['index']]
                self.reference_moves=n+1
                self.action=dict(label=option.label,source='forced',options=labels,scores=[],batches=[],ms=0)
                return [option.id],None
        if branch and len(self.responses) == config['replay']:
            labels = [o.label for o in request.options]
            if labels != branch['options'] or self.team != branch['team']:
                raise ValueError('branch menu or seat changed')
            if branch['index'] is not None:
                option = request.options[branch['index']]
                self.action = dict(label=option.label,source='forced',options=labels,
                                   scores=[],batches=[],ms=0)
                return [option.id], None
        player.scores = []
        player.traces = []
        player.line_adopted = False
        sim.planned_ids = None
        sim.batches = []
        if production:
            sim.native_sample=dict(calls=0,tasks=0,outputs=0,usable=0)
        sim.work_left = config.get('fixed_work') or 0
        before = time.monotonic()
        cap_hits = sim.stats['cap_hits']
        measurement = None
        if config.get('profile'):
            profile = dict(stack=[],ns={},counts={},errors={},error_ns={},trace_ns=0)
            try:
                with span('search_other'):
                    answer = runner.run(agent.decide(request))
                measurement = {k:profile[k] for k in ('ns','counts','errors','error_ns','trace_ns')}
            finally:
                profile = None
        else:
            answer = runner.run(agent.decide(request))
        source = ('new_line' if player.line_adopted else
                  'cached_line' if sim.planned_ids and list(sim.planned_ids)==list(answer.option_ids) else
                  'scored' if player.scores else 'fallback')
        limit = ('deadline' if sim.stats['cap_hits'] > cap_hits else
                 'budget' if config.get('fixed_work') and sim.work_left <= 0 else None)
        reason = None
        if source == 'fallback':
            reason = ('single_option' if len(request.options) <= 1 else
                      'not_searched' if not sim.batches else
                      'no_result' if not any(done for _,done in sim.batches) else
                      limit or 'no_score')
        if config.get('metrics_only'):
            self.action = dict(source=source, limit=limit, reason=reason, batches=sim.batches,
                               ms=round((time.monotonic()-before)*1000))
            if measurement is not None:
                self.action['profile'] = measurement
                self.action['scores'] = player.scores
            return list(answer.option_ids), answer.value
        names = {o.id:o.label for o in request.options}
        def label(ids):
            return ' + '.join(names.get(i,i) for i in ids)
        self.action = dict(label=label(answer.option_ids) or str(answer.value or request.kind),
                           source=source,limit=limit,reason=reason,traces=player.traces,
                           options=[o.label for o in request.options],
                           batches=sim.batches,
                           scores=[[label(ids), score] for ids,score in player.scores],
                           ms=round((time.monotonic()-before)*1000))
        if production:
            self.action['native']=sim.native_sample
            self.action['legal']=set(answer.option_ids)<=names.keys()
            self.action['ai']=dict(version='plus' if plus else 'original',
                                   backend=type(pool.executor).__name__, **bot_info)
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
own = config['decks'][0 if config['seat']=='p1' else 1]
tier = Tier(own.get('tier', Tier.BOSS))
name = own.get('name', 'YDK')
host_config = HostConfig(content_dir=paths.Path(config['content_dir']),
                         ai=AISettings(backend=BackendKind.SEARCH))
make_agent = default_agent_factory(host_config, duel.seed, own.get('id', ''), solo=True)
# Let the game build its search backend and scripted fallback.
factory.SearchAgent = Player
try:
    agent = make_agent(AiProfile(tier=tier.value), None)
finally:
    factory.SearchAgent = SearchAgent
player = next(candidate.agent for candidate in agent.chain if isinstance(candidate.agent, Player))
policy = agent.rollout_policy
script = getattr(player.bot, 'script', None)
bot_info = dict(tier=policy.tier.value, deck=own.get('id'),
                profile=policy.profile.deck_id if policy.profile else None,
                script=script.__name__ if script else None)
task = m.RolloutTask('watch',duel,setup,config['seat'],(),b'',policy,0,
                     playout=True,hide=False,max_decisions=config.get('max_decisions',800))
snap = worker.snapshot(task)
core = worker.core(snap.core_config or duel)
runner, pool = Runner(), None
try:
    match = Match(worker, task, snap, core)
    if production:
        pool = m.host_pool()
        if type(pool.executor).__name__ != 'PipeExecutor':
            raise RuntimeError('spectator requires an isolated PipeExecutor')
        budget, native = None, None
    else:
        pool = m.InlinePool()
        native = False
        budget = dict(fast=m.SearchBudget(playouts=0,rollouts_per_candidate=1,time_cap_s=1),
                      normal=m.SearchBudget(playouts=6,rollouts_per_candidate=2,time_cap_s=7,line_cap_s=9),
                      full=None)[config['speed']]
    sim = ObservedSimulator(config=duel,setup=setup,seat=task.seat,policy=task.policy,
                            pool=pool,native=native)
    if budget is not None:
        if config.get('fixed_work') and not config.get('profile'):
            budget = budget.model_copy(update=dict(time_cap_s=3600,line_cap_s=3600))
        player.budget = budget
    attach_simulator(agent, sim)
    runner.run(agent.start_duel(DuelContext(
        duel_id='watch', enemy=EnemyProfile(name=name, deck_name=name,
                                          strategy=own.get('strategy_summary','')),
        tier=policy.tier, opponents=['A' if config['seat']=='ai' else 'B'], seed=duel.seed)))
    result = match.run().result
    if result.error:
        raise RuntimeError(result.error)
    winner = {'us':match.team,'them':1-match.team,'draw':2,None:3}[result.state.winner]
    emit(winner=winner, final=board(match.state), searched=player.stats['searched'], bot=bot_info)
finally:
    try:
        try:
            runner.run(agent.close())
        finally:
            runner.close()
    finally:
        try:
            if production and pool is not None:
                pool.executor.shutdown()
        finally:
            core.close()
