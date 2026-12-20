"""Production pipe-pool probe, executed by the isolated arena seat bootstrap."""
import asyncio
import inspect
from dataclasses import replace


async def check_pool():
    pool=m.host_pool()
    executor=pool.executor
    assert type(executor).__name__=='PipeExecutor', type(executor)
    sim=m.ReplaySimulator(config=duel,setup=setup,seat=task.seat,policy=task.policy,pool=pool)
    native_jobs=[]
    mode='native'
    run_native=sim._run_native

    async def observed(tasks,budget):
        result=[] if mode=='empty' else await run_native(tasks,budget)
        native_jobs.append((len(tasks),sum(bool(o.ours and o.result.state and not o.result.error)
                                          for o in result or ())))
        return result

    sim._run_native=observed
    try:
        child=await asyncio.wait_for(asyncio.wrap_future(executor.submit(os.getpid)),15)
        assert child!=os.getpid()
        root=replace(task,hide=True,horizon='next_turn',opponent='passive')
        for step in range(32):
            pending=worker.snapshot(root).pending
            assert pending is not None
            prompt=pending.prompt
            if prompt.player==0 and prompt.kind=='idle':
                break
            option=next((o for o in prompt.options if o.kind in ('pass','to_end')),None)
            assert option is not None
            root=replace(root,key=f'probe:{step}',prefix=(*root.prefix,prompt.encode(option.index)))
        else:
            raise RuntimeError('no first-turn prompt')
        roots=[replace(root,playout=False,candidate=i,first=prompt.encode(o.index),
                       first_ids=(m.option_id(o.index),)) for i,o in enumerate(prompt.options[:4])]
        work=[*roots,*(replace(root,candidate=-1,rollout=i) for i in range(6))]
        sample=await asyncio.wait_for(asyncio.wrap_future(pool.submit(roots[0])),15)
        assert m._complete(sample), sample.result.error
        cases={}
        for mode in ('native','off','empty'):
            native_jobs.clear()
            if mode!='native':
                sim.native=mode=='empty'
            start=time.monotonic()
            sim._deadline=start+m.DECISION_TIME_CAP_S
            results=await m._hybrid(sim,work,m.SearchBudget(time_cap_s=7.0))
            elapsed=round((time.monotonic()-start)*1000)
            completed=sum(m._complete(o) for o in results or ())
            assert completed, mode
            if mode=='native':
                assert any(usable for _,usable in native_jobs), native_jobs
            elif mode=='off':
                assert not native_jobs, native_jobs
            else:
                assert native_jobs and not any(usable for _,usable in native_jobs), native_jobs
            cases[mode]=dict(native=list(native_jobs),complete=completed,ms=elapsed)
        emit(mode='production_pool',executor=type(executor).__name__,parent=os.getpid(),
             child=child,cases=cases)
    finally:
        native=getattr(sim,'_native_pool',None)
        for obj in (native,pool):
            close=next((getattr(obj,name) for name in ('shutdown','close') if hasattr(obj,name)),None)
            if close:
                out=close()
                if inspect.isawaitable(out):
                    await out
            elif obj is pool:
                executor.shutdown()


asyncio.run(check_pool())
