# Loaded after ygo_ai.search.evaluate. Each search freezes its profile before
# comparing candidates so crossing an LP threshold never changes the rules.
from dataclasses import replace

#                 ATK   LP  cards backrow  stops armor recovery pressure
PROFILES = {
    'build':     (.22, .16,   0,   0, 1.48, 1.02, .00, .65),
    'break':     (.43, .65, 390, 140,  .92,  .80, .72, .65),
    'react':     (.30, .55,   0,   0, 1.10, 1.00, .00, .00),
}


def profile_for(request, first=None):
    view = request.view or {}
    viewer = view.get('viewer')
    active = view.get('turn_player') or viewer
    if viewer and active != viewer:
        # Both seats of a tag team share the turn.
        from ygo_ai.search.agent import _team
        if _team(active) != _team(viewer):
            return 'react'
    return 'build' if getattr(request, 'turn', 1) == 1 and first is not False else 'break'


def _life(lp, weight):
    # Continuous at 1500. Near lethal each remaining LP has full value.
    return min(lp, 1500) + max(0, lp-1500) * weight


def _own_life(state):
    lp = max(0, state.ours.lp)
    paid = getattr(state, '_own_lp_paid', 0)
    return min(1500,lp) + .04*max(0,lp+paid-1500)


_base_explain = explain


def explain(state, weights=DEFAULT_WEIGHTS):
    if state.winner is not None:
        return _base_explain(state, weights)
    mode = getattr(state, '_mode', 'break')
    enemy_lp = max(0,state.theirs.lp-getattr(state,'_enemy_healed',0))
    life = _own_life(state)
    draws = min(3,getattr(state,'_own_draws',0))
    if mode == 'break':
        return {'enemy_lp': -enemy_lp,
                'enemy_monsters': -sum(500 + .35 * max(0, power(monster))
                                       for monster in state.theirs.monsters),
                'enemy_monster_effects': -getattr(state, '_enemy_monster_effects', 0),
                'enemy_backrow': -350 * state.theirs.spell_traps,
                'uncertain_battle_removal': -getattr(state, '_uncertain_removal', 0),
                'special_win_tie': getattr(state, '_special_win', 0) / 1_000_000,
                'defense_tie': min(6000, getattr(state, '_break_reserve', 0)) / 1_000_000,
                'own_lp_tie': .001*life/(life+2048),
                'draw_tie': .001*draws,
                'sample': getattr(state, '_sample_adjust', 0)}
    atk, lp, cards, traps, *_ = PROFILES[mode]
    if mode == 'react':
        ours, rival = state.ours, state.theirs
        enemy = sum(280 + .25*max(0,power(c)) for c in rival.monsters)
        enemy += getattr(state, '_enemy_board', 0) + getattr(state, '_development', 0)
        board = sum(200 + atk*max(0,power(c)) for c in ours.monsters)
        board += 120*bool(ours.monsters) + getattr(state, '_tactics', 0)
        # Bounded tiers leave every full point of the preceding tier intact.
        return {'enemy_development': -round(enemy),
                'own_board': min(30000,round(board))/262144,
                'own_lp': .125*(life/(life+2048))/262144,
                'unfinished': -850 if not state.horizon_reached else 0,
                'sample': getattr(state, '_sample_adjust', 0)}
    if weights is DEFAULT_WEIGHTS:
        weights = replace(weights, board=atk, card=cards, backrow=traps, set_risk=260.,
                          lp_caution_per_hand=250., unfinished=850.)
    terms = _base_explain(state, weights)
    terms['lp'] = life - _life(enemy_lp, lp)
    terms['effect_draws'] = draws*14
    # Card advantage alone can reward passing into an empty-board attack.
    # Use this only after the ordinary evaluator stops estimating swings.
    if state.horizon_reached:
        def open_board(side, rival):
            if rival.monsters:
                return 0
            return min(850, sum(c.atk for c in side.monsters if c.attack_position) * .32)
        terms['open_board'] = (open_board(state.ours, state.theirs)
                               - open_board(state.theirs, state.ours))
    terms['tactics'] = getattr(state, '_tactics', 0)
    terms['special_win'] = getattr(state, '_special_win', 0)
    terms['combat'] = getattr(state, '_combat', 0)
    terms['sample'] = getattr(state, '_sample_adjust', 0)
    return terms

def paired(outputs, log):
    groups={}
    def signature(out):
        menus=getattr(out.result.state,'_menus',())
        if out.ours and len(menus)==len(out.ours) and all(menus):
            return tuple((tuple(step.option_ids),menu) for step,menu in zip(out.ours,menus))
    for out in outputs:
        r=out.result
        if not r.playout:
            yield out
            continue
        s=r.state
        if not r.error and s and (s.winner or s.horizon_reached) and (line:=signature(out)):
            scenario=getattr(s,'_scenario',None)
            if scenario in (None,('passive',())) or not scenario[1]:
                groups.setdefault(r.rollout,{}).setdefault(scenario,{})[r.candidate==-2]=out,line
    eligible={}
    for rollout, scenarios in groups.items():
        matched={}
        for scenario, samples in scenarios.items():
            if len(samples)!=2:
                continue
            (out,line),(alt,alt_line)=samples[False],samples[True]
            a,b=out.result.state,alt.result.state
            if line==alt_line and a.winner==b.winner:
                x,y=evaluate(a),evaluate(b)
                matched[scenario]=((x+y)/2,out,(y-x)/2)
        if ('passive',()) in matched or None in matched:
            eligible[rollout]=matched
    if eligible:
        shared=set.intersection(*(set(matched) for matched in eligible.values()))
        for rollout,matched in sorted(eligible.items()):
            cases=sorted(matched.keys() & shared or matched.keys() & {None,('passive',())},key=repr)
            score,out,adjust=min((matched[k] for k in cases),key=lambda t:t[0])
            if not out.result.state.winner:
                object.__setattr__(out.result.state,'_sample_adjust',adjust)
            log.info('AI: verified sample pair line=%d score=%.0f',rollout,score)
            yield out
