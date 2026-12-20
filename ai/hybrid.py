# Executed in ygo_host.duel.simulator, including Python workers.
from dataclasses import replace
from ygo_ai.search.simulator import lua_traits, response_value, response_delta, confirm, lua_index
from ygo_ai.search.evaluate import evaluate, PROFILES, profile_for, classify, paired, opening

_base_pick = _Rollout._pick
_base_init = _Rollout.__init__
_base_choice = _Rollout._their_choice
_base_run = ReplaySimulator._run
_base_rollouts = ReplaySimulator.rollouts


async def _profiled(self, request, *args, **kwargs):
    self._mode = profile_for(request, self.config.first_team == _team(self.seat))
    return await _base_rollouts(self, request, *args, **kwargs)


def _rank(output, mode):
    state = output.result.state
    object.__setattr__(state, '_mode', mode)
    return evaluate(state)


def _guided_pick(self, request):
    if request.kind == 'chain' and not self.task.forced:
        safe = [o for o in request.options if not _waste(request, o)]
        if len(safe) < len(request.options) and any(o.kind == 'pass' for o in safe):
            request = request.model_copy(update=dict(options=safe))
            if len(safe) == 1:
                return [safe[0].id], None
    plan = self.task.first_ids
    index = len(self.ours)
    if self.task.playout and index < len(plan):
        ids, offered = plan[index]
        if ids and tuple(o.label for o in request.options) == offered:
            if set(ids).issubset(o.id for o in request.options):
                return list(ids), None
    if request.kind=='chain' and self.task.playout and not self.task.forced and not self._trial%2:
        skip=next((o for o in request.options if o.kind=='pass'),None)
        if skip and all(o==skip or response_value(request,o,_team)<0 for o in request.options):
            return [skip.id],None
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
    mode, _, policy = task.opponent.partition(':')
    if policy:
        task = replace(task, opponent=policy)
    self._trial = int(task.candidate == -2) if task.playout and policy else task.rollout
    self._spent = set()
    self._freedom = [Counter(), Counter()]
    self._links = {}
    self._break = task.opponent == 'break'
    self._v5_order = _orders.get(task.opponent)
    if self._v5_order:
        task = replace(task, opponent='passive')
    # Guided routes use the same future-policy seed for each draw sample.
    # Keep the original rollout id on output for the engine's replay cache.
    seed_task = replace(task, rollout=self._trial) if task.playout and task.first_ids else task
    _base_init(self, worker, seed_task, *args, **kwargs)
    self.task = task
    self._mode = mode if policy else ('react' if self.turn_team != self.team else 'break')


def _reply(self, decision):
    p = decision.prompt
    _measure(self, p, 1-self.team)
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
            cards = self.worker.cards(self.task.config)
            def priority(o):
                if not o.card or o.kind != 'activate':
                    return 0
                card = cards.get(o.card.code)
                text = (card.desc or '').lower() if card else ''
                return 2 if any(x in text for x in ('destroy', 'banish', 'return it')) else 1
            options = sorted(reversed(options), key=priority, reverse=True)
        for kind in order:
            for o in options:
                if o.kind != kind or not o.card:
                    continue
                # Do not choose unknown deck / face-down board placeholders.
                if o.card.location not in (Location.HAND, Location.MZONE, Location.GRAVE,
                                            Location.EXTRA, Location.REMOVED):
                    continue
                if self.opponent._fresh(o):
                    return o.index
    return _base_choice(self, decision)


def _robust(outputs):
    # Preserve one real response trace per original task for line verification.
    groups = {}
    for out in outputs:
        r = out.result
        groups.setdefault((r.playout, r.candidate, r.rollout), []).append(out)
    chosen = []
    compared = changed = 0
    for group in groups.values():
        good = [o for o in group if not o.result.error and o.result.state is not None]
        done = [o for o in good if o.result.state.winner is not None or o.result.state.horizon_reached]
        confirm([o.result.state for o in done])
        if len(done) > 1:
            scores = [evaluate(o.result.state) for o in done]
            compared += 1
            changed += min(scores) != max(scores)
            chosen.append(done[scores.index(min(scores))])
        else:
            chosen.append((done or good or group)[0])
    pressure = [getattr(o.result.state, '_pressure', 0) for o in chosen]
    logger.info("AI V6.3: Python outputs=%d tasks=%d compared=%d different=%d forecasts=%d pressure=%d..%d mode=%s",
                len(outputs), len(groups), compared, changed,
                sum(hasattr(o.result.state, '_forecast') for o in outputs), min(pressure), max(pressure),
                next((o.result.state._mode for o in chosen if hasattr(o.result.state, '_mode')), '-'))
    return chosen


async def _hybrid(self, tasks, budget):
    mode = getattr(self, '_mode', 'break')
    explore = [t for t in tasks if t.playout and not t.forced]
    review = [t for t in tasks if not t.playout or t.forced]
    started = time.monotonic()
    if explore and self.native:
        limit = budget.model_copy(update=dict(time_cap_s=budget.time_cap_s * 0.35))
        outputs = await self._run_native(explore, limit)
        valid = [o for o in outputs or () if o.result.state and o.ours and not o.result.error]
        valid.sort(key=lambda o: _rank(o, mode), reverse=True)
        by_id = {t.rollout: t for t in explore}
        # Reserve two slots for different openings that native scoring may
        # underrate while the opponent's hand is hidden.
        seen, openings, deferred, picks = set(), set(), [], []
        for output in valid:
            plan = tuple((tuple(s.option_ids), tuple(s.offered)) for s in output.ours)
            if plan in seen:
                continue
            seen.add(plan)
            task = replace(by_id[output.result.rollout], first_ids=plan)
            if len(seen) > (4 if mode == 'build' else 6) and plan[0] in openings:
                deferred.append(task)
                continue
            openings.add(plan[0])
            picks.append(task)
            if len(picks) == 8:
                break
        review.extend((picks + deferred)[:8])
        if not seen:
            review.extend(explore[:8])
        logger.info("AI V6.3: Rust shortlist %d/%d mode=%s", min(8, len(seen)), len(explore), mode)
    else:
        review.extend(explore[:24])
    remaining = budget.time_cap_s - (time.monotonic() - started)
    if remaining <= 0:
        return None
    # Baselines first so a deadline cannot starve later candidates.
    jobs = review + [replace(t, opponent=style) for style in _orders for t in review
                     if not t.forced and t.opponent == 'passive' and t.horizon == 'next_turn']
    if explore:
        jobs += [replace(t, candidate=-2) for t in jobs if t.playout and not t.forced]
    jobs = [replace(t, opponent=mode + ':' + t.opponent) for t in jobs]
    native = self.native
    self.native = False
    try:
        results = await _base_run(self, jobs, budget.model_copy(update=dict(time_cap_s=remaining)))
        if not results or len(jobs) == len(review):
            return results
        selected = _robust(results)
        return list(paired(selected, logger)) if explore else selected
    finally:
        self.native = native


_Rollout.__init__ = _init_v5
_Rollout._their_choice = _reply
_Rollout._pick = _guided_pick
ReplaySimulator._run = _hybrid
ReplaySimulator.rollouts = _profiled

# V5.1: charge only occupied, usable backrow slots. Keep the field zone separate.
from ygo_engine.constants import Status
from ygo_host.duel.state import blocked_zones
from ygo_ai.search.agent import SearchAgent, spends_card, _team

# Kashtira Birth, Dimensional Fissure, Macro Cosmos, Skill Drain.
_unique = {69540484, 81674782, 30241314, 82732705}
_state_base = _Rollout._sim_state
_hold_base = SearchAgent._hold_back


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
        blocked = {z.seq for z in blocked_zones(self.state.disabled_zones, self.team)
                   if z.location == 'spell_trap' and 0 <= z.seq < 5}
        cost = _space_cost(self._zone(self.team, Location.SZONE), blocked)
        object.__setattr__(state, '_zone_cost', cost)
        if self._mode == 'build' and not hasattr(self, '_checkpoint'):
            object.__setattr__(state, '_exposure', getattr(self,'_risk',0))
        edge = _potential(self, self.team, state.ours) - _potential(self, 1-self.team, state.theirs)
        pressure = _mobility(self._freedom[1-self.team])
        own = _mobility(self._freedom[self.team]) if hasattr(self, '_checkpoint') else 0
        object.__setattr__(state, '_pressure', pressure)
        object.__setattr__(state, '_mode', self._mode)
        object.__setattr__(state, '_tactics', edge + own - pressure * PROFILES[self._mode][7]+getattr(self,'_ready',0))
    return state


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


def _conserve(self, request, options, scores, wins, results):
    _hold_base(self, request, options, scores, wins, results)
    if request.kind not in ('idle', 'chain') or not request.view:
        return
    duplicates = _duplicate_ids(request) if request.kind == 'idle' else set()
    opts = {o.id: o for o in request.options}
    singles = {i: opts[ids[0]] for i, ids in enumerate(options)
               if len(ids) == 1 and ids[0] in opts and i in scores and i not in wins}
    skip = next((i for i, o in singles.items() if o.kind == 'pass'), None)
    passed = scores[skip] if skip is not None else None
    if request.kind=='idle' and request.turn==1:
        opening(singles,scores,lua_index)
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
            logger.info('AI V6.3: redundant backrow %s', o.label)
        elif o.kind=='activate' and self_hit(request,o,_team):
            scores[i]-=2500
        elif passed is not None and o.kind == 'activate':
            if _waste(request, o):
                scores[i] -= 900
            elif (bias:=response_value(request,o,_team)):
                bias=response_delta(results,i,skip,bias)
                scores[i]+=bias
                logger.info('AI V6.3: response %s %+d gap=%.0f',o.label,bias,scores[i]-passed)
            elif spends_card(o, request.view) and scores[i] >= passed:
                scores[i] -= 80 if 'negate' in (o.details.get('text') or '').lower() else 2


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
        return next((o for o in options if 'attack position' in o.label.lower()
                     and (o.details.get('atk') or 0) > 0), None)
    if request.kind == 'idle' and request.phase == 'main1':
        battle = next((o for o in options if o.kind == 'to_battle'), None)
        if battle and not any(self._zone(1-self.team, Location.MZONE)):
            attackers = [c.attack for c in self._zone(self.team, Location.MZONE)
                         if c and c.position & Position.FACEUP_ATTACK and c.attack > 0]
            if attackers and sum(attackers) >= self._lp(1-self.team):
                return battle
            for o in options:
                if o.kind == 'reposition' and (o.details.get('atk') or 0) > 0:
                    if 'attack' in o.label.lower():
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


from ygo_host.duel.sim_opponent import self_hit
def _waste(request, o):
    if request.kind != 'chain' or not request.view or o.kind != 'activate':
        return False
    return self_hit(request,o,_team) or o.details.get('code') in (5318639, 43898403) and _spent_target(request)


# Preserve the original checkpoint for verification. A second AI turn is
# evidence for scoring only, never a line to commit or a certified win.
import types as _types
_absorb_base = _Rollout._absorb
_run_turns = _Rollout.run
# Keep the engine's normal visibility, event and LP processing on the one
# step where we intentionally cross its NewTurn stopping condition.
_cross = _types.FunctionType(_absorb_base.__code__, dict(globals(), NewTurn=()))


def _deeper(self, step):
    task = self.task
    _events(self, step.messages)
    if (not task.forced and task.horizon == 'next_turn' and not self._trial % 2
            and self.turn_team != self.team and self.decisions + 20 < task.max_decisions
            and any(isinstance(x, NewTurn) and x.player == self.team for x in step.messages)
            and not any(isinstance(x, Win) for x in step.messages)):
        self.stopped = self.horizon_reached = True
        self._checkpoint = (self._sim_state(), len(self.ours), len(self.responses), len(self.lua))
        self._freedom[self.team].clear()
        self.stopped = self.horizon_reached = False
        self.turn_team = self.team
        self._turn_start_lp()
        self.task = replace(task, horizon='end_of_turn')
        return _cross(self, step)
    return _absorb_base(self, step)


def _forecast(self):
    out = _run_turns(self)
    if not hasattr(self, '_checkpoint') or out.result.error or not out.result.state:
        return out
    state, n, k, j = self._checkpoint
    future = out.result.state
    if future.winner or self.stopped:
        delta = evaluate(future) - evaluate(state)
        # Avoid crediting speculative next-turn wins as immediate lethal.
        # Discount nonterminal swing so routine card spending cannot erase
        # the value of surviving the opponent's actual turn.
        bonus = max(-150, min(150, round(delta * PROFILES[self._mode][8])))
        object.__setattr__(state, '_next', future.winner)
        object.__setattr__(state, '_tactics', getattr(state, '_tactics', 0) + bonus)
        object.__setattr__(state, '_forecast', bonus)
    result = out.result.model_copy(update=dict(state=state, line=out.result.line[:n]))
    return replace(out, result=result, ours=out.ours[:n], responses=out.responses[:k], lua=out.lua[:j])


_Rollout._absorb = _deeper
_Rollout.run = _forecast

def _traits(code, zone=0, materials=99, hand=99, lp=999999):
    return lua_traits(code, zone, materials, hand, lp) or _fallback(code)


@lru_cache(maxsize=4096)
def _fallback(code):
    db = _catalog()
    data = db.get(code) if db else None
    return classify(code, (data.desc or '').lower() if data else '',
                    data and data.type & (CardType.TRAP | CardType.QUICKPLAY))


def _potential(self, team, side, ready=False):
    profile = PROFILES[self._mode]
    seen, reserves, stops = set(), set(), []
    locks = set()
    armor_total = recovery = 0
    for zone in (Location.MZONE, Location.SZONE, Location.HAND, Location.GRAVE):
        for c in self._zone(team, zone):
            if not c or not c.code:
                continue
            code = c.alias or c.code
            interaction, armor, recycle, materials, discard, shared, starter, revive, lock, equip = _traits(
                code, zone, len(c.overlay_codes), side.hand, side.lp)
            if equip and (zone != Location.SZONE or not c.equip_target):
                armor = 0
            if zone == Location.GRAVE:
                if code not in reserves and (revive or code == 78474168):
                    recovery += 300
                    reserves.add(code)
                continue
            if zone == Location.HAND:
                if code == 32807846:
                    starter = any(x and x.level in range(1,5) and x.race & 1
                                  for x in self._zone(team, Location.DECK))
                if starter and code not in reserves:
                    recovery += 250
                    reserves.add(code)
                if code not in (14558127, 27204311, 97268402, 94145021):
                    continue
                armor = recycle = 0
            elif c.status & Status.DISABLED or (c.position & Position.FACEDOWN and
                    (team != self.team or zone != Location.SZONE)):
                continue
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
            if lock and zone != Location.HAND and c.position & Position.FACEUP:
                locks.add(code)
            if interaction:
                stops.append((interaction, discard, code))
            armor_total += armor
            recovery += recycle
            seen.add(code)
    # Spend a shared discard budget once. Additional answers still help,
    # but a stack of them has diminishing returns.
    left, total, count = side.hand, 0, 0
    covered = False
    for points, discard, code in sorted(stops, reverse=True):
        if discard and not left:
            continue
        left -= discard
        total += points / (1 + .28 * count)
        if points >= 1000 and locks - {code}:
            covered = True
        count += 1
    if ready:
        return min(800,round(total*.45)+400*bool(locks))
    if covered:
        armor_total += 220
    return round(total * profile[4] + armor_total * profile[5] + recovery * profile[6])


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
    if hasattr(self, '_checkpoint'):
        _measure(self, decision.prompt, self.team)
    return _our_v55(self, decision)


_Rollout._our_choice = _next_choice


def _events(self, messages):
    for x in messages:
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


def _exposed(self):
    _end_v57(self)
    if self._mode != 'build' or hasattr(self, '_checkpoint'):
        return
    side=SideState(hand=sum(map(bool,self._zone(self.team,Location.HAND))),lp=self._lp(self.team))
    self._ready=_potential(self,self.team,side,True)
    threats = [c.attack for c in self._zone(1-self.team, Location.HAND)
               if c and c.type & CardType.MONSTER and 0 < c.level <= 4]
    weak = [c.attack for c in self._zone(self.team, Location.MZONE)
            if c and c.position & Position.FACEUP_ATTACK and c.attack < 1200]
    if threats and weak:
        self._risk = min(360, max(0, max(threats)-min(weak)) * .3)


_Rollout._turn_end = _exposed
