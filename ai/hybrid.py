# Executed in ygo_host.duel.simulator, including Python workers.
import os as _host_os

def _physical_cores():
    import ctypes as ct
    # RelationProcessorCore (0) returns one variable-size record per core.
    query = ct.windll.kernel32.GetLogicalProcessorInformationEx
    size = ct.c_ulong()
    query(0, None, ct.byref(size))
    if not size.value:
        return 0
    data = ct.create_string_buffer(size.value)
    if not query(0, data, ct.byref(size)):
        return 0
    offset = count = 0
    while offset < size.value:
        length = int.from_bytes(data[offset+4:offset+8], 'little')
        if length < 8 or offset+length > size.value:
            return 0
        count += 1
        offset += length
    return count


def _worker_cap(value, detect):
    if value in tuple('12345678'):
        return int(value)
    try:
        return min(6, detect() or 4)
    except (ImportError, AttributeError, OSError):
        return 4


# host_workers still applies the logical CPU limit and low-memory fallback.
HOST_MAX_WORKERS = _worker_cap(_host_os.getenv('LUMENS_AI_WORKERS'), _physical_cores)

from dataclasses import replace
from ygo_ai.search.simulator import DECISION_TIME_CAP_S, lua_traits, response_value, lua_index
from ygo_ai.search.evaluate import evaluate, power, PROFILES, profile_for, paired
from ygo_host.duel.prompts import option_id
from ygo_host.duel.sim_opponent import _wasted_wipe


_base_pick = _Rollout._pick
_base_init = _Rollout.__init__
_base_choice = _Rollout._their_choice
_base_run = ReplaySimulator._run
_base_rollouts = ReplaySimulator.rollouts


async def _profiled(self, request, *args, **kwargs):
    self._mode = profile_for(request)
    self._handoff = _handoff_options(request) if self._mode=='react' else {}
    self._families = _hand_copies(request)
    self._request_kind = request.kind
    self._evidence=[]
    return await _base_rollouts(self, request, *args, **kwargs)


def _rank(output, mode):
    state = output.result.state
    object.__setattr__(state, '_mode', mode)
    return evaluate(state)


def _menu(request, prompt):
    raw = {option_id(o.index): o for o in prompt.options}
    hand = {}
    for r in raw.values():
        c=r.card
        if c and c.location==Location.HAND and c.code:
            hand.setdefault((c.controller,c.code),set()).add(c.sequence)
    def signature(c):
        # A hand shuffle can resequence a unique offered card without changing
        # the action. Keep coordinates when identical copies are offered.
        seq=-1 if len(hand.get((c.controller,c.code),()))==1 and c.location==Location.HAND else c.sequence
        return c.code,c.controller,c.location,seq,c.position
    return (request.kind, request.turn, request.phase, _position_key(request.view), tuple(
        (o.id, o.kind, r.description, r.value, r.param,
         signature(c) if c else None)
        for o in request.options if (r := raw.get(o.id)) is not None
        for c in (r.card,)))


def _guided_pick(self, request):
    prompt = self._prompt
    labels = tuple(o.label for o in request.options)
    if request.kind in ('chain','idle') and not self.task.forced:
        blocked = _self_hit(request,prompt)
        safe = [o for o in request.options if o.id not in blocked and not _waste(request, o)]
        if len(safe) < len(request.options) and any(o.kind == 'pass' for o in safe):
            request = request.model_copy(update=dict(options=safe))
        elif request.kind=='idle' and blocked and safe:
            request = request.model_copy(update=dict(options=safe))
    menu = self._menu = _menu(request, prompt)
    if self._follow and (self.turn_team==self.team or self._expected[0] in ('chain','effect_yn')):
        ids,_,expected=self._follow.pop(0)
        if menu==expected and ids and set(ids)<=set(o.id for o in request.options):
            return list(ids),None
        self._miss=True
        self._follow.clear()
    plan = self.task.first_ids
    index = len(self.ours)
    if self.task.playout and index < len(plan) and not self._miss:
        ids, offered, *strict = plan[index]
        matches = strict[0] == menu if strict else labels == offered
        if matches and ids and set(ids).issubset(o.id for o in request.options):
            return list(ids), None
        self._miss = True
    if self._confirm and not index and request.kind=='effect_yn':
        answer=next((o for o in request.options if o.kind==self._confirm),None)
        if answer:
            return [answer.id],None
    if (self._mode=='build' and request.kind=='idle' and not self.task.forced
            and self.turn_team==self.team):
        # Preserve a lone extra-deck body in the default setup continuation.
        # A root activation or a verified fork can still use the recovery.
        field=[c for c in self._zone(self.team,Location.MZONE) if c]
        if len(field)==1 and field[0].type & (CardType.FUSION|CardType.SYNCHRO|CardType.XYZ|CardType.LINK):
            destructive={o[0] for o in menu[-1] if _own_return(o) and o[-1][2]==Location.GRAVE}
            if destructive and (safe:=[o for o in request.options if o.id not in destructive]):
                request=request.model_copy(update=dict(options=safe))
    if self._mode=='build' and request.kind=='position' and not self.task.forced:
        attack=next((o for o in prompt.options if o.value==Position.FACEUP_ATTACK),None)
        # Keep the same default for both draw samples when the summoned
        # monster has a clearly stronger attack than defense.
        if attack and not any(self._zone(1-self.team,Location.MZONE)):
            c=next((x for x in request.options if x.id==option_id(attack.index)),None)
            data=_catalog()
            summoning=data.get(prompt.code) if data and getattr(prompt,'code',None) else None
            if c and summoning and summoning.attack>=max(1800,summoning.defense+300):
                return [c.id],None
    if self._starter and self.turn_team==self.team:
        if request.kind=='effect_yn' and self._summoned:
            self._summoned=False
            if yes:=next((o for o in request.options if o.kind=='yes'),None):
                return [yes.id],None
        if request.kind=='idle' and request.phase in ('main1','main2'):
            for o in request.options:
                if o.kind=='summon' and _normal_starter(o.details.get('code')):
                    self._summoned=True
                    self._starter-=1
                    return [o.id],None
    if (self._develop and not self._miss and (not self.task.playout or index >= len(plan)) and request.phase in ('main1','main2')
            and request.kind=='idle' and self.turn_team==self.team):
        choice=max((o for o in menu[-1] if any(x.id==o[0] for x in request.options)),
                   key=_engine_rank,default=None)
        if choice and _engine_rank(choice):
            self._develop-=1
            return [choice[0]],None
    if request.kind == 'chain' and len(request.options) == 1 and request.options[0].kind == 'pass':
        return [request.options[0].id], None
    if request.kind=='chain' and self._hold and self.turn_team!=self.team:
        skip=next((o for o in request.options if o.kind=='pass'),None)
        if skip and (not self._wait or not (request.view or {}).get('chain') and
                     request.phase not in ('battle','main2','end')):
            kept=[o for o in request.options if o==skip or o.details.get('code')!=self._hold]
            if kept==[skip]:
                return [skip.id],None
            request=request.model_copy(update=dict(options=kept))
    if request.kind=='chain' and self.task.playout and not self.task.forced and not self._trial%2:
        skip=next((o for o in request.options if o.kind=='pass'),None)
        if skip and all(o==skip or response_value(request,o,_team)<0 for o in request.options):
            return [skip.id],None
    if self._guard and self.turn_team==self.team:
        defense={option_id(o.index) for o in prompt.options if request.kind=='position'
                 and o.value==Position.FACEUP_DEFENSE}
        choice=next((o for o in request.options if o.id in defense or
                     request.kind in ('idle','battle') and o.kind in ('end_turn','to_end')),None)
        if choice:
            return [choice.id],None
    if self._shift and self.turn_team==self.team:
        if choice:=_level_choice(self,request):
            return [choice.id],None
    probe = _attack_probe(self, request)
    if probe:
        return [probe.id], None
    if request.kind == 'idle' and request.view:
        duplicates = _duplicate_ids(request)
        if duplicates:
            kept = [o for o in request.options if o.id not in duplicates]
            if kept:
                request = request.model_copy(update=dict(options=kept))
    return _base_pick(self, request)


# Tag only Python worker jobs. Restore the engine's normal opponent mode
# before replay so all branches share seed, prefix and our proposed moves.
_orders = {
    'v5_effect': ('activate', 'spsummon', 'summon'),
    'v5_body': ('summon', 'spsummon', 'activate'),
    'break': ('activate', 'summon', 'spsummon'),
}


def _init_v5(self, worker, task, *args, **kwargs):
    task = replace(task, horizon='end_of_turn')
    self._follow=[]
    self._expected=None
    if not task.playout and task.first_ids and isinstance(task.first_ids[0],tuple):
        root,*self._follow=task.first_ids
        self._expected=root[-1]
        task=replace(task,first_ids=root[0])
    mode, _, policy = task.opponent.partition(':')
    mode,_,counter=mode.partition('/')
    self._counter=counter
    self._counter_done=False
    self._replies_available=None
    self._menus=[]
    self._miss=False
    self._trace=[]
    self._terminal=None
    self._root_step=()
    policy,_,extension=policy.partition('+')
    self._guard=extension=='guard'
    self._shift=extension if extension in ('rise','lower') else ''
    self._targets=set()
    self._attacks=self._effects=self._reserve=0
    self._hold=int(extension[4:]) if extension[:4] in ('hold','wait') else 0
    self._wait=extension.startswith('wait')
    self._develop=4 if extension=='engine' else 0
    self._starter=2 if extension in ('starter','normal') else 0
    self._summoned=extension=='normal'
    self._confirm=extension if extension in ('yes','no') else ''
    if policy:
        task = replace(task, opponent=policy)
    self._trial = int(task.candidate == -2) if task.playout and policy else task.rollout
    self._scenario = (task.opponent, (counter,) if counter else ())
    self._spent = set()
    self._blind_attack = None
    self._uncertain_removal = 0
    self._recoverable=[set(),set()]
    self._freedom = [Counter(), Counter()]
    self._summoning = {}
    self._healed = [0,0]
    self._paid = [0,0]
    self._links = {}
    self._break = task.opponent == 'break'
    self._v5_order = _orders.get(task.opponent)
    if self._v5_order:
        task = replace(task, opponent='passive')
    # Guided routes use the same continuation seed for each draw sample.
    # Keep the original rollout id on output for the engine's replay cache.
    seed_task = replace(task, rollout=self._trial) if task.playout and task.first_ids else task
    _base_init(self, worker, seed_task, *args, **kwargs)
    self.task = task
    self._mode = mode if policy else ('react' if self.turn_team != self.team else
                                      'build' if not task.prefix and task.config.first_team == self.team else 'break')


def _reply(self, decision):
    p = decision.prompt
    _grave_options(self,p,1-self.team)
    _measure(self, p, 1-self.team)
    if self.turn_team!=self.team and p.kind=='idle' and self._replies_available is None:
        move=_counter_move(self,p)
        if move is not None:
            return move
    if self.turn_team != self.team and p.kind in ('idle', 'battle') and not any(
            self._zone(self.team, Location.MZONE)):
        # On its own turn the opponent plays for game: swing into an open field,
        # and take the battle phase at once when the board already has lethal.
        if p.kind == 'battle':
            hit = next((o for o in p.options if o.kind == 'attack'), None)
            if hit:
                return hit.index
        else:
            power = sum(c.attack for c in self._zone(1-self.team, Location.MZONE)
                        if c and c.position & Position.FACEUP_ATTACK and c.attack > 0)
            go = next((o for o in p.options if o.kind == 'to_battle'), None)
            if go and power >= self._lp(self.team):
                return go.index
    order = self._v5_order
    if self._break and self.turn_team != self.team:
        if p.kind == 'select_card' and p.min == p.max == 1:
            targets = [o for o in p.options if o.card and o.card.controller == self.team
                       and o.card.location in (Location.MZONE, Location.SZONE)]
            if targets:
                def value(o):
                    c = o.card
                    if not c.position & Position.FACEUP:
                        return 250
                    card = self.opponent._card(c.controller, c.location, c.sequence)
                    if not card:
                        return 0
                    if (card.alias or card.code) in _unique and not card.status & Status.DISABLED:
                        return 3200 if (card.alias or card.code) == 69540484 else 4500
                    return max(card.attack, card.defense, 500)
                return (max(targets, key=value).index,)
    if order and self.turn_team != self.team and p.kind == 'idle':
        options = p.options if order[0] == 'activate' else tuple(reversed(p.options))
        if self._break:
            def priority(o):
                rows = lua_index().get(str(o.card.code),()) if o.card and o.kind=='activate' else ()
                return any(any(c in r[16] for c in ('CATEGORY_DESTROY','CATEGORY_REMOVE','CATEGORY_TOHAND'))
                           for r in rows if r[0]&o.card.location)
            options = sorted(reversed(options), key=priority, reverse=True)
        for kind in order:
            for o in options:
                if o.kind != kind or not o.card:
                    continue
                # Do not choose unknown deck / face-down board placeholders.
                if o.card.location not in (Location.HAND, Location.MZONE, Location.GRAVE,
                                            Location.EXTRA, Location.REMOVED):
                    continue
                if self.opponent._fresh(o) and not _wasted_wipe(self.opponent, o):
                    return o.index
    return _base_choice(self, decision)


def _risk_rank(out):
    state = out.result.state
    # Terminal outcome is an engine fact, independent of board heuristics.
    return (state.winner == 'us') - (state.winner == 'them'), evaluate(state)


def _robust(outputs):
    # Preserve one real response trace per original task for line verification.
    groups = {}
    for out in outputs:
        r = out.result
        groups.setdefault((r.playout, r.candidate, r.rollout), []).append(out)
    done_by_task, common = {}, {}
    def cohort(key):
        playout,candidate,rollout=key
        return (playout,candidate==-2 if playout else rollout)
    for key,group in groups.items():
        done=[o for o in group if _complete(o) and not (_scenario(o) or (None, ()))[1]]
        done_by_task[key]=done
        if done:
            scenarios={_scenario(o) for o in done}
            shared=common.setdefault(cohort(key),scenarios.copy())
            shared.intersection_update(scenarios)
    chosen = []
    excluded = 0
    for key,group in sorted(groups.items()):
        all_done=done_by_task[key]
        shared=common.get(cohort(key),set())
        done=[o for o in all_done if _scenario(o) in shared]
        excluded += len(all_done)-len(done)
        # No common scenario: retain only a baseline, not a selective stress run.
        if not done:
            done=[o for o in all_done if _scenario(o) in (None, ('passive',()))]
        done.sort(key=lambda o: repr(_scenario(o)))
        if done:
            chosen.append(min(done,key=_risk_rank))
    logger.info("AI: Python outputs=%d selected=%d unpaired=%d",len(outputs),len(chosen),excluded)
    return chosen


def _draw_scores(outputs):
    broad = _robust(outputs)
    best = {}
    for o in broad:
        best.setdefault(o.result.candidate, o)  # Sorted by draw; primary wins ties.
    cohort = {i for i, o in best.items() if o.result.rollout == 0}
    draws = {}
    for o in outputs:
        r = o.result
        if r.candidate in cohort and r.rollout in (0, 1) and _complete(o):
            case = _scenario(o)
            if case is None or not case[1]:
                draws.setdefault((case, r.rollout), {})[r.candidate] = o
    cases = sorted((case for (case, draw), col in draws.items() if draw == 0
                    and col.keys() == cohort and draws.get((case, 1), {}).keys() == cohort), key=repr)
    if not cases:
        return list(best.values())
    # Keep primary-only stress evidence if the second draw times out.
    singles = [col for (case, draw), col in draws.items()
               if draw == 0 and case not in cases and col.keys() == cohort]
    for i in cohort:
        floor = best[i]
        if floor.result.state.winner == 'them':
            continue
        ranked = [(_risk_rank(col[i]), col[i]) for col in singles]
        for case in cases:
            a, b = (draws[case, j][i] for j in (0, 1))
            sa, sb = a.result.state, b.result.state
            if sa.winner or sb.winner:
                out = min((a,b), key=_risk_rank)
                ranked.append((_risk_rank(out), out))
            else:
                x, y = evaluate(sa), evaluate(sb)
                ranked.append(((0, min(x, y) + .4 * abs(x-y)), a))
        (_, value), out = min(ranked, key=lambda pair: pair[0])
        state = out.result.state
        if not state.winner:
            # Publish the score on a copy. Raw evidence and response traces
            # still describe the original draw, not an invented board.
            result, state = copy.copy(out.result), copy.copy(state)
            out = copy.copy(out)
            object.__setattr__(state, '_sample_adjust', value-evaluate(state)
                               + getattr(state, '_sample_adjust', 0))
            object.__setattr__(result, 'state', state)
            object.__setattr__(out, 'result', result)
        best[i] = out
    return [o for i, o in best.items() if i in cohort]


def _plan_key(t):
    return t.playout,t.candidate,t.rollout


def _turn_plan(out):
    root=getattr(out.result.state,'_root_step',())
    if not root:
        return ()
    plan=[root]
    for step in _strict_line(out):
        if step[-1][1]!=root[-1][1] or not step[0]:
            break
        plan.append(step)
    return tuple(plan)


def _battle_plans(out,carry):
    plan=_turn_plan(out)
    if not plan:
        return
    if carry and plan[0][::2]==carry[0][::2] and len(carry)>1:
        yield carry
    if plan[0][-1][0] not in ('idle','battle'):
        return
    # A graveyard recovery can undo a summon. Replay the same materials
    # and take a legal alternative before testing later battle forks.
    for j,(ids,labels,menu) in enumerate(plan[1:],1):
        if menu[0]=='idle' and any((o[0],)==ids and o[1]=='activate' and o[-1]
                                   and o[-1][2]==Location.GRAVE for o in menu[-1]):
            for kind in ('to_battle','spsummon','end_turn'):
                alt=next((o for o in menu[-1] if o[1]==kind),None)
                if alt:
                    yield (*plan[:j],((alt[0],),labels,menu))
            break
    # Replay the attack up to a fork. Compare keeping the bodies with
    # rebuilding in MP2, without forcing either outcome in the live game.
    for j,(ids,labels,menu) in enumerate(plan[1:],1):
        if menu[0] not in ('battle','idle') or menu[2] not in ('battle','main2'):
            continue
        current=next((o[1] for o in menu[-1] if (o[0],)==ids),None)
        if not current:
            continue
        kinds=('attack','to_main2') if menu[0]=='battle' else ('spsummon','activate','end_turn')
        for kind in kinds:
            if current==kind:
                continue
            alt=next((o for o in menu[-1] if o[1]==kind),None)
            if alt:
                yield (*plan[:j],((alt[0],),labels,menu))


async def _recheck(self,review,results,mode,run,resumed=False):
    carry=() if resumed else getattr(self,"_carry",())
    if not carry and getattr(self,'_request_kind',None) not in ('battle','idle','select_card'):
        return {}
    tasks={t.candidate:t for t in review if not t.playout and not t.forced and not t.rollout}
    chosen={}
    for i,t in tasks.items():
        base=[o for o in results if not o.result.playout and o.result.candidate==i and _complete(o)]
        sample=next((o for o in base if not o.result.rollout and _scenario(o)==('passive',())),None)
        if not sample or not (root:=getattr(sample.result.state,'_root_step',())):
            continue
        kind=next((o[1] for o in root[-1][-1] if (o[0],)==root[0]),None)
        combat=kind in ('attack','to_battle') or (kind=='card' and root[-1][2]=='battle'
                and all(o[-1] and o[-1][2]==Location.MZONE and o[-1][1]!=_team(t.seat)
                        for o in root[-1][-1]))
        if not combat and kind not in ('to_main2','spsummon','activate') and not (
                carry and carry[0][::2]==root[::2]):
            continue
        keys={(o.result.rollout,_scenario(o)) for o in base}
        if not all((draw,('passive',())) in keys for draw in (0,1)):
            continue
        best=_route_rank(base)
        plans=list(_battle_plans(sample,carry))[:3]
        if combat:
            extra=await _scout_routes(t,sample,mode,run)
            plans=list(dict.fromkeys([*extra,*plans]))[:5]
        elif kind=='activate' and _spell(next(o for o in root[-1][-1] if (o[0],)==root[0])):
            extra=await _scout_routes(t,sample,mode,run,spells=True)
            plans=list(dict.fromkeys([*extra,*plans]))[:5]
        for plan in plans:
            trials=[replace(t,first_ids=plan,rollout=d,opponent=mode+':'+s[0]) for d,s in sorted(keys)]
            batch=await run(trials)
            if not batch:
                break
            if {(o.result.rollout,_scenario(o)) for o in batch if _complete(o)}!=keys:
                continue
            score=_route_rank(batch)
            if score>best:
                best=score
                chosen[i]=plan,batch
    for i,(plan,batch) in chosen.items():
        results[:]=[o for o in results if o.result.playout or o.result.candidate!=i]+batch
        logger.info('AI: rechecked root=%s score=%.0f line=%s',plan[0][0],
                    evaluate(_draw_scores(batch)[0].result.state),batch[0].result.line[:10])
    return {i:p for i,(p,_) in chosen.items()}


def _risk_sample(batch,policies):
    # A completed game on our own turn is not a speculative opponent draw.
    grid={(o.result.rollout,_scenario(o)):o for o in batch if _complete(o)}
    if set(grid)!={(d,(s,())) for d in range(3) for s in policies}:
        return
    losses={d for (d,_),o in grid.items() if o.result.state.winner=='them'}
    if len(losses)!=1 or any(o.result.state.winner=='us' for o in batch):
        return
    safe=[o for (d,_),o in grid.items() if d not in losses]
    out=copy.copy(min(safe,key=_risk_rank))
    result=copy.copy(out.result)
    state=copy.copy(result.state)
    object.__setattr__(state,'_sample_adjust',getattr(state,'_sample_adjust',0)-1800)
    object.__setattr__(result,'state',state)
    object.__setattr__(out,'result',result)
    return out


async def _test_draws(self,review,results,selected,mode,run):
    if getattr(self,'_request_kind',None) not in ('battle','idle','option','effect_yn'):
        return
    for j,out in enumerate(selected):
        i=out.result.candidate
        if out.result.state.winner!='them':
            continue
        base=[o for o in results if not o.result.playout and o.result.candidate==i and _complete(o)]
        lost={o.result.rollout for o in base if o.result.state.winner=='them'}
        if len(lost)!=1:
            continue
        good=next((o for o in base if o.result.rollout not in lost and _scenario(o)==('passive',())),None)
        if not good or not (plan:=_turn_plan(good)):
            continue
        t=next((t for t in review if not t.playout and t.candidate==i and t.horizon=='end_of_turn'),None)
        if not t or any((getattr(o.result.state,'_terminal',None) or (None,))[0]==_team(t.seat)
                        for o in base if o.result.state.winner=='them'):
            continue
        policies=('passive',*_orders)
        batch=await run([replace(t,first_ids=plan,rollout=d,opponent=mode+':'+s)
                         for d in range(3) for s in policies])
        if not (adjusted:=_risk_sample(batch,policies)):
            continue
        selected[j]=adjusted
        self._rechecked[i]=plan
        logger.info('AI: isolated loss request=%s root=%s draws=3 penalty=1800',
                    getattr(self,'_diagnostic_id',None),plan[0][0])


def _handoff_options(request):
    v=request.view or {}
    if request.kind!='idle' or not v.get('viewer'):
        return {}
    side=next((s for s in v.get('sides',()) if s['team']==_team(v['viewer'])),None)
    if side is None or any(side['monsters']):
        return {}
    return {o.id:o.kind in ('end_turn','to_end') for o in request.options
            if o.kind in ('end_turn','to_end','summon','spsummon','mset')}


def _handoff_first(tasks, options):
    pair={}
    for t in tasks:
        if not t.playout and not t.forced and t.rollout==0 and t.horizon=='end_of_turn' and len(t.first_ids)==1:
            if t.first_ids[0] in options:
                pair.setdefault(options[t.first_ids[0]],t)
    return [*pair.values(),*(t for t in tasks if t not in pair.values())] if len(pair)==2 else tasks


def _counter_move(self,p):
    # An engine menu index is local. Use the effect and card identity, and
    # decline to match ambiguity rather than silently choosing a different copy.
    moves={}
    for o in p.options:
        if o.kind in ('activate','summon','spsummon') and o.card and o.card.code:
            c=o.card
            slot=c.sequence if c.location in (Location.MZONE,Location.SZONE) else -1
            key=','.join(map(str,(o.kind,c.code,c.location,c.position,slot,o.description,o.param)))
            moves[key]=None if key in moves else o.index
    self._replies_available=tuple(k for k,i in moves.items() if i is not None)
    move=moves.get(self._counter)
    self._counter_done=move is not None
    return move


def _complete(o):
    r=o.result
    return not r.error and r.state and (r.state.winner or r.state.horizon_reached)


def _scenario(o):
    return getattr(o.result.state,'_scenario',None)


def _hand_copies(request):
    if request.kind != 'idle':
        return {}
    groups = {}
    for o in request.options:
        d = o.details
        if d.get('location') == 'hand' and d.get('code') and d.get('uid'):
            key = (o.kind, o.label, repr(sorted((k,v) for k,v in d.items() if k != 'uid')))
            groups.setdefault(key, []).append((o.id, d['uid']))
    # Diversity only. Don't share a score across copies or merge two effects
    # offered by the same card even if the UI renders them identically.
    return {i: group[0][0] for group in groups.values()
            if len(group) > 1 and len({uid for _,uid in group}) == len(group)
            for i,_ in group}


def _finalists(review,results,broad,handoff,families=None):
    # Rank by broad evidence; force replies on the primary draw only.
    pool={t.candidate:t for t in review if not t.playout and not t.forced
          and t.rollout==0 and t.horizon=='end_of_turn' and t.opponent=='passive'}
    broad={o.result.candidate:o for o in broad if o.result.candidate in pool}
    if any(o.result.state.winner=='us' for o in broad.values()):
        return [],()
    calm={o.result.candidate:o for o in results if not o.result.playout
          and o.result.rollout==0 and _complete(o) and _scenario(o)==('passive',())}
    ranked=sorted(pool.keys() & broad.keys() & calm.keys(),
                  key=lambda i:(-evaluate(broad[i].result.state),i))
    ranked=[i for i in ranked if not broad[i].result.state.winner]
    protected={}
    distinct={}
    families=families or {}
    for i in ranked:
        ids=pool[i].first_ids
        key=tuple(families.get(o,o) for o in ids) if len(ids)==1 else (i,)
        distinct.setdefault(key,i)
        if len(ids)==1 and ids[0] in handoff:
            protected.setdefault(handoff[ids[0]],i)
    unique=list(distinct.values())
    picked=list(dict.fromkeys([*unique[:2],*protected.values(),*unique,*ranked]))[:4]
    if len(picked)<2:
        return [],()
    menus=[getattr(calm[i].result.state,'_reply_keys',()) or () for i in picked]
    common=set(menus[0]).intersection(*menus[1:])
    return [pool[i] for i in picked],tuple(k for k in menus[0] if k in common)[:3]


def _final_scores(selected, finalists, columns):
    if not columns:
        return selected
    minima={i:min((column[i] for column in columns),key=_risk_rank)
            for i in finalists}
    floors={i:min((o,minima[i]),key=_risk_rank)
            for o in selected if (i:=o.result.candidate) in finalists}
    if all(o.result.state.winner=='them' for o in floors.values()):
        # Do not discard the untested peers or erase the observed defeats.
        return [floors.get(o.result.candidate,o) for o in selected]
    return [floors.get(o.result.candidate,o) for o in selected
            if o.result.candidate in finalists or o.result.state.winner=='us']


def _line(o):
    return tuple((tuple(s.option_ids),tuple(s.offered)) for s in o.ours)


def _strict_line(o):
    line=_line(o)
    menus=getattr(o.result.state,'_menus',())
    if line and len(line)==len(menus) and all(menus):
        return tuple((*step,menu) for step,menu in zip(line,menus))
    return ()


def _engine_rank(option):
    _,kind,_,_,_,card=option
    if kind=='spsummon':
        return 4
    if kind=='activate' and card:
        cats=[r[16] for r in lua_index().get(str(card[0]),()) if r[0]&card[2]]
        if any(any(k in c for k in ('CATEGORY_SEARCH','CATEGORY_DRAW','CATEGORY_SPECIAL_SUMMON')) for c in cats):
            return 5
        if any('CATEGORY_EQUIP' in c for c in cats):
            return 2
    return 0


def _continuation(o, develop=False):
    root=getattr(o.result.state,'_root_step',())
    steps=_strict_line(o)
    if not root or not steps:
        return ()
    forks=[]
    for j,(ids,labels,menu) in enumerate(steps[:15]):
        if (len(ids)!=1 or menu[1]!=root[-1][1] or menu[0] not in ('idle','battle')
                or menu[2] not in ('main1','battle','main2')):
            continue
        current=next((x for x in menu[-1] if x[0]==ids[0]),None)
        if not current:
            continue
        for opt in menu[-1]:
            if opt[0]==ids[0]:
                continue
            if develop:
                score=_engine_rank(opt)
                if menu[2]!='main1' or not score or _engine_rank(current)>=score:
                    continue
            elif current[1]=='activate' and opt[1]=='end_turn':
                score=8 if menu[2]=='main2' else 4
            elif opt[1]=='attack':
                score=6
            elif opt[1] in ('activate','spsummon'):
                score=2
            else:
                continue
            forks.append((-score,j,opt[0],labels,menu))
    if not forks:
        return ()
    _,j,alt,labels,menu=min(forks)
    return (root,*steps[:j],((alt,),labels,menu))


def _diagnose_losses(self, selected):
    for o in selected:
        if not _complete(o) or o.result.state.winner!='them':
            continue
        r=o.result
        logger.info('AI: sampled loss request=%s root=%s draw=%d scenario=%s terminal=%s ours=%s events=%s',
                    getattr(self,'_diagnostic_id',None),
                    (getattr(r.state,'_root_step',()) or (r.candidate,))[0],r.rollout,
                    _scenario(o),getattr(r.state,'_terminal',None),
                    tuple(r.line[:8])+tuple(r.line[max(8,len(r.line)-6):]),
                    getattr(r.state,'_trace',()))


def _surviving_pair(outputs, scenario, slot):
    samples={o.result.candidate:o for o in outputs if o.result.rollout==slot
             and _complete(o) and _scenario(o)==scenario}
    a,b=samples.get(-1),samples.get(-2)
    return bool(a and b and a.result.state.winner!='them' and
                a.result.state.winner==b.result.state.winner and
                _strict_line(a) and _strict_line(a)==_strict_line(b))


async def _guided_extensions(self, review, spare, results, selected, columns, mode, run):
    if getattr(self,'_request_kind','idle') not in ('idle','battle'):
        return []
    roots={t.candidate:t for t in review if not t.playout and t.rollout==0
           and not t.forced and t.horizon=='end_of_turn'}
    ordinary=[o for o in results if not o.result.playout and _complete(o)]
    tested=ordinary+[o for column in columns for o in column.values()]
    additions=[]
    for o in selected:
        i=o.result.candidate
        if o.result.state.winner!='them' or i not in roots or not (plan:=_continuation(o)):
            continue
        scenarios={_scenario(x) for x in tested if x.result.candidate==i and
                   (not (_scenario(x) or (None,()))[1] or x.result.state.winner=='them')}
        if not scenarios or None in scenarios:
            continue
        scenarios.add(('passive',()))
        task=replace(spare.pop(0),first_ids=plan) if spare else replace(
            roots[i],first=b'',first_ids=plan,candidate=-1,playout=True,
            rollout=1+max((t.rollout for t in review if t.playout),default=-1))
        local=[]
        for policy,reply in sorted(scenarios):
            tag=mode+'/'+reply[0] if reply else mode
            await _sample_batch([replace(task,opponent=tag+':'+policy)],local,run)
        if all(_surviving_pair(local,s,task.rollout) for s in scenarios):
            signatures={_strict_line(x) for x in local if _complete(x)}
            if len(signatures)==1:
                self._rescue_routes=list(paired(local,logger))
                logger.info('AI: loss avoidance route=%d root=%s matched=%s',
                            task.rollout,plan[0][0],sorted(scenarios))
        break
    if mode!='build':
        return additions
    # Do not let board score or a duplicate hand copy hide a useful opener.
    families=getattr(self,'_families',{})
    seen=set()
    for o in ordinary:
        if len(seen)>=2 or not spare:
            break
        task=roots.get(o.result.candidate)
        if not task or o.result.rollout or _scenario(o)!=('passive',()) or len(task.first_ids)!=1:
            continue
        root=task.first_ids[0]
        family=families.get(root,root)
        if family in seen or not (plan:=_continuation(o,develop=True)):
            continue
        seen.add(family)
        trial=replace(spare.pop(0),first_ids=plan,opponent=mode+':passive+engine')
        await _sample_batch([trial],additions,run)
    return additions


def _refine(spare,results):
    # Keep strong prefixes and try a different legal continuation at a fork.
    seen=set()
    ranked=[o for o in results if o.result.playout and o.result.candidate!=-2 and _complete(o)]
    for o in sorted(ranked,key=lambda o:evaluate(o.result.state),reverse=True):
        line=_line(o)
        if len(line)<2 or line[0] in seen:
            continue
        menus = getattr(o.result.state, '_menus', ())
        forks=[]
        for j,menu in enumerate(menus[1:7],1):
            if not menu or not all(menus[:j]):
                break
            ids,labels = line[j]
            if len(ids)!=1:
                continue
            choices=menu[-1]
            current=next((x for x in choices if x[0]==ids[0]),None)
            if not current:
                continue
            grave=current[1]=='activate' and current[-1] and current[-1][2]==Location.GRAVE
            kinds=('to_battle','end_turn') if grave else (
                ('activate','summon','spsummon','to_battle') if menu[0]=='idle' else
                (current[1],) if menu[0] in ('battle','select_card','chain','select_option') else ())
            alt=next(((i,) for kind in kinds for i,k,*_ in choices if k==kind and i!=ids[0]),None)
            if alt:
                forks.append((not grave,j,alt,labels,menu))
        if forks:
            _,j,alt,labels,menu=min(forks)
            seen.add(line[0])
            prefix=tuple((*step,m) for step,m in zip(line[:j],menus))
            yield replace(spare.pop(),first_ids=prefix+((alt,labels,menu),))
        if not spare:
            break


async def _extend(self,review,spare,results,broad,mode,run):
    candidates,keys=_finalists(review,results,broad,getattr(self,'_handoff',{}),
                              getattr(self,'_families',{})) if (mode=='react' and
        getattr(self,'_request_kind','idle') in ('idle','battle')) else ([],())
    ids={t.candidate for t in candidates}
    columns=[]
    tested=0
    for key in keys:
        batch=[replace(t,opponent=mode+'/'+key+':passive',
                       first_ids=getattr(self,'_rechecked',{}).get(t.candidate,t.first_ids)) for t in candidates]
        column={o.result.candidate:o for o in await run(batch)
                if _complete(o) and _scenario(o)==('passive',(key,))}
        tested+=len(column)
        if column.keys()==ids:
            columns.append(column)
    if mode=='react':
        await _reserve_sets(review,results,broad,columns,mode,run,getattr(self,'_rechecked',{}))
    selected=_final_scores(broad,ids,columns)
    results.extend(await _guided_extensions(self,review,spare,results,selected,columns,mode,run))
    if spare:
        variants=list(_refine(spare,results))
        self._forks=len(variants)
        variants+=spare
        await _sample_batch([replace(t,opponent=mode+':passive') for t in variants],results,run)
    self._replies=[tested,len(columns)]
    logger.info('AI: forks=%d counter_returns=%d counter_columns=%d',getattr(self,'_forks',0),*self._replies)
    return ids,columns


async def _sample_batch(group,results,run):
    primary=[]
    for i in range(0,len(group),8):
        primary.extend(await run(group[i:i+8]))
    results.extend(primary)
    plans={t.rollout:t for t in group if t.playout and not t.forced}
    if not plans:
        return
    second=[]
    for o in primary:
        r=o.result
        if r.playout and r.rollout in plans and _complete(o) and (line:=_strict_line(o)):
            second.append(replace(plans[r.rollout],candidate=-2,first_ids=line))
    second.sort(key=lambda t:t.rollout)
    for i in range(0,len(second),8):
        results.extend(await run(second[i:i+8]))


_native_width, _python_width, _spare_width = 12, 32, 3
_native_batch = 32


async def _hybrid(self, tasks, budget):
    mode = getattr(self, '_mode', 'break')
    tasks = [replace(t, horizon='end_of_turn') for t in tasks]
    explore = [t for t in tasks if t.playout and not t.forced]
    review = [t for t in tasks if not t.playout or t.forced]
    started = time.monotonic()
    final=getattr(self,'_deadline',float('inf'))
    deadline=min(started+budget.time_cap_s,final-(.45 if explore else 0))
    if deadline<=started:
        return []
    if context:=getattr(self,'_verification',None):
        if len(tasks)!=1 or not tasks[0].forced:
            return []
        task=replace(tasks[0],opponent=context)
        native=self.native
        self.native=False
        try:
            out=await _base_run(self,[task],budget.model_copy(update=dict(time_cap_s=deadline-started)))
        finally:
            self.native=native
        return [o for o in out or () if _complete(o) and tuple(o.responses)==tuple(task.forced)]
    spare=[]
    if explore and self.native and mode != 'react':
        # The host can discard a whole Rust batch on timeout. Keep completed
        # batches and let extra work use only the remaining native allowance.
        native_deadline=started+(deadline-started)*.30
        valid=[]
        for i in range(0,len(explore),_native_batch):
            left=native_deadline-time.monotonic()
            if left<.08:
                break
            limit=budget.model_copy(update=dict(time_cap_s=left))
            outputs=await self._run_native(explore[i:i+_native_batch],limit)
            if not outputs:
                break
            valid.extend(o for o in outputs if o.result.state and o.ours and not o.result.error)
        valid.sort(key=lambda o: _rank(o, mode), reverse=True)
        by_id = {t.rollout: t for t in explore}
        # Prefer different openings in the last slots, then backfill with
        # same-opening routes if native did not return enough distinct ones.
        seen, openings, deferred, picks = set(), set(), [], []
        for output in valid:
            plan = tuple((tuple(s.option_ids), tuple(s.offered)) for s in output.ours)
            if plan in seen:
                continue
            seen.add(plan)
            task = replace(by_id[output.result.rollout], first_ids=plan)
            if output.result.state.winner!='us' and len(seen) > _native_width - (6 if mode == 'build' else 4) and plan[0] in openings:
                deferred.append(task)
                continue
            openings.add(plan[0])
            picks.append(task)
            if len(picks) == _native_width:
                break
        shortlist=(picks + deferred)[:_native_width]
        review.extend(shortlist)
        used={t.rollout for t in shortlist}
        spare=[t for t in explore if t.rollout not in used][:_spare_width] if seen else []
        if not seen:
            review.extend(explore[:_native_width])
            spare=explore[_native_width:_native_width+_spare_width]
        logger.info("AI: Rust shortlist %d/%d mode=%s", len(shortlist), len(explore), mode)
    else:
        picks=explore[:_python_width]
        if len(picks)>=6 and not any(t.first_ids for t in picks):
            spare=picks[-_spare_width:]
            picks=picks[:-_spare_width]
        review.extend(picks)
    remaining = deadline-time.monotonic()
    if remaining <= 0:
        return None
    # Baselines first so a deadline cannot starve later candidates.
    # Compare different first moves before spending budget on more draws of
    # the same move. A slow batch must not starve all later root candidates.
    review.sort(key=lambda t:(t.playout,t.rollout if not t.playout else 0))
    review = _handoff_first(review,getattr(self,'_handoff',{}))
    jobs = [[replace(t,opponent=style) for t in review
             if style is None or not t.forced and t.opponent=='passive' and t.horizon=='end_of_turn']
            if style else review for style in ((None,*_orders) if mode=='react' else (None,))]
    native = self.native
    self.native = False
    try:
        async def run(batch,until=deadline):
            left=until-time.monotonic()
            if left<.08 or not batch:
                return []
            return list(await _base_run(self,batch,budget.model_copy(update=dict(time_cap_s=left))) or ())
        expand=budget.time_cap_s>1 and not any(t.forced for t in review)
        self._rescue_routes=[]
        until=deadline-(remaining*.32 if expand else 0)
        results=[]
        for group in jobs:
            await _sample_batch([replace(t,opponent=mode+':'+t.opponent) for t in group],
                                results,lambda batch:run(batch,until))
        if not results or not expand and not explore and not any(jobs[1:]):
            return results
        expected={}
        for group in jobs:
            for t in group:
                if not t.playout and not t.forced:
                    expected.setdefault(t.candidate,set()).add((t.rollout,(t.opponent,())))
        self._rechecked={}
        if expand:
            self._rechecked=await _resume(self,review,results,mode,run,expected)
            if mode=='build':
                until=min(deadline-.15,time.monotonic()+max(0,deadline-time.monotonic())*.60)
                self._rechecked.update(await _branch_search(review,results,mode,expected,
                                                           lambda batch:run(batch,until),
                                                           getattr(self,'_diagnostic_id',None)))
            if getattr(self,'_request_kind',None) in ('select_card','option','idle','position','effect_yn','chain','yesno','select_unselect'):
                self._rechecked.update(await _selection_search(review,results,mode,run))
            tactical_until=min(deadline,time.monotonic()+max(0,deadline-time.monotonic())*.52)
            self._rechecked.update(await _recheck(self,review,results,mode,
                                                 lambda batch:run(batch,tactical_until),resumed=True))
            if mode=='break':
                until=min(deadline-.15,time.monotonic()+max(0,deadline-time.monotonic())*.70)
                self._rechecked.update(await _branch_search(review,results,mode,expected,
                                                           lambda batch:run(batch,until),
                                                           getattr(self,'_diagnostic_id',None)))
        selected = _draw_scores([o for o in results if not o.result.playout])
        if expand:
            if mode=='react':
                await _test_draws(self,review,results,selected,mode,run)
            finalists,columns=await _extend(self,review,spare,results,selected,mode,run)
            selected = _final_scores(selected,finalists,columns)
            if mode=='react' and getattr(self,'_request_kind',None) in ('idle','battle') and not columns:
                await _survival(review,results,selected,mode,run)
        else:
            columns=()
        if not any(t.forced for t in review):
            self._routes={p[0][0]:p for o in selected if (p:=_turn_plan(o))}
            self._evidence=[o.result for o in results if _complete(o) and not o.result.playout]
            self._evidence.extend(o.result for column in columns for o in column.values())
            self._stable=_common_routes(selected,[*results,*(o for column in columns for o in column.values())],expected)
            _diagnose_losses(self,selected)
        return selected+self._rescue_routes+list(paired([o for o in results if o.result.playout],logger))
    finally:
        self.native = native


from ygo_ai.search.agent import SearchAgent
_decide=SearchAgent.decide
_adopt=SearchAgent._adopt_line
_verify=ReplaySimulator.verify


class _RejectLine(Exception):
    pass


async def _adopt_checked(self, request, simulator, budget, scores, lines, table, started):
    try:
        return await _adopt(self,request,simulator,budget,scores,lines,table,started)
    except _RejectLine:
        return None


async def _verify_checked(self, playout, budget):
    original=self._playouts.get(playout)
    if original is None or not _complete(original) or not _strict_line(original):
        raise _RejectLine
    state=original.result.state
    scenario=_scenario(original)
    if not scenario or scenario[1] or time.monotonic()>=self._deadline:
        raise _RejectLine
    # Reuse the first sample, its opponent policy and the worker's original
    # responses. Do not let a failed replay reach the stock timeout bypass.
    self._verification=getattr(state,'_mode',self._mode)+':'+scenario[0]
    try:
        verified=await _verify(self,playout,budget)
    finally:
        self._verification=None
    if verified is None or self._playouts.get(playout) is not original or time.monotonic()>=self._deadline:
        raise _RejectLine
    return verified


async def _timed(self,request):
    if isinstance(self.simulator,ReplaySimulator):
        self.simulator._deadline=time.monotonic()+DECISION_TIME_CAP_S
        self.simulator._forks=0
        self.simulator._replies=[]
        self.simulator._evidence=[]
        self.simulator._diagnostic_id=getattr(request,'request_id',None)
        self.simulator._routes={}
        self.simulator._stable={}
        if request is not None and not _matches(request,getattr(self.simulator,'_carry',())):
            self.simulator._carry=()
    answer=await _decide(self,request)
    if isinstance(self.simulator,ReplaySimulator) and request is not None:
        sim=self.simulator
        ids=tuple(answer.option_ids)
        if request.kind=='idle':
            sim._summon_intent=next(((request.turn,o.label) for o in request.options
                                    if o.kind=='spsummon' and (o.id,)==ids),None)
            if not sim._summon_intent:
                sim._canceled=set()
        elif request.kind=='select_unselect' and getattr(sim,'_summon_intent',None):
            if any(o.label=='Cancel' and (o.id,)==ids for o in request.options):
                sim._canceled=getattr(sim,'_canceled',set())|{sim._summon_intent}
            else:
                sim._canceled=set()
        sim._activation_uid=next((o.details.get('uid') for o in request.options
                                 if o.kind=='activate' and (o.id,)==ids),None)
        plan=sim._stable.get(ids,()) if sim._routes else getattr(sim,'_carry',())
        sim._carry=plan[1:] if _matches(request,plan) and plan[0][0]==ids else ()
        if request.kind in ('idle','battle'):
            logger.info('AI: choice request=%s ids=%s continuation=%d',sim._diagnostic_id,ids,len(sim._carry))
    return answer
SearchAgent.decide=_timed
SearchAgent._adopt_line=_adopt_checked
ReplaySimulator.verify=_verify_checked
_Rollout.__init__ = _init_v5
_Rollout._their_choice = _reply
_Rollout._pick = _guided_pick
ReplaySimulator._run = _hybrid
ReplaySimulator.rollouts = _profiled

# V5.1: charge only occupied, usable backrow slots. Keep the field zone separate.
from ygo_engine.constants import Status
from ygo_ai.search.agent import SearchAgent, spends_card, _team

# Kashtira Birth, Dimensional Fissure, Macro Cosmos, Skill Drain.
_unique = {69540484, 81674782, 30241314, 82732705}
_state_base = _Rollout._sim_state
_hold_base = SearchAgent._hold_back
_stock_margin = SearchAgent._margin


def _profile_margin(self,request,fallback):
    if profile_for(request) in ('break','react'):
        samples=getattr(getattr(self,'simulator',None),'_evidence',())
        if len({r.candidate for r in samples if not r.error and r.state and
                (r.state.winner or r.state.horizon_reached)})>1:
            return 0
    return _stock_margin(self,request,fallback)


SearchAgent._margin = _profile_margin


import ygo_ai.search.agent as _agent
_candidates=_agent.candidates


def _own_return(opt):
    card=opt[-1]
    return opt[1]=='activate' and card and any(
        r[0]&card[2] and 'CATEGORY_TOHAND' in r[16] and len(r)>18 and r[18][0]
        for r in lua_index().get(str(card[0]),()))


def _branch_plans(out,mode='build'):
    plan=_turn_plan(out)
    forks=[]
    seen=set()
    for j,(ids,labels,menu) in enumerate(plan[1:21],1):
        if menu[2] not in ('main1','main2','battle') or len(ids)!=1:
            continue
        current=next((x for x in menu[-1] if x[0]==ids[0]),None)
        if not current:
            continue
        recover=_own_return(current)
        for opt in menu[-1]:
            card=opt[-1]
            if opt[0]==ids[0]:
                continue
            kind=opt[1]
            if menu[0]=='select_card' and card and card[2]==Location.DECK and kind=='card':
                priority=9 if card[0] in _exodia else 6
            elif mode=='break' and menu[2]=='battle' and kind in ('attack','card','to_main2'):
                priority=9
            elif menu[0]=='select_unselect' and card and kind=='card':
                priority=7
            elif menu[0]=='select_card' and card and kind=='card':
                priority=6
            elif menu[0] in ('option','position','effect_yn','yesno'):
                priority=6
            elif menu[0]=='chain' and kind in ('activate','pass'):
                priority=10 if recover and kind=='pass' else 7
            elif menu[0]=='idle' and kind in ('spsummon','summon','activate'):
                priority=max(_engine_rank(opt)+2,3 if kind=='summon' else 2)
            elif menu[0]=='idle' and kind in ('to_end','end_turn','sset'):
                priority=10 if recover else 5
            elif mode=='break' and kind in ('to_battle','end_turn'):
                priority=5
            else:
                continue
            key=(menu[0],menu[2],opt[1:])
            if key in seen or opt[1:]==current[1:]:
                continue
            seen.add(key)
            forks.append((-priority,j,opt[0],labels,menu))
    for _,j,alt,labels,menu in sorted(forks):
        yield (*plan[:j],((alt,),labels,menu))


async def _branch_search(review,results,mode,expected,run,request_id=None):
    ordinary=[o for o in results if not o.result.playout]
    roots={t.candidate:t for t in review if not t.playout and not t.forced and not t.rollout}
    groups=[]
    for out in sorted(_draw_scores(ordinary),key=_risk_rank,reverse=True):
        i=out.result.candidate
        if i not in roots or out.result.state.winner=='us':
            continue
        base=[o for o in ordinary if o.result.candidate==i]
        keys={(o.result.rollout,_scenario(o)) for o in base if _complete(o)}
        if (len(keys)!=len(base) or keys!=expected.get(i) or
                not all((d,('passive',())) in keys for d in (0,1))):
            continue
        sample=next(o for o in base if not o.result.rollout and _scenario(o)==('passive',()))
        plans=list(_branch_plans(sample,mode))[:3]
        if plans:
            groups.append((i,base,plans))
    if not groups:
        return {}
    pool=[(i,base,plans[j]) for j in range(3) for i,base,plans in groups if j<len(plans)][:12]
    async def scout(pool):
        # The extra engine policy is for setup. In battle it can spend a
        # body that the guided continuation was trying to attack with.
        policy=mode+':passive'+('+engine' if mode=='build' else '')
        winners=[]
        for probe in await run([replace(roots[i],first_ids=p,opponent=policy) for i,_,p in pool]):
            if not _complete(probe):
                continue
            i=probe.result.candidate
            line=_turn_plan(probe)
            match=next(((base,p) for k,base,p in pool if k==i and line[:len(p)]==p),None)
            if not match:
                continue
            base,plan=match
            primary=next(o for o in base if not o.result.rollout and _scenario(o)==('passive',()))
            if _risk_rank(probe)>_risk_rank(primary):
                winners.append((i,base,plan,probe))
        return winners
    winners=await scout(pool)
    if winners and not any(x[-1].result.state.winner=='us' for x in winners):
        next_pool=[]
        seen={(i,p) for i,_,p in pool}
        for i,base,plan,probe in sorted(winners,key=lambda x:_risk_rank(x[-1]),reverse=True)[:3]:
            for p in _branch_plans(probe,mode):
                if (i,p) not in seen and p[:len(plan)]==plan:
                    next_pool.append((i,base,p))
                    seen.add((i,p))
                    if len(next_pool)>=6:
                        break
            if len(next_pool)>=6:
                break
        if next_pool:
            winners.extend(await scout(next_pool))
    chosen={}
    attempts=Counter()
    for i,base,plan,probe in sorted(winners,key=lambda x:_risk_rank(x[-1]),reverse=True):
        if i in chosen or attempts[i]>=2:
            continue
        attempts[i]+=1
        keys=expected[i]
        batch=await run([replace(roots[i],first_ids=plan,rollout=d,opponent=mode+':'+style+
                                 ('+engine' if mode=='build' else ''))
                         for d,(style,_) in sorted(keys)])
        if len(batch)!=len(keys) or {(o.result.rollout,_scenario(o)) for o in batch if _complete(o)}!=keys:
            logger.info('AI: branch review request=%s candidate=%d result=incomplete steps=%d',
                        request_id,i,len(plan))
            continue
        if _route_rank(batch)>_route_rank(base):
            results[:]=[o for o in results if o.result.playout or o.result.candidate!=i]+batch
            chosen[i]=plan
            logger.info('AI: branch improved request=%s candidate=%d steps=%d samples=%d primary_win=%s',
                        request_id,i,len(plan),len(batch),probe.result.state.winner=='us')
        else:
            logger.info('AI: branch review request=%s candidate=%d result=no_paired_gain steps=%d',
                        request_id,i,len(plan))
    return chosen


def _position_key(view):
    # Exclude transient UIDs, deck order and hand order from the replay key.
    v=view or {}
    def card(c):
        return ((c.get('card') or {}).get('code') or 0) if c else 0
    def field(c):
        return c and (card(c),c.get('position'),c.get('face_down'),c.get('negated'),
                      c.get('attack'),c.get('defense'),c.get('level'),len(c.get('overlay') or ()))
    return (tuple(v.get('team_lp') or ()),v.get('turn_player'),str(v.get('normal_summon_used')),
            tuple((d.get('id'),d.get('deck_count'),tuple(sorted(card(c) for c in d.get('hand') or ())))
                  for d in v.get('duelists',())),
            tuple((tuple(field(c) for c in side.get('monsters') or ()),
                   tuple(field(c) for c in side.get('spell_traps') or ()),field(side.get('field_spell')),
                   tuple(card(c) for c in side.get('graveyard') or ()),
                   tuple(card(c) for c in side.get('banished') or ())) for side in v.get('sides',())),
            tuple((card(c),c.get('controller'),c.get('description')) for c in v.get('chain') or ()))


def _matches(request,plan):
    if not plan:
        return False
    ids,labels,menu=plan[0]
    return (menu[:3]==(request.kind,request.turn,request.phase) and len(menu)==5
            and labels==tuple(o.label for o in request.options)
            and set(ids)<={o.id for o in request.options} and menu[3]==_position_key(request.view))


def _common_routes(selected,evidence,expected=None):
    routes={}
    for out in selected:
        i=out.result.candidate
        rows=[o for o in evidence if not o.result.playout and o.result.candidate==i]
        grid={(o.result.rollout,_scenario(o)) for o in rows}
        if expected and not expected.get(i,set())<=grid:
            continue
        if not all((d,('passive',())) in grid for d in (0,1)):
            continue
        if any(not _complete(o) or o.result.state.winner=='them' for o in rows):
            continue
        prefix=[]
        for step,*others in zip(_turn_plan(out),*map(_turn_plan,rows)):
            if step in prefix or any(x!=step for x in others):
                break
            prefix.append(step)
        if prefix:
            routes[prefix[0][0]]=tuple(prefix)
    return routes


async def _resume(sim,review,results,mode,run,expected=None):
    plan=getattr(sim,'_carry',())
    if len(plan)<2:
        return {}
    for t in review:
        if t.playout or t.forced or t.rollout or tuple(t.first_ids)!=plan[0][0]:
            continue
        base=[o for o in results if not o.result.playout and o.result.candidate==t.candidate]
        if not base or any(not _complete(o) or getattr(o.result.state,'_root_step',())!=plan[0] for o in base):
            continue
        keys={(o.result.rollout,_scenario(o)) for o in base}
        if expected and not expected.get(t.candidate,set())<=keys:
            continue
        if not all((d,('passive',())) in keys for d in (0,1)):
            continue
        if all(_turn_plan(o)[:len(plan)]==plan for o in base):
            return {t.candidate:plan}
        batch=await run([replace(t,first_ids=plan,rollout=d,opponent=mode+':'+s) for d,(s,_) in sorted(keys)])
        if (len(batch)==len(keys) and {(o.result.rollout,_scenario(o)) for o in batch if _complete(o)}==keys
                and not any(o.result.state.winner=='them' for o in batch)
                and _route_rank(batch)>=_route_rank(base)):
            results[:]=[o for o in results if o.result.playout or o.result.candidate!=t.candidate]+batch
            logger.info('AI: resumed root=%s steps=%d samples=%d',plan[0][0],len(plan),len(batch))
            return {t.candidate:plan}
        break
    return {}


def _distinct(request,pick,limit,*,exclude=()):
    single=request.kind=='select_card' and request.min_select==request.max_select==1
    if not single or not any(o.details.get('location')=='deck' for o in request.options):
        return _candidates(request,pick,limit,exclude=exclude)
    # Keep the bot's legal first pick and all exclusions. Never renumber
    # the prompt, since the replay encoder needs the original option ids.
    answers=_candidates(request,pick,max(limit,len(request.options)+1),exclude=exclude)
    opts={o.id:o for o in request.options}
    seen=set()
    unique=[]
    for ids in answers:
        o=opts.get(ids[0]) if len(ids)==1 else None
        if o and o.details.get('location')=='deck' and o.details.get('code'):
            key=(o.kind,o.label,repr(o.values),repr(sorted((k,v) for k,v in o.details.items() if k!='uid')))
            if key in seen:
                continue
            seen.add(key)
        unique.append(ids)
    prompt=(getattr(request,'prompt','') or '').lower()
    if unique and 'add' in prompt and 'hand' in prompt:
        view=request.view or {}
        hand=next((d.get('hand') or () for d in view.get('duelists',()) if d.get('id')==view.get('viewer')),())
        missing=_exodia-{(c.get('card') or {}).get('code') for c in hand if c}
        def piece(ids):
            o=opts.get(ids[0]) if len(ids)==1 else None
            return bool(o and o.details.get('location')=='deck' and o.details.get('code') in missing)
        unique[1:]=sorted(unique[1:],key=piece,reverse=True)
    return unique[:limit]


_agent.candidates=_distinct


def _level_choice(self,r):
    opts=r.options
    if r.kind=='option':
        label='Increase Level by 1' if self._shift=='rise' else 'Decrease level by 1'
        return next((o for o in opts if o.label==label),None)
    if r.kind=='idle':
        for o in opts:
            if o.kind=='spsummon' and o.details.get('location')=='extra':
                return o
        return next((o for o in opts if o.kind=='activate' and 'change level' in o.label.lower()),None)
    if r.kind=='select_card' and r.min_select==r.max_select==1 and self.ours and self._menus and self._menus[-1] and any(
            'change level' in label.lower() and opt[0] in self.ours[-1].option_ids
            for label,opt in zip(self.ours[-1].offered,self._menus[-1][-1])):
        for o in opts:
            d=o.details
            if d.get('location')=='monster' and d.get('controller')=='self' and d.get('uid') not in self._targets:
                self._targets.add(d.get('uid'))
                return o


def _normal_starter(code):
    return any(r[12]=='EVENT_SUMMON_SUCCESS' and r[7] for r in lua_index().get(str(code),()))


async def _selection_search(review,results,mode,run):
    plans={}
    for t in review:
        if t.playout or t.forced or t.rollout:
            continue
        base=[o for o in results if not o.result.playout and o.result.candidate==t.candidate and _complete(o)]
        if not base:
            continue
        root=getattr(base[0].result.state,'_root_step',())
        shifts=[]
        if root and root[-1][0]=='idle' and any((o[0],)==root[0] and o[1]=='summon'
                and o[-1] and _normal_starter(o[-1][0]) for o in root[-1][-1]):
            shifts.extend(('normal','engine'))
        if root and root[-1][0] in ('option','select_card','effect_yn'):
            if any(menu and menu[0]=='idle' and any(opt[1]=='summon' and opt[-1]
                   and _normal_starter(opt[-1][0]) for opt in menu[-1])
                   for o in base for menu in getattr(o.result.state,'_menus',())[:5]):
                shifts.append('starter')
        if root and root[-1][0] in ('chain','idle') and any(
                (opt[0],)==root[0] and opt[1]=='activate' for opt in root[-1][-1]):
            if any((menus:=getattr(o.result.state,'_menus',())) and menus[0]
                   and menus[0][0]=='effect_yn' for o in base):
                shifts.extend(('yes','no'))
        if root and root[-1][0] in ('option','effect_yn') and any(
                _continuation(o,True) for o in base):
            shifts.append('engine')
        if any('level by 1' in x.lower() or 'change level' in x.lower()
               for o in base for step in o.ours for x in step.offered):
            shifts.extend(('rise','lower'))
        if root and root[-1][0]=='select_card' and any((o[0],)==root[0] and o[-1]
                and o[-1][2]==Location.DECK for o in root[-1][-1]) and any(
                _continuation(o,True) for o in base):
            shifts.append('engine')
        if not shifts:
            continue
        keys={(o.result.rollout,_scenario(o)) for o in base}
        if not all((d,('passive',())) in keys for d in (0,1)):
            continue
        best=_draw_scores(base)[0]
        for shift in shifts:
            batch=await run([replace(t,rollout=d,opponent=mode+':'+s+'+'+shift)
                             for d,(s,_) in sorted(keys)])
            if not batch:
                return plans
            if len(batch)!=len(keys) or {(o.result.rollout,_scenario(o)) for o in batch if _complete(o)}!=keys:
                continue
            candidate=_draw_scores(batch)[0]
            if _risk_rank(candidate)>_risk_rank(best) or (candidate.result.state.winner==
                    best.result.state.winner=='them' and _survival_value(batch)>_survival_value(base)):
                best,base=candidate,batch
                results[:]=[o for o in results if o.result.playout or o.result.candidate!=t.candidate]+batch
                if plan:=_turn_plan(candidate):
                    plans[t.candidate]=plan
                logger.info('AI: selection candidate=%d policy=%s line=%s',t.candidate,shift,candidate.result.line[:12])
    return plans


def _combat_forks(plan,team):
    # Branch only at an attack declaration or its enemy target prompt.
    # Card effects, costs and damage calculation stay with the duel engine.
    for j,(ids,labels,menu) in enumerate(plan[1:],1):
        if menu[2]!='battle':
            continue
        target=menu[0]=='select_card' and any(
            (o[0],)==plan[j-1][0] and o[1]=='attack' for o in plan[j-1][-1][-1])
        for opt in menu[-1]:
            if (opt[0],)==ids:
                continue
            if (menu[0]=='battle' and opt[1]=='attack') or (
                    target and opt[1]=='card' and opt[-1] and opt[-1][1]!=team
                    and opt[-1][2]==Location.MZONE):
                yield (*plan[:j],((opt[0],),labels,menu))


def _spell(opt):
    c=opt[-1]
    return (opt[1]=='activate' and c and c[2] in (Location.HAND,Location.SZONE)
            and (db:=_catalog()) and (card:=db.get(c[0])) and card.type & CardType.SPELL)


def _spell_forks(plan,team):
    # Use actual menus: an intercepted spell may never ask for a discard.
    for j,(ids,labels,menu) in enumerate(plan[1:],1):
        if menu[2] not in ('main1','main2') or len(ids)!=1:
            continue
        for opt in menu[-1]:
            c=opt[-1]
            if (opt[0],)==ids or not c:
                continue
            if (menu[0]=='idle' and _spell(opt)) or (menu[0]=='select_card'
                    and opt[1]=='card' and ((c[1]==team and c[2]==Location.HAND)
                    or (c[1]!=team and c[2] in (Location.MZONE,Location.SZONE)))):
                yield (*plan[:j],((opt[0],),labels,menu))


async def _scout_routes(task,sample,mode,run,spells=False):
    # Scout on one draw only. The caller replays promising sequences
    # on the complete original grid before replacing any scores.
    initial=_turn_plan(sample)
    forks=_spell_forks if spells else _combat_forks
    seen={initial[:n] for n in range(1,len(initial)+1)}
    frontier=[initial]
    ranked={}
    for _ in range(3 if spells else 4):
        trials=[]
        for plan in frontier:
            for fork in forks(plan,_team(task.seat)):
                if fork not in seen:
                    seen.add(fork)
                    trials.append(replace(task,first_ids=fork,opponent=mode+':passive'))
                if len(trials)>=6:
                    break
            if len(trials)>=6:
                break
        if not trials:
            break
        frontier=[]
        for out in await run(trials):
            if not _complete(out) or not (plan:=_turn_plan(out)):
                continue
            end=len(plan)-1 if spells else max((j for j,step in enumerate(plan) if step[-1][2]=='battle'),default=0)
            if not end:
                continue
            route=plan[:end+1]
            ranked[route]=(*_risk_rank(out),_resistance(out.result.state))
            seen.update(route[:n] for n in range(1,len(route)+1))
            frontier.append(route)
        if not frontier or any(ranked[p][0]>0 for p in frontier):
            break
        frontier.sort(key=ranked.get,reverse=True)
    return sorted(ranked,key=ranked.get,reverse=True)[:2]


def _resistance(state):
    if state.winner!='them':
        return 12000
    return getattr(state,'_resistance',0)


def _survival_points(states):
    # One extra survival always outweighs every resource tie-break combined.
    alive=sum(s.winner!='them' for s in states)
    tie=sum(min(12000,_resistance(s)) for s in states)/(12001*len(states))
    return 45000*(alive+tie)/len(states)


def _survival_value(samples):
    return _survival_points([o.result.state for o in samples])


def _route_rank(batch):
    rank=_risk_rank(_draw_scores(batch)[0])
    return (*rank,_survival_value(batch) if rank[0]<0 else 0)


async def _survival(review,results,selected,mode,run):
    if len(selected)<2 or not all(o.result.state.winner=='them' for o in selected):
        return
    ids={o.result.candidate for o in selected}
    roots={t.candidate:t for t in review if t.candidate in ids and not t.playout
           and not t.forced and not t.rollout and t.horizon=='end_of_turn'}
    if roots.keys()!=ids:
        return
    # Never compare a new defense against fewer opponent policies.
    grid={(i,d,(s,())) for i in ids for d in (0,1) for s in ('passive',*_orders)}
    def index(batch):
        return {(o.result.candidate,o.result.rollout,_scenario(o)):o for o in batch
                if not o.result.playout and o.result.candidate in ids and _complete(o)}
    base=index(results)
    if base.keys()!=grid:
        return
    trials=[replace(roots[i],rollout=d,opponent=mode+':'+s+'+guard') for i,d,(s,_) in sorted(grid)]
    alt=index(await run(trials))
    if alt.keys()!=grid:
        return
    for j,out in enumerate(selected):
        i=out.result.candidate
        keys=sorted(k for k in grid if k[0]==i)
        ordinary,guard=([g[k] for k in keys] for g in (base,alt))
        candidate=_draw_scores(guard)[0]
        if candidate.result.state.winner=='them' and _survival_value(guard)<=_survival_value(ordinary):
            continue
        selected[j]=candidate
        results[:]=[o for o in results if o.result.playout or o.result.candidate!=i]+guard


def _rank_losses(scores,evidence):
    rows={i:{} for i in scores}
    for r in evidence:
        if r.candidate in rows and not r.playout and not r.error and r.state and (
                r.state.winner or r.state.horizon_reached):
            rows[r.candidate][r.rollout,getattr(r.state,'_scenario',None)]=r.state
    common=set.intersection(*(set(row) for row in rows.values()))
    if not common or not all(any(row[k].winner=='them' for k in common) for row in rows.values()):
        return
    for i,row in rows.items():
        scores[i]=-1000000+_survival_points([row[k] for k in common])
    logger.info('AI: survival matched=%d alive=%s scores=%s',len(common),
                {i:sum(row[k].winner!='them' for k in common) for i,row in rows.items()},scores)


async def _reserve_sets(review,results,broad,columns,mode,run,plans):
    for j,out in enumerate(broad):
        i=out.result.candidate
        root=getattr(out.result.state,'_root_step',())
        if not root or root[-1][0] not in ('idle','battle','chain') or out.result.state.winner=='us' or i in plans:
            continue
        task=next((t for t in review if not t.playout and t.candidate==i and not t.forced
                   and not t.rollout),None)
        if not task:
            continue
        base=[o for o in results if not o.result.playout and o.result.candidate==i and _complete(o)]
        keys={(o.result.rollout,_scenario(o)) for o in base}
        if not all((d,('passive',())) in keys for d in (0,1)):
            continue
        counters=[c for c in columns if i in c]
        # After setting, subsequent summons and passes must also be able
        # to keep the trap. Only retry a card actually fired in a sample.
        db=_catalog()
        card=next((o[-1] for sample in [out,*(c[i] for c in counters),*base]
                   for ids,_,menu in _strict_line(sample) if menu[0]=='chain'
                   for o in menu[-1] if (o[0],)==ids and o[1]=='activate' and o[-1]
                   and o[-1][2]==Location.SZONE and db and (data:=db.get(o[-1][0]))
                   and data.type & CardType.TRAP),None)
        if not card:
            continue
        if any(o[1] in ('set','sset') and o[-1] and o[-1][0]==card[0]
               and (o[0],)!=root[0] for o in root[-1][-1]):
            continue
        extra=[(0,_scenario(c[i])) for c in counters]
        best=min(map(_risk_rank,[out,*(c[i] for c in counters)]))
        variants=[(task,'hold'),(task,'wait')]
        if any((o[0],)==root[0] and o[1] in ('set','sset') for o in root[-1][-1]):
            plan=_turn_plan(base[0])
            if len(plan)>1 and plan[1][-1][0]=='idle':
                ids,labels,menu=plan[1]
                end=next((o[0] for o in menu[-1] if o[1]=='end_turn'),None)
                if end and ids!=(end,):
                    finish=replace(task,first_ids=(root,((end,),labels,menu)))
                    variants.extend([(finish,'hold'),(finish,'wait')])
        for variant,style in variants:
            trials=[replace(variant,rollout=d,opponent=mode+('/'+k[0] if k else '')+':'+s+'+'+style+str(card[0]))
                    for d,(s,k) in [*sorted(keys),*extra]]
            batch=await run(trials)
            grid={(o.result.rollout,_scenario(o)):o for o in batch if _complete(o)}
            if grid.keys()!=keys.union(extra):
                continue
            ordinary=[grid[k] for k in sorted(keys)]
            candidate=_draw_scores(ordinary)[0]
            score=min(map(_risk_rank,[candidate,*(grid[k] for k in extra)]))
            if score>best:
                best=score
                broad[j]=candidate
                results[:]=[o for o in results if o.result.playout or o.result.candidate!=i]+ordinary
                for c,k in zip(counters,extra):
                    c[i]=grid[k]
                logger.info('AI: reserve %s %s score=%s',card[0],style,score)


def _space_cost(cards, blocked):
    used = 0
    active = set()
    cost = 0
    for i, card in enumerate(cards[:5]):
        if not card:
            continue
        if i not in blocked:
            cost += (0, 50, 150, 350, 800)[len(blocked) + used]
            used += 1
        if (card.type & CardType.CONTINUOUS and card.position & Position.FACEUP
                and not card.status & Status.DISABLED):
            code = card.alias or card.code
            if code in _unique and code in active:
                cost += 480
            active.add(code)
    return cost


def _zone_state(self):
    state = _state_base(self)
    if state.winner is None:
        object.__setattr__(state, '_mode', self._mode)
        pieces = len(_exodia_hand(self,self.team))
        object.__setattr__(state, '_special_win', _exodia_progress[pieces])
        object.__setattr__(state, '_enemy_healed', self._healed[1-self.team])
        object.__setattr__(state, '_own_lp_paid', self._paid[self.team])
        object.__setattr__(state, '_own_draws', self._freedom[self.team]['draw'])
        ours = state.ours
        if self._mode == 'break':
            recovery = _ready_recovery(self, ours)
            value = _potential(self, 1-self.team, state.theirs, (Location.MZONE,), 'build')
            object.__setattr__(state, '_enemy_monster_effects', value)
            object.__setattr__(state, '_uncertain_removal', min(500,self._uncertain_removal))
            live = _potential(self, self.team, ours, mode='build', reserve=True)
            block = _break_blockers(ours, state.theirs)
            reserve = live + recovery + _set_burn(self, state.theirs) + block
            object.__setattr__(state, '_break_reserve', reserve)
            return state
        if self._mode == 'react':
            them=1-self.team
            object.__setattr__(state, '_enemy_board', _potential(self, them, state.theirs,
                              (Location.MZONE,Location.SZONE),'build')+_permanents(self,them))
            object.__setattr__(state, '_development', _development(self._freedom[them]))
            object.__setattr__(state, '_tactics', _potential(self,self.team,ours,
                              (Location.MZONE,Location.SZONE))+_permanents(self,self.team))
            return state
        edge = _potential(self, self.team, state.ours) - _potential(self, 1-self.team, state.theirs)
        pressure = _mobility(self._freedom[1-self.team])
        if self._mode=='build':
            weak = [c.atk for c in state.ours.monsters if c.attack_position and c.atk < 1200]
            object.__setattr__(state, '_combat', -min(580, sum((1600-atk)*.35 for atk in weak)))
        object.__setattr__(state, '_pressure', pressure)
        object.__setattr__(state, '_tactics', edge - pressure * PROFILES[self._mode][7])
    return state


def _permanents(self,team):
    return 100*sum(1 for c in self._zone(team,Location.SZONE) if c
                   and c.position & Position.FACEUP and not c.status & Status.DISABLED
                   and c.type & (CardType.CONTINUOUS|CardType.EQUIP|CardType.FIELD))


def _development(f):
    # Count actual progress even if the bodies have already become material.
    # Open menus and resolved links by themselves give no development points.
    return sum(min(f[k],cap)*weight for k,cap,weight in (
        ('summons',5,100), ('search',3,135), ('draw',3,90), ('mill',3,30)))


def _break_blockers(ours, theirs):
    threatened=ours.lp<=3500 or sum(c.atk for c in theirs.monsters if c.attack_position)>=ours.lp
    # A generic set body is worth interrupting development only when it
    # covers believable battle damage.
    return min(350,.10*max((power(c) for c in ours.monsters if threatened or not c.face_down),default=0))


def _duplicate_ids(request):
    v = request.view or {}
    viewer = v.get('viewer')
    team = _team(viewer)
    row = next((s['spell_traps'] for s in v.get('sides', ()) if s['team'] == team), ())
    def base(c):
        card = c.get('card') or {}
        return card.get('base_code') or card.get('code')
    active = {base(c) for c in row if c and not c.get('face_down') and not c.get('negated')} & _unique
    if not active:
        return {}
    hand = {c.get('uid'): base(c) for d in v.get('duelists', ()) if d.get('id') == viewer
            for c in d.get('hand', ()) if c.get('uid')}
    return {o.id: code for o in request.options if o.kind in ('activate', 'sset', 'set')
            and o.details.get('location') == 'hand'
            and (code := hand.get(o.details.get('uid')) or o.details.get('code')) in active}


def _handoff_score(options, ids, scores, results):
    samples={}
    for r in results:
        s=r.state
        if not r.error and not getattr(r,'playout',False) and s and (s.winner or s.horizon_reached):
            samples.setdefault(r.candidate,{})[(r.rollout,getattr(s,'_scenario',None))]=s.winner
    for i in ids:
        if not options.get(ids[i]) or not (a:=samples.get(i)) or set(a.values())!={'them'}:
            continue
        safe=[scores[j] for j in ids if options.get(ids[j]) is False
              and (b:=samples.get(j)) and a.keys() & b.keys() and 'them' not in b.values()]
        if safe:
            scores[i]=min(scores[i],max(safe)-2)


def response_delta(results,play,skip,bias):
    points={(r.candidate,r.rollout,getattr(r.state,'_scenario',None)):r.state._pressure for r in results
            if not getattr(r,'error',None) and not getattr(r,'playout',False)
            and r.state and r.state.winner is None and r.state.horizon_reached and hasattr(r.state,'_pressure')}
    diffs=[v-points[play,k,s] for (i,k,s),v in points.items() if i==skip and (play,k,s) in points]
    if diffs and (bias>0 and max(diffs)<=0 or bias<0 and min(diffs)>=180):
        return 0
    return bias


def _material_scores(request,options,scores,wins,evidence,intent,canceled):
    if not intent or intent[0]!=request.turn or 'material' not in (request.prompt or '').lower():
        return
    # Finish after enough materials is a real action. Only penalize an
    # initial cancellation that reopens the same summon or repeats a loop.
    by_id={o.id:o for o in request.options}
    singles={i:by_id[ids[0]] for i,ids in enumerate(options)
             if i in scores and len(ids)==1 and ids[0] in by_id}
    cancel=next((i for i,o in singles.items() if o.kind=='finish' and o.label=='Cancel'),None)
    if cancel is None or cancel in wins:
        return
    valid=[scores[i] for i,o in singles.items() if o.kind=='card' and scores[i]>-900000]
    if not valid:
        return
    retries=[r for r in evidence if r.candidate==cancel and not r.error and r.state and
             r.line and r.line[0]==intent[1]]
    if retries or intent in canceled:
        scores[cancel]=min(scores[cancel],max(valid)-800)
        logger.info('AI: material retry avoided %s samples=%d',intent[1],len(retries))
    elif scores[cancel]<max(valid)+800:
        # The idle search already preferred this summon on more samples. A
        # few material samples must clearly beat it before backing out.
        scores[cancel]=min(scores[cancel],max(valid)-1)
        logger.info('AI: material cancel held %s',intent[1])


def _plan_tie(sim,options,scores,wins):
    # Break only exact ties on a fully reproduced prefix. Never promote
    # passing, canceling or a speculative line over a verified win.
    plan=getattr(sim,'_carry',())
    if wins or not plan or len(scores)<2:
        return
    ids,labels,menu=plan[0]
    fresh=getattr(sim,'_stable',{}).get(ids,())
    if fresh[:len(plan)]!=plan or any(o[0] in ids and o[1] in
            ('pass','finish','cancel','no','to_end','end_turn','to_main2') for o in menu[-1]):
        return
    top=max(scores.values())
    tied=[i for i,v in scores.items() if v==top]
    if len(tied)>1 and -900000<top<900000:
        for i in tied:
            if tuple(options[i])==ids:
                scores[i]+=0.001
                logger.info('AI: plan tie ids=%s steps=%d',ids,len(plan))
                break


def _conserve(self, request, options, scores, wins, results):
    mode = profile_for(request)
    if mode == 'react' and any(not r.error and not r.playout and r.state
                               and (r.state.winner or r.state.horizon_reached) for r in results):
        sim=getattr(self,'simulator',None)
        evidence=getattr(sim,'_evidence',()) or results
        if handoff:=_handoff_options(request):
            _handoff_score(handoff,{i:ids[0] for i,ids in enumerate(options)
                                    if i in scores and len(ids)==1},scores,evidence)
        if len(scores)>1 and not wins and all(v<=-990000 for v in scores.values()):
            _rank_losses(scores,evidence)
        _plan_tie(sim,options,scores,wins)
        return
    if mode == 'break':
        sim=getattr(self,'simulator',None)
        intent=getattr(sim,'_summon_intent',None)
        canceled=getattr(sim,'_canceled',())
        if request.kind=='select_unselect' and intent in canceled:
            _material_scores(request,options,scores,wins,getattr(sim,'_evidence',()) or results,
                             intent,canceled)
        _plan_tie(sim,options,scores,wins)
        if request.kind=='idle' and not wins and len(scores)>1:
            top=max(scores.values())
            if -900000<top<900000:
                sets={o.id for o in request.options if o.kind=='sset' and
                      any(r[0]&Location.SZONE and (r[1] or len(r)==20 and r[19][0])
                          and 'TYPE_ACTIVATE' in r[13] and 'OWN_TURN_ONLY' not in r[13]
                          for r in lua_index().get(str(o.details.get('code')),()))}
                complete={r.candidate for r in results if not r.error and not r.playout
                          and r.state and r.state.horizon_reached and getattr(r.state,'_break_reserve',0)}
                chosen=next((i for i in sorted(complete)
                             if scores.get(i)==top and len(options[i])==1 and options[i][0] in sets),None)
                if chosen is not None:
                    scores[chosen]+=0.000001
        return
    _hold_base(self, request, options, scores, wins, results)
    if request.kind not in ('idle','chain','battle','select_card','select_unselect','position','option','yesno','effect_yn') or not request.view:
        return
    evidence=getattr(getattr(self,'simulator',None),'_evidence',()) or results
    if request.kind not in ('idle','chain','battle'):
        if request.kind=='select_unselect':
            _material_scores(request,options,scores,wins,evidence,getattr(self.simulator,'_summon_intent',None),
                             getattr(self.simulator,'_canceled',()))
        if request.kind=='effect_yn' and not wins and request.card_uid and (
                request.card_uid==getattr(self.simulator,'_activation_uid',None)):
            carry=getattr(self.simulator,'_carry',())
            # Only favor immediate use if the last plan did so on this card,
            # the prompt still matches and new evidence isn't a decisive loss.
            for r in evidence:
                root=getattr(r.state,'_root_step',()) if r.state and not r.error else ()
                if (carry and root==carry[0] and r.candidate in scores and scores[r.candidate]>-900000
                        and any(o.kind=='yes' and (o.id,)==root[0] for o in request.options)):
                    scores[r.candidate]+=400
                    break
        if len(scores)>1 and not wins and all(v<=-990000 for v in scores.values()):
            _rank_losses(scores,evidence)
        _plan_tie(getattr(self,"simulator",None),options,scores,wins)
        return
    duplicates = _duplicate_ids(request) if request.kind == 'idle' else set()
    opts = {o.id: o for o in request.options}
    singles = {i: opts[ids[0]] for i, ids in enumerate(options)
               if len(ids) == 1 and ids[0] in opts and i in scores and i not in wins}
    skip = next((i for i, o in singles.items() if o.kind == 'pass'), None)
    passed = scores[skip] if skip is not None else None
    for i, o in singles.items():
        if o.id in duplicates:
            # Discourage deploying the redundant copy now, even if another
            # simulation eventually deploys it too. Allow a real tactical gain.
            # If Birth's revival is already available there is little reason
            # to spend a second card to access the same once-per-turn effect.
            ready = any(x.kind == 'activate' and x.details.get('location') == 'spell_trap'
                        and x.details.get('code') == 69540484 for x in opts.values())
            scores[i] -= 1250 if ready and duplicates[o.id] == 69540484 else 160
            if o.kind in ("sset", "set"):
                scores[i] -= 480  # face-down copies escape the face-up penalty
            logger.info('AI V6.4: redundant backrow %s', o.label)
        elif passed is not None and o.kind == 'activate':
            if _waste(request, o):
                scores[i] -= 900
            elif (bias:=response_value(request,o,_team)):
                bias=response_delta(evidence,i,skip,bias)
                scores[i]+=bias
                logger.info('AI V6.4: response %s %+d gap=%.0f',o.label,bias,scores[i]-passed)
            elif spends_card(o, request.view) and scores[i] >= passed:
                scores[i] -= 2
    if request.kind=='battle':
        for i,o in singles.items():
            if o.kind!='attack':
                continue
            samples=[r for r in evidence if r.candidate==i and not r.error and r.state]
            if samples and all(getattr(r.state,'_hit',False) and r.state.winner!='them' for r in samples):
                scores[i]+=80
    _plan_tie(getattr(self,'simulator',None),options,scores,wins)
    if request.kind in ('battle','idle'):
        if len(scores)>1 and not wins and all(v<=-990000 for v in scores.values()):
            _rank_losses(scores,evidence)
        names={o.id:getattr(o,'label',o.id) for o in request.options}
        logger.info('AI: candidates request=%s scores=%s',getattr(request,'request_id',None),
                    [(tuple(names.get(k,k) for k in options[i]),round(v,1)) for i,v in scores.items()])


_Rollout._sim_state = _zone_state
SearchAgent._hold_back = _conserve

# Probe an offensive line alongside the scripted continuation. Only the engine
# can certify a kill: defense changes, traps and battle effects still resolve.
def _attack_probe(self, request):
    if self.turn_team != self.team or self.task.forced or request.turn <= 1:
        return
    options = request.options
    if request.kind == 'battle' and not self._trial % 2:
        direct = [o for o in options if o.kind == 'attack' and o.details.get('can_direct')]
        if direct:
            return max(direct, key=lambda o: o.details.get('atk') or 0)
    if self._trial % 2:
        return
    if request.kind == 'position' and request.phase == 'main1':
        ids = {option_id(o.index) for o in self._prompt.options if o.value == Position.FACEUP_ATTACK}
        return next((o for o in options if o.id in ids and (o.details.get('atk') or 0) > 0), None)
    if request.kind == 'idle' and request.phase == 'main1':
        battle = next((o for o in options if o.kind == 'to_battle'), None)
        if battle and not any(self._zone(1-self.team, Location.MZONE)):
            attackers = [c.attack for c in self._zone(self.team, Location.MZONE)
                         if c and c.position & Position.FACEUP_ATTACK and c.attack > 0]
            if attackers:
                return battle
            for o in options:
                if o.kind == 'reposition' and (o.details.get('atk') or 0) > 0 and any(
                        option_id(r.index)==o.id and r.card and r.card.position==Position.FACEUP_DEFENSE
                        for r in self._prompt.options):
                    return o


_raise_base = PublicOpponent._raise


def _raise_open(self, option):
    c = option.card
    if c and c.position == Position.FACEUP_DEFENSE and not self._ours_on_field():
        card = self._card(c.controller, c.location, c.sequence)
        if card and card.attack > 0:
            return self._fresh(option)
    return _raise_base(self, option)


PublicOpponent._raise = _raise_open


from functools import lru_cache


@lru_cache(maxsize=1)
def _catalog():
    try:
        return CardDatabase()
    except Exception:
        logger.warning("AI: no local card metadata")
        return None


def _spent_target(request):
    v = request.view
    chain = v.get('chain') or []
    if len(chain) != 1 or chain[0].get('controller') == v.get('viewer'):
        return False
    link = chain[0]
    card = link.get('card') or {}
    code = card.get('base_code') or card.get('code')
    if not code or not link.get('uid') or card.get('upgrades'):
        return False
    team = _team(v.get('viewer'))
    for s in v.get('sides', ()):
        if s.get('team') != team:
            for c in [*s.get('spell_traps', ()), s.get('field_spell')]:
                if c and c.get('uid') != link['uid']:
                    return False
    db = _catalog()
    data = db.get(code) if db else None
    return bool(data and data.type & CardType.SPELL and not
                data.type & (CardType.CONTINUOUS | CardType.EQUIP | CardType.FIELD | CardType.PENDULUM))


def _self_hit(request,prompt):
    v=request.view
    if request.turn!=1 or not v or any(
            any(s['monsters']+s['spell_traps']) or s.get('field_spell')
            for s in v['sides'] if s['team']!=_team(v['viewer'])):
        return ()
    return {option_id(o.index) for o in prompt.options if o.kind=='activate' and o.card
            and o.card.code in (57450198,85252081,57031794) and o.description==o.card.code<<20}


def _waste(request, o):
    if request.kind != 'chain' or not request.view or o.kind != 'activate':
        return False
    return o.details.get('code') in (5318639, 43898403) and _spent_target(request)


# Preserve the original checkpoint for verification.
_absorb_base = _Rollout._absorb
_run_turns = _Rollout.run


def _absorb_current_turn(self, step):
    task = self.task
    if not task.playout and not task.forced:
        for x in step.messages:
            if self.turn_team!=self.team:
                self._attacks+=type(x).__name__=='Attack'
                self._effects+=type(x).__name__=='Chaining' and x.triggering_controller!=self.team
            if isinstance(x,Win):
                self._terminal=(self.turn_team,repr(x))
            elif type(x).__name__ in ('NewTurn','NewPhase','Chaining','Attack','Battle','Damage'):
                self._trace.append(x)
        del self._trace[:-16]
    if self._mode=='break' and self.turn_team==self.team:
        _blind_battle(self, step.messages)
    _events(self, step.messages)
    ended = _absorb_base(self, step)
    if ended and self.stopped and self.winner is None and any(isinstance(x, NewTurn) for x in step.messages):
        self.horizon_reached = True
    return ended


def _blind_battle(self, messages):
    for x in messages:
        if isinstance(x,_msg.Attack):
            t=x.target
            self._blind_attack=(t.controller,t.sequence) if t and t.position & Position.FACEDOWN else None
        elif self._blind_attack is not None and isinstance(x,_msg.Move):
            a,b=x.previous,x.current
            if a.location==Location.MZONE and (a.controller,a.sequence)==self._blind_attack and (
                    b.location!=Location.MZONE or b.controller!=a.controller):
                if x.reason & 0x20:  # REASON_BATTLE
                    self._uncertain_removal+=180
                self._blind_attack=None
        elif isinstance(x,NewPhase):
            self._blind_attack=None


def _finish_current_turn(self):
    out = _run_turns(self)
    if self._expected and (self._miss or self._follow or not self._root_step or self._root_step[-1]!=self._expected):
        return replace(out,result=out.result.model_copy(update=dict(error='continuation mismatch')))
    if not self.task.forced and self.task.playout and self.task.first_ids and (
            self._miss or len(out.ours)<len(self.task.first_ids)):
        error='structured route mismatch' if len(self.task.first_ids[0])==3 else 'guided route mismatch'
        return replace(out,result=out.result.model_copy(update=dict(error=error)))
    if self._counter and not self._counter_done:
        return replace(out,result=out.result.model_copy(update=dict(error='counter unavailable')))
    if out.result.state:
        object.__setattr__(out.result.state,'_hit',getattr(self,'_hit',False))
        object.__setattr__(out.result.state,'_menus',tuple(self._menus))
        object.__setattr__(out.result.state,'_root_step',self._root_step)
        object.__setattr__(out.result.state,'_scenario',self._scenario)
        object.__setattr__(out.result.state,'_reply_keys',self._replies_available)
        if self._terminal and out.result.state.winner=='them':
            value=0 if self._terminal[0]==self.team else (
                1000+min(6,self._attacks)*550+min(6,self._effects)*150+self._reserve)
            object.__setattr__(out.result.state,'_resistance',value)
            object.__setattr__(out.result.state,'_terminal',self._terminal)
            object.__setattr__(out.result.state,'_trace',tuple(map(repr,self._trace)))
    return out


_Rollout._absorb = _absorb_current_turn
_Rollout.run = _finish_current_turn

_named_material={57450198:73422829,57031794:59975920,85252081:12369277}


def _traits(code, zone=0, materials=99, hand=99, lp=999999, overlay=()):
    row=lua_traits(code, zone, materials, hand, lp) or (0,)*10
    if (needed:=_named_material.get(code)) and needed not in overlay:
        return (0,*row[1:])
    return row


_exodia = frozenset((33396948,7902349,70903634,44519536,8124921))
_exodia_progress = (0, 0, 350, 1050, 2400, 3600)
_hand_answers = {14558127:850, 27204311:640, 97268402:590, 94145021:730,
                 10045474:700, 23434538:620, 59438930:610, 24508238:480,
                 62015408:320, 73642296:620}
_hand_windows = {14558127:7, 27204311:8, 97268402:1, 94145021:32,
                 10045474:1, 23434538:8, 59438930:3, 24508238:64,
                 62015408:8, 73642296:64}
_lock_weight = {'EFFECT_CANNOT_SPECIAL_SUMMON':1220, 'EFFECT_SPSUMMON_COUNT_LIMIT':960,
                'EFFECT_CANNOT_ACTIVATE':1120, 'EFFECT_DISABLE':1050,
                'EFFECT_TO_GRAVE_REDIRECT':840, 'EFFECT_CANNOT_ATTACK':570,
                'EFFECT_DISABLE_FIELD':730}


def _exodia_hand(self,team):
    return {c.code for c in self._zone(team,Location.HAND) if c and c.code in _exodia}


def _exodia_pick(self, request):
    if request.kind not in ('select_card','idle'):
        return
    if request.kind=='select_card' and request.min_select==request.max_select==1:
        choices=[o for o in request.options if o.kind=='card' and o.details.get('location')=='deck'
                 and o.details.get('code') in _exodia]
        # Only prefer missing pieces in an add-to-hand search.
        prompt=(request.prompt or '').lower()
        if choices and 'add' in prompt and 'hand' in prompt:
            pieces=_exodia_hand(self,self.team)
            return next((o for o in choices if o.details['code'] not in pieces),None)
    if request.kind=='idle' and self._trial%2==0 and len(_exodia_hand(self,self.team))>=2:
        draws=[o for o in request.options if o.kind=='activate' and any(
            'CATEGORY_DRAW' in r[16] or 'CATEGORY_SEARCH' in r[16]
            for r in lua_index().get(str(o.details.get('code')),()))]
        if draws:
            return max(draws,key=lambda o:any('CATEGORY_DRAW' in r[16] for r in
                       lua_index().get(str(o.details.get('code')),())))


def _answer_budget(stops, hand, lp):
    """Compare affordable combinations of independent responses."""
    states={(0,0,0,0,0):0.}
    for points, cards, cost, window, zone in sorted(stops,reverse=True):
        options=states.copy()
        for (used,paid,count,covered,places), score in states.items():
            if used+cards>hand or (cost and paid+cost>=lp):
                continue
            overlap=(covered&window).bit_count()/window.bit_count()
            value=score+points/(1+.20*count+.32*overlap*bool(count))
            key=(used+cards,paid+cost,count+1,covered|window,places|zone)
            options[key]=max(options.get(key,0),value)
        states=dict(sorted(options.items(),key=lambda item:(-item[1],item[0]))[:32]) if len(options)>32 else options
    key,score=max(states.items(),key=lambda item:(item[1],-item[0][0],-item[0][1]))
    return score,key[-1]


def _ready_recovery(self, side):
    team=self.team
    row=[c for c in self._zone(team,Location.SZONE) if c]
    available={c.code for c in self._zone(team,Location.GRAVE) if c}
    points=140*len(available & self._recoverable[team])
    # Golden Lord needs a Spell/Trap on the field as cost and an open zone.
    if 95440946 in available and any(c.type & (CardType.SPELL|CardType.TRAP) and
                                      not c.type & CardType.PENDULUM for c in row) and len(side.monsters)<5:
        points=max(points,240)
    return min(420,points)


def _set_burn(self, rival):
    seen=set()
    value=0
    counts=(0,1,len(rival.monsters),len(rival.monsters)+rival.spell_traps)
    for c in self._zone(self.team,Location.SZONE):
        if not c or not c.position & Position.FACEDOWN or c.status & Status.DISABLED:
            continue
        for r in lua_index().get(str(c.alias or c.code),()):
            if len(r)<20 or 'OWN_TURN_ONLY' in r[13] or r[4] or r[5] or r[11] or any(r[18]):
                continue
            scale, damage=r[19]
            if scale and (not r[6] or c.code not in seen):
                value+=min(rival.lp,counts[scale]*damage)
                seen.add(c.code)
                break
    return min(900,value*.55)


def _potential(self, team, side, zones=(Location.MZONE, Location.SZONE, Location.HAND, Location.GRAVE),
               mode=None, reserve=False):
    mode = mode or self._mode
    profile = PROFILES[mode]
    seen, reserves, stops = set(), set(), []
    locks = {}
    armor_total = recovery = 0
    for zone in zones:
        for c in self._zone(team, zone):
            if not c or not c.code:
                continue
            code = c.alias or c.code
            interaction, armor, recycle, materials, discard, shared, starter, revive, lock, equip = _traits(
                code, zone, len(c.overlay_codes), side.hand, side.lp,c.overlay_codes)
            if equip and (zone != Location.SZONE or not c.equip_target):
                armor = 0
            if zone == Location.GRAVE:
                continue
            rows=lua_index().get(str(code),())
            available=[r for r in rows if r[0]&zone and r[4]<=len(c.overlay_codes)
                       and r[5]<=side.hand and (not r[11] or r[11]<side.lp)]
            best=max(available,key=lambda r:r[1],default=None)
            if zone == Location.HAND:
                if code == 32807846 and mode != 'build':
                    starter = any(x and x.level in range(1,5) and x.race & 1
                                  for x in self._zone(team, Location.DECK))
                if starter and code not in reserves:
                    recovery += 250
                    reserves.add(code)
                interaction = _hand_answers.get(code, interaction if interaction >= 250 else 0)
                if mode in ('build','react') and code not in _hand_answers and not any(
                        r[0]&Location.HAND and r[1] and 'TYPE_QUICK_' in r[13] for r in rows):
                    interaction = 0
                if code == 10045474 and (side.monsters or side.spell_traps):
                    interaction = 0
                armor = recycle = 0
                shared = True
            elif c.status & Status.DISABLED or (c.position & Position.FACEDOWN and
                    (team != self.team or zone != Location.SZONE)):
                continue
            set_card = zone == Location.SZONE and bool(c.position & Position.FACEDOWN)
            if set_card:
                kind = getattr(c,'type',0)
                if not kind & (CardType.TRAP | CardType.QUICKPLAY):
                    continue
                # A set card cannot use a face-up ignition or continuous
                # protection effect until we can activate the card itself.
                armor = 0
                activations = [r for r in available if 'TYPE_ACTIVATE' in r[13]
                               and 'OWN_TURN_ONLY' not in r[13]]
                eligible=[]
                for r in activations:
                    body,race,grave=r[18] if len(r)>18 else (0,0,0)
                    if body and not any(x and (not race or x.race&race and x.position&Position.FACEUP)
                                        for x in self._zone(team,Location.MZONE)):
                        continue
                    factor=.6 if grave and not any(self._zone(1-team,Location.GRAVE)) else 1
                    eligible.append((r[1]*factor,r))
                if not eligible:
                    continue
                interaction,best=max(eligible,key=lambda item:item[0])
                materials,discard,shared=best[4:7]
            if (materials > len(c.overlay_codes) or (discard and not side.hand)
                    or (code == 27548199 and not c.counters)
                    or (team, code) in self._spent or (shared and code in seen)):
                interaction = 0
            if code == 69540484 and code not in seen:
                recycle += 360 if any(x and x.code in (32909498,68304193,31149212,94392192)
                                      for x in self._zone(team, Location.GRAVE)) else 0
            if code == 48626373:
                armor += 180
            if code == 73542331:
                armor = 410 if c.overlay_codes else 0
            if lock and zone != Location.HAND:
                for r in rows:
                    if r[0]&zone and r[9] and (not set_card or getattr(c,'type',0)&CardType.TRAP):
                        category=r[12]
                        points=_lock_weight.get(category,620)
                        bill=(best[5],best[11]) if set_card else (0,0)
                        if set_card:
                            points=points*.76 if not r[15] else points*.55
                        value=(points,-bill[0],-bill[1],zone)
                        locks[category]=max(value,locks.get(category,(0,0,0,0)))
            if interaction:
                window=best[17] if best and len(best)>17 else 31
                if zone==Location.HAND:
                    window=_hand_windows.get(code,window)
                if (reserve and best and best[12]=='EVENT_CHAINING' and 'CATEGORY_NEGATE' in best[16]
                        and window&7==7):
                    interaction=max(interaction,1280)
                stops.append((interaction,discard+(zone==Location.HAND),best[11] if best else 0,window,zone))
            armor_total += armor
            recovery += recycle
            seen.add(code)
    lock_value=0
    for j,(points,cards,lp,zone) in enumerate(sorted(locks.values(),reverse=True)):
        points /= 1+.40*j
        if cards or lp:
            stops.append((points,-cards,-lp,31,zone))
        else:
            lock_value += points
    total,places=_answer_budget(stops,side.hand,side.lp)
    if lock_value and places:
        armor_total += 220
    if places&Location.HAND and places&~Location.HAND:
        armor_total += 180
    return round((total+lock_value)*profile[4]+armor_total*profile[5]+recovery*profile[6])


# Use real deck contents only in a replay. Keep hidden field cards blank and
# use a shared shuffle per trial so competing moves face the same draw.
_load_v55 = _Rollout._load


def _sample_deck(self, lua, name):
    if name == 'hide.lua':
        them = 1 - self.team
        mask = 'c:IsLocation(LOCATION_DECK)'
        if mask not in lua:
            raise ValueError('Unexpected deck mask')
        # In a tag duel only the active deck can be shuffled. Leave inactive
        # decks masked throughout this rollout to avoid exposing their draws.
        lua = lua.replace("local id,miss", "local active=Duel.GetFieldGroup(p,LOCATION_DECK,0)\nlocal id,miss")
        lua = lua.replace(mask, mask + ' and not active:IsContains(c)')
        skip = 1 + (self._trial * 13 + self.task.decision * 7) % 37
        lua += f'\nfor i=1,{skip} do Duel.GetRandomNumber(1,1000) end\n' + scramble_lua(them)
    return _load_v55(self, lua, name)


_Rollout._load = _sample_deck

from ygo_engine import messages as _msg
_our_v55 = _Rollout._our_choice
_request_base = _Rollout._request
_book_base = _Rollout._book_candidate


def _book_root(self):
    self._booking=True
    try:
        return _book_base(self)
    finally:
        self._booking=False


def _record_root(self,built):
    request=_request_base(self,built)
    if getattr(self,'_booking',False):
        prompt=self.session.pending.prompt
        _grave_options(self,prompt,self.team)
        self._root_step=(tuple(self.task.first_ids),tuple(o.label for o in request.options),_menu(request,prompt))
    return request


_Rollout._request = _record_root
_Rollout._book_candidate = _book_root


def _grave_options(self,p,team):
    if self.turn_team==team and p.kind=='idle':
        self._recoverable[team]={o.card.code for o in p.options if o.kind=='activate' and o.card
            and o.card.location==Location.GRAVE and any(r[0]&Location.GRAVE and 'CATEGORY_TOHAND' in r[16]
            for r in lua_index().get(str(o.card.code),()))}


def _measure(self, p, team):
    if self.turn_team != team or p.kind != 'idle':
        return
    choices = set()
    for o in p.options:
        if o.kind in ('activate', 'summon', 'spsummon') and o.card:
            choices.add((o.kind, o.card.code, o.card.location))
    stats = self._freedom[team]
    stats['options'] = max(stats['options'], len(choices))
    stats['extra'] = max(stats['extra'], sum(loc == Location.EXTRA for _, _, loc in choices))


def _next_choice(self, decision):
    _grave_options(self,decision.prompt,self.team)
    self._prompt, self._menu = decision.prompt, None
    before = len(self.ours)
    answer = _our_v55(self, decision)
    if len(self.ours)>before:
        self._menus.append(self._menu)
    return answer


_Rollout._our_choice = _next_choice


def _events(self, messages):
    for x in messages:
        if isinstance(x,_msg.Recover):
            self._healed[x.player]+=x.amount
        elif isinstance(x,_msg.PayLpCost):
            self._paid[x.player]+=x.amount
        if getattr(self,'_mode',None)=='react':
            if isinstance(x,(_msg.Summoning,_msg.SpSummoning,_msg.FlipSummoning)):
                c=x.location
                self._summoning[c.controller,c.sequence]=type(x).__name__
            elif isinstance(x,(_msg.Summoned,_msg.SpSummoned,_msg.FlipSummoned)):
                kind=type(x).__name__.removesuffix('ed')+'ing'
                confirmed=[pos for pos,pending in self._summoning.items() if pending==kind]
                for pos in confirmed:
                    self._freedom[pos[0]]['summons']+=1
                    del self._summoning[pos]
                if not confirmed and isinstance(x,(_msg.Summoned,_msg.FlipSummoned)):
                    # A root negate prompt starts after the announcement.
                    self._freedom[self.turn_team]['summons']+=1
            elif isinstance(x,_msg.Move) and x.previous.location==Location.MZONE:
                c=x.previous
                self._summoning.pop((c.controller,c.sequence),None)
        if (isinstance(x,_msg.Damage) and self.turn_team==self.team and x.player!=self.team
                and x.amount>0):
            self._hit=True
        if isinstance(x, _msg.Chaining):
            self._links[x.chain_count] = x.triggering_controller
            if x.code == 84815190 and x.description & 0xfffff == 1:
                self._spent.add((x.triggering_controller, x.code))
        elif isinstance(x, (_msg.ChainDisabled, _msg.ChainNegated)):
            self._links.pop(x.chain_count, None)
        elif isinstance(x, _msg.ChainSolved):
            side = self._links.pop(x.chain_count, None)
            if side in (0,1):
                self._freedom[side]['effects'] += 1
        elif isinstance(x, _msg.ChainEnd):
            self._links.clear()
        elif isinstance(x, _msg.Draw) and self._links:
            self._freedom[x.player]['draw'] += len(x.cards)
        elif isinstance(x, _msg.Move):
            src, dst = x.previous, x.current
            if src.controller in (0,1) and src.location in (Location.GRAVE,Location.MZONE):
                self._recoverable[src.controller].clear()
            if src.location == Location.MZONE and dst.location != Location.MZONE:
                self._spent.discard((src.controller, x.code))
            if dst.controller not in (0,1):
                continue
            f = self._freedom[dst.controller]
            if dst.location == Location.MZONE and src.location != Location.MZONE:
                f['bodies'] += 1
            if src.location == Location.DECK:
                if dst.location == Location.HAND:
                    f['search'] += 1
                if dst.location == Location.GRAVE:
                    f['mill'] += 1


def _mobility(f):
    # Diminishing caps keep long loops and costly effects below actual wins.
    return min(1150, sum(min(f[k], cap)*weight for k, cap, weight in (
        ('options',6,42), ('extra',3,38), ('bodies',4,85), ('effects',5,48),
        ('search',3,92), ('draw',3,65), ('mill',4,24))))


_end_v57 = _Rollout._turn_end


def _end_reserve(self):
    _end_v57(self)
    if not self.task.playout:
        self._reserve=sum(min(cap,sum(map(bool,self._zone(self.team,zone))))*weight
                          for zone,cap,weight in ((Location.MZONE,5,120),(Location.HAND,3,70)))
        threat=sum(100+min(4000,max(0,c.attack))*.25 for c in self._zone(1-self.team,Location.MZONE)
                   if c and c.position & Position.FACEUP_ATTACK)
        self._reserve+=max(0,3000-threat)

_Rollout._turn_end = _end_reserve
