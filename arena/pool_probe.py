"""Production pipe-pool probe, executed by the isolated arena seat bootstrap."""
import asyncio
import inspect
from dataclasses import replace


def worker_times(executor):
    import ctypes as ct
    get_times = ct.WinDLL('kernel32', use_last_error=True).GetProcessTimes
    get_times.argtypes = [ct.c_void_p] + [ct.POINTER(ct.c_uint64)]*4
    times = {}
    for proc in executor._procs:
        fields = [ct.c_uint64() for _ in range(4)]
        if not get_times(int(proc._handle), *map(ct.byref, fields)):
            raise ct.WinError(ct.get_last_error())
        times[proc.pid] = (fields[2].value + fields[3].value)/1e7
    return times


async def benchmark(size, jobs, reference, work):
    if size > 1 and m.low_memory():
        raise RuntimeError('insufficient memory for parallel probe')
    start = time.perf_counter()
    pool = m.RolloutPool(size, pipes=True, threads=False)
    sim = None
    try:
        executor = pool.executor
        async def batch(tasks):
            return await asyncio.gather(*(asyncio.wrap_future(pool.submit(t)) for t in tasks))

        await batch(jobs[:max(size, 12)])
        startup = time.perf_counter()-start
        ping = time.perf_counter()
        for _ in range(12):
            await asyncio.wrap_future(executor.submit(os.getpid))
        ping_ms = (time.perf_counter()-ping)*1000/12
        before = worker_times(executor)
        start = time.perf_counter()
        futures = [asyncio.wrap_future(pool.submit(t)) for t in jobs]
        submit_ms = (time.perf_counter()-start)*1000
        outputs = await asyncio.gather(*futures)
        elapsed = time.perf_counter()-start
        after = worker_times(executor)
        if before.keys()!=after.keys() or len(after)!=size:
            raise RuntimeError('worker set changed during measurement')
        cpu = [after[k]-before[k] for k in before]
        results = [(o.responses, o.result.model_dump()) for o in outputs]
        if reference and results!=reference:
            raise RuntimeError(f'worker count {size} changed rollout results')
        if not reference:
            reference.extend(results)
        done = sum(bool(m._complete(o)) for o in outputs)
        if done != len(jobs):
            raise RuntimeError(f'only {done}/{len(jobs)} rollouts completed')
        serial_ms = None
        if size == m.host_workers():
            start = time.perf_counter()
            serial = [await asyncio.wrap_future(pool.submit(t)) for t in jobs]
            serial_ms = round((time.perf_counter()-start)*1000)
            if [(o.responses, o.result.model_dump()) for o in serial] != reference:
                raise RuntimeError('serial and batched results differ')
        sim=m.ReplaySimulator(config=duel,setup=setup,seat=task.seat,policy=task.policy,pool=pool)
        hybrid = []
        for _ in range(3):
            start = time.monotonic()
            sim._deadline = start + m.DECISION_TIME_CAP_S
            outputs = await m._hybrid(sim,work,m.SearchBudget(time_cap_s=7.0))
            complete = sum(bool(m._complete(o)) for o in outputs or ())
            if not complete:
                raise RuntimeError('hybrid search failed')
            hybrid.append(dict(ms=round((time.monotonic()-start)*1000),complete=complete))
        return dict(workers=size, startup_and_warmup_ms=round(startup*1000),hybrid=hybrid,
                    serial_ms=serial_ms,
                    ping_ms=round(ping_ms,3), submit_ms=round(submit_ms,2),
                    ms=round(elapsed*1000), jobs=len(jobs), complete=done,
                    complete_per_s=round(done/elapsed,2), cpu_cores=round(sum(cpu)/elapsed,2),
                    worker_cpu_ms=[round(t*1000) for t in cpu])
    finally:
        try:
            native = getattr(sim,'_native_pool',None)
            if native is not None:
                close = getattr(native,'shutdown',None) or getattr(native,'close',None)
                if close:
                    result = close()
                    if inspect.isawaitable(result):
                        await result
        finally:
            pool.shutdown()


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
        root=replace(task,hide=True,horizon='end_of_turn',opponent='passive')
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
        default_workers=pool.workers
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
    measurements, reference = [], []
    if config.get('workers'):
        jobs=[replace(roots[i%len(roots)],rollout=i//len(roots)) for i in range(48)]
        for size in config['workers']:
            measurements.append(await benchmark(size,jobs,reference,work))
    emit(mode='production_pool',executor=type(executor).__name__,parent=os.getpid(),
         child=child,cases=cases,default_workers=default_workers,measurements=measurements)


asyncio.run(check_pool())
