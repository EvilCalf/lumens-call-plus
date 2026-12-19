# Loaded in ygo_host.duel.simulator, including its Python workers.
from dataclasses import replace
from ygo_ai.search.evaluate import evaluate

_base_pick = _Rollout._pick
_base_run = ReplaySimulator._run


def _guided_pick(self, request):
    # Playouts have no fixed first move. Carry only our own proposed steps.
    plan = self.task.first_ids
    index = len(self.ours)
    if self.task.playout and index < len(plan):
        ids, offered = plan[index]
        if ids and tuple(o.label for o in request.options) == offered:
            if set(ids).issubset(o.id for o in request.options):
                return list(ids), None
    return _base_pick(self, request)


async def _hybrid(self, tasks, budget):
    if not self.native:
        return await _base_run(self, tasks, budget)
    explore = [t for t in tasks if t.playout and not t.forced]
    review = [t for t in tasks if not t.playout or t.forced]
    started = time.monotonic()
    if explore:
        limit = budget.model_copy(update=dict(time_cap_s=budget.time_cap_s * 0.45))
        outputs = await self._run_native(explore, limit)
        valid = [o for o in outputs or () if o.result.state and o.ours and not o.result.error]
        valid.sort(key=lambda o: evaluate(o.result.state), reverse=True)
        by_id = {t.rollout: t for t in explore}
        seen = set()
        for output in valid:
            plan = tuple((tuple(s.option_ids), tuple(s.offered)) for s in output.ours)
            if plan in seen:
                continue
            seen.add(plan)
            review.append(replace(by_id[output.result.rollout], first_ids=plan))
            if len(seen) == 4:
                break
        if not seen:
            review.extend(explore[:4])
        logger.info("AI V4: Rust shortlist %d/%d, Python review %d", len(seen), len(explore), len(review))
    remaining = budget.time_cap_s - (time.monotonic() - started)
    if remaining <= 0:
        return None
    # Use the same simulator so worker failures and replay mismatches persist.
    native = self.native
    self.native = False
    try:
        return await _base_run(self, review, budget.model_copy(update=dict(time_cap_s=remaining)))
    finally:
        self.native = native


_Rollout._pick = _guided_pick
ReplaySimulator._run = _hybrid
