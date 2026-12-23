"""Windows host adapter. Evaluate JSON weights only for single-seat idle menus."""
import json
import math
import logging
from pathlib import Path

def read_policy(path):
    model=json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if type(model.get('version')) is not int or model['version']<1:
        raise ValueError('Expected a trained policy')
    weights=model['weights']
    if not isinstance(weights,dict) or not weights or not all(
            type(v) in (int,float) and math.isfinite(v) and abs(v)<1e6 for v in weights.values()):
        raise ValueError('Invalid policy weights')
    return weights

def choose(request,weights):
    if request.kind!='idle' or len(request.options)<2 or not request.view:
        return None
    view=request.view
    if len(view['duelists'])!=2:
        return None
    duelist=view['duelists'][request.duelist]
    seat=duelist['team']
    sides=view['sides']
    lp=view['team_lp']
    context=[request.phase,min(request.turn,5),len(duelist['hand']),
             sum(map(bool,sides[seat]['monsters'])),sum(map(bool,sides[1-seat]['monsters'])),
             lp[seat]<lp[1-seat]]
    scores=[]
    for option in request.options:
        k=str(option.kind)
        code=(option.details or {}).get('code',0)
        keys=[k,f'{k}@{code}']+[f'{k}/{i}/{v}' for i,v in enumerate(context)]
        scores.append(sum(weights.get(key,0.) for key in keys))
    if max(scores)==min(scores):
        return None
    return request.options[scores.index(max(scores))].id

def install(folder):
    path=Path(folder)/'lumens-policy.json'
    if not path.is_file():
        return
    from ygo_ai.search.agent import SearchAgent
    from ygo_host.duel.simulator import Decision
    weights=read_policy(path)
    original=SearchAgent.decide
    if getattr(original,'lumens_policy',False):
        return
    async def decide(self,request):
        try:
            option=choose(request,weights)
            if option is not None:
                return Decision(option_ids=[option])
        except Exception:
            logging.exception('Lumens policy fallback')
        return await original(self,request)
    decide.lumens_policy=True
    SearchAgent.decide=decide
    logging.info('Lumens policy loaded, %d weights',len(weights))
