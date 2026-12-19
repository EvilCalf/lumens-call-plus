# Executed in ygo_host.duel.simulator, including Python workers.
from dataclasses import replace
from ygo_ai.search.evaluate import evaluate

_base_pick = _Rollout._pick
_base_init = _Rollout.__init__
_base_choice = _Rollout._their_choice
_base_run = ReplaySimulator._run


def _guided_pick(self, request):
    plan = self.task.first_ids
    index = len(self.ours)
    if self.task.playout and index < len(plan):
        ids, offered = plan[index]
        if ids and tuple(o.label for o in request.options) == offered:
            if set(ids).issubset(o.id for o in request.options):
                return list(ids), None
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
}


def _init_v5(self, worker, task, *args, **kwargs):
    self._v5_order = _orders.get(task.opponent)
    if self._v5_order:
        task = replace(task, opponent='passive')
    _base_init(self, worker, task, *args, **kwargs)


def _reply(self, decision):
    p = decision.prompt
    order = self._v5_order
    if order and self.turn_team != self.team and p.kind == 'idle':
        options = p.options if order[0] == 'activate' else tuple(reversed(p.options))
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
        if len(done) > 1:
            scores = [evaluate(o.result.state) for o in done]
            compared += 1
            changed += min(scores) != max(scores)
            chosen.append(done[scores.index(min(scores))])
        else:
            chosen.append((done or good or group)[0])
    logger.info("AI V5.1: Python outputs=%d tasks=%d compared=%d different=%d",
                len(outputs), len(groups), compared, changed)
    return chosen


async def _hybrid(self, tasks, budget):
    explore = [t for t in tasks if t.playout and not t.forced]
    review = [t for t in tasks if not t.playout or t.forced]
    started = time.monotonic()
    if explore and self.native:
        limit = budget.model_copy(update=dict(time_cap_s=budget.time_cap_s * 0.35))
        outputs = await self._run_native(explore, limit)
        valid = [o for o in outputs or () if o.result.state and o.ours and not o.result.error]
        valid.sort(key=lambda o: evaluate(o.result.state), reverse=True)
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
            if len(seen) > 6 and plan[0] in openings:
                deferred.append(task)
                continue
            openings.add(plan[0])
            picks.append(task)
            if len(picks) == 8:
                break
        review.extend((picks + deferred)[:8])
        if not seen:
            review.extend(explore[:8])
        logger.info("AI V5.1: Rust shortlist %d/%d", min(8, len(seen)), len(explore))
    else:
        review.extend(explore[:24])
    remaining = budget.time_cap_s - (time.monotonic() - started)
    if remaining <= 0:
        return None
    # Baselines first so a deadline cannot starve later candidates.
    jobs = review + [replace(t, opponent=mode) for mode in _orders for t in review
                     if not t.forced and t.opponent == 'passive' and t.horizon == 'next_turn']
    native = self.native
    self.native = False
    try:
        results = await _base_run(self, jobs, budget.model_copy(update=dict(time_cap_s=remaining)))
        return _robust(results) if results and len(jobs) > len(review) else results
    finally:
        self.native = native


_Rollout.__init__ = _init_v5
_Rollout._their_choice = _reply
_Rollout._pick = _guided_pick
ReplaySimulator._run = _hybrid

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
    passed = next((scores[i] for i, o in singles.items() if o.kind == 'pass'), None)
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
            logger.info('AI V5.1: redundant backrow %s', o.label)
        elif passed is not None and scores[i] == passed and o.kind == 'activate' and spends_card(o, request.view):
            scores[i] -= 2


_Rollout._sim_state = _zone_state
SearchAgent._hold_back = _conserve
