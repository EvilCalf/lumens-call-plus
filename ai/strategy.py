# Loaded after ygo_ai.search.evaluate. Each search freezes its profile before
# comparing candidates so crossing an LP threshold never changes the rules.
from dataclasses import replace

#                  ATK   LP  cards traps  response armor recovery pressure forecast
PROFILES = {
    'build':     (.30, .25, 470, 240, 1.16, 1.05, 1.05, 1.20, .40),
    'break':     (.45, .40, 450, 180,  .88,  .85,  .85,  .95, .30),
    'react':     (.35, .35, 500, 210, 1.00, 1.15, 1.10, 1.35, .40),
    'endgame':   (.42, .40, 600, 200,  .95, 1.10, 1.40, 1.05, .50),
}


def profile_for(request, first):
    view = request.view or {}
    viewer = view.get('viewer')
    if view.get('turn_player', viewer) != viewer:
        return 'react'
    if request.turn <= 2 and first:
        return 'build'
    lp = view.get('team_lp') or ()
    if request.turn >= 3 and lp and min(lp) <= 1500:
        return 'endgame'
    if request.turn >= 4 and view.get('duelists'):
        hands = sum(len(d.get('hand') or ()) for d in view['duelists'])
        board = sum(sum(bool(c) for c in s.get('monsters', ())) for s in view.get('sides', ()))
        if hands + board <= 6:
            return 'endgame'
    return 'break'


def _life(lp, weight):
    # Continuous at 1500. Near lethal each remaining LP has full value.
    return min(lp, 1500) + max(0, lp-1500) * weight


_base_explain = explain


def explain(state, weights=DEFAULT_WEIGHTS):
    if state.winner is not None:
        return _base_explain(state, weights)
    atk, lp, cards, traps, *_ = PROFILES[getattr(state, '_mode', 'break')]
    if weights is DEFAULT_WEIGHTS:
        weights = replace(weights, board=atk, card=cards, backrow=traps, set_risk=260.,
                          lp_caution_per_hand=250., unfinished=850.)
    terms = _base_explain(state, weights)
    terms['lp'] = _life(state.ours.lp, lp) - _life(state.theirs.lp, lp)
    # Card advantage alone can reward passing into an empty-board attack.
    # Use this only after the ordinary evaluator stops estimating swings.
    if state.horizon_reached:
        def open_board(side, rival):
            if rival.monsters:
                return 0
            return min(850, sum(c.atk for c in side.monsters if c.attack_position) * .32)
        terms['open_board'] = (open_board(state.ours, state.theirs)
                               - open_board(state.theirs, state.ours))
    def reserve(side):
        return 160 * min(2, side.hand) + 80 * min(2, side.set_traps)
    terms['reserve'] = reserve(state.ours) - reserve(state.theirs)
    terms['zone_cost'] = -getattr(state, '_zone_cost', 0)
    terms['tactics'] = getattr(state, '_tactics', 0)
    return terms

import re


def classify(code, text, fast):
    # Text is an estimate. Reserve the top band for broad activation negates.
    once = 'once per turn' in text or 'once while face-up' in text
    stop = 0
    if fast or 'quick effect' in text:
        if 'negate' in text:
            broad = 'card or effect is activated' in text or 'activates a card or effect' in text
            stop = 1200 if broad else 720
        elif 'banish' in text or 'return it' in text:
            stop = 825
        elif 'destroy' in text:
            stop = 630
    if code in (27204311, 94145021, 32909498, 68304193):
        stop = 650
    if code in (14558127, 97268402):
        stop = 720
    armor = 0
    if 'unaffected by' in text:
        armor = 730
    elif 'cannot be destroyed' in text or 'cannot target this card' in text:
        armor = 450
    elif 'would be destroyed' in text:
        armor = 320
    revive = 'special summon this card from your gy' in text
    recycle = 360 if revive or 'if this card is sent to the gy' in text else 0
    starter = ('from your deck to your hand' in text or 'special summon' in text
               and 'from your deck' in text)
    lock = any(k in text for k in ('neither player can', 'your opponent cannot activate',
                                   'your opponent cannot special summon',
                                   'is banished instead', 'can only special summon once'))
    cost = re.search(r'detach (\d+)', text)
    return (stop, armor, recycle, int(cost[1]) if cost else 0,
            'discard 1 card' in text, once, starter, revive, lock)
