"""Create temporary host images and relay only the chosen prompt answers."""
import contextlib
import json
import os
import shutil
import subprocess
import threading

from arena.job import ProcessJob
from arena.decks import content_dir
from lumens_zh import ai
from lumens_zh.paths import Game, ROOT

INTERNAL = ai.host.HOST.parent / '_internal'


def prepare(folder):
    data = ai.stock_image()
    (folder/'original.bin').write_bytes(data)
    (folder/'plus.bin').write_bytes(ai.build(data))
    (folder/ai.SEARCH_CONFIG).write_bytes(ai.search_config())


def refresh_search_config(folder):
    """Use the current config for the next spectator batch."""
    data = ai.search_config()
    (folder/ai.SEARCH_CONFIG).write_bytes(data)
    (folder/'workers'/'plus'/'_internal'/ai.SEARCH_CONFIG).write_bytes(data)


def prepare_workers(folder, versions=('original','plus')):
    """Frozen workers must load the same executable as their seat."""
    for version in versions:
        home = folder/'workers'/version
        home.mkdir(parents=True,exist_ok=True)
        internal = home/'_internal'
        shutil.copytree(INTERNAL,internal,dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(ai.LEGACY_INDEX,ai.SEARCH_CONFIG))
        if version=='plus':
            shutil.copyfile(folder/ai.SEARCH_CONFIG,internal/ai.SEARCH_CONFIG)
        shutil.copy2(folder/(version+'.bin'),home/'ygo-host.exe')


def worker_environment(game, internal, data):
    env = os.environ.copy()
    for name in ('YGO_INPROCESS','YGO_UPDATE_DIR','YGO_NATIVE','YGO_NATIVE_SIM',ai.SEARCH_CONFIG_ENV):
        env.pop(name,None)
    env.update(YGO_ROOT=str(game.runtime), YGO_CARD_DB_DIR=str(game.card_db_dir),
               OCGCORE_LIB=str(internal/'ygo_res/vendor/build/ocgcore.dll'),
               LOCALAPPDATA=str(data), TMP=str(data), TEMP=str(data))
    return env


def send(proc, value):
    proc.stdin.write(json.dumps(value).encode()+b'\n')
    proc.stdin.flush()


def read(proc, errors):
    for line in proc.stdout:
        if line.startswith(b'@'):
            return json.loads(line[1:])
    raise RuntimeError('对战进程退出 ' + errors.read_text(encoding='utf8',errors='replace')[-650:])


def kill(proc):
    if proc.poll() is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass


def reap(proc):
    try:
        proc.stdout.close()
        # Buffered stdin can retry a previously failed flush on close.
        # A dead/cancelled child cannot consume that data.
        with contextlib.suppress(OSError):
            proc.stdin.close()
    finally:
        proc.wait()


class Duel:
    def __init__(self, folder):
        self.folder = folder
        self.processes = []
        self.cancelled = threading.Event()
        self._guard = threading.Lock()
        self._job = None
        self.job_counts = None

    def process_counts(self):
        with self._guard:
            return self._job.counts() if self._job else self.job_counts

    def stop(self):
        self.cancelled.set()
        with self._guard:
            if self._job:
                self._job.terminate()
            else:
                for proc in self.processes:
                    kill(proc)

    def play(self, decks, versions, seed, lp, speed, frame, *, prefix=(), fixed_work=False,
             record=None, metrics_only=False, log_tag='seat', profile=False,
             production=False, replay=False, stop_after=None, branch=None, ai_log=False,
             max_decisions=800, policy=None):
        """replay skips search on prefix steps; stop_after ends the duel after that step."""
        if production and (speed is not None or fixed_work or profile):
            raise ValueError('游戏内搜索配置不能使用调试预算')
        game = Game()
        with contextlib.ExitStack() as stack:
            job = ProcessJob() if production else None
            if job:
                with self._guard:
                    self._job = job
                stack.callback(job.close)
            finished = False

            def launch(version, tag, **config):
                log = self.folder/f'{log_tag}{tag}.log'
                stderr = stack.enter_context(log.open('wb'))
                if production:
                    binary = self.folder/'workers'/version/'ygo-host.exe'
                    internal = binary.parent/'_internal'
                    isolated = self.folder/f'user-{log_tag}-{tag}'
                    isolated.mkdir(exist_ok=True)
                    env = worker_environment(game,internal,isolated)
                else:
                    binary, internal = self.folder/(version+'.bin'), INTERNAL
                    env = os.environ.copy()
                    env[ai.SEARCH_CONFIG_ENV] = str(self.folder/ai.SEARCH_CONFIG)
                with self._guard:
                    if self.cancelled.is_set():
                        raise RuntimeError('duel cancelled during startup')
                    proc = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive',
                        '-ExecutionPolicy','Bypass','-File','boot.ps1',str(internal)],
                        cwd=ROOT/'arena',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr,env=env)
                    stack.callback(reap,proc)
                    self.processes.append(proc)
                    if job:
                        try:
                            job.add(proc)
                        except OSError:
                            kill(proc)
                            raise
                proc.stdin.write(str(binary).encode()+b'\n')
                send(proc,dict(runtime=str(game.runtime),db=str(game.card_db_dir),
                               content_dir=str(content_dir(game)),
                               plus=version!='original',production=production,
                               **config))
                return proc,log

            try:
                seats = [launch(versions[i],str(i),seat=seat,fixed_work=fixed_work,
                                policy=policy,metrics_only=metrics_only,profile=profile,compare=bool(prefix),
                                replay=len(prefix) if replay else 0,branch=branch,ai_log=ai_log,
                                decks=decks,seed=seed,lp=lp,speed=speed,max_decisions=max_decisions)
                         for i,seat in enumerate(('p1','ai'))]
                while not self.cancelled.is_set():
                    a,b = [read(proc,log) for proc,log in seats]
                    if 'winner' in a or 'winner' in b:
                        if a.get('winner') != b.get('winner'):
                            raise ValueError('双方对战结果不一致')
                        frame(dict(a['final'],team=-1,label='对局结束',scores=[],ms=0))
                        finished = True
                        return dict(winner=a['winner'],searched=[a['searched'],b['searched']],
                                    bots=[a['bot'],b['bot']])
                    if (a['step'],a['kind']) != (b['step'],b['kind']) or bool(a.get('wait'))==bool(b.get('wait')):
                        raise ValueError('双方决策不同步，请换一个种子重试')
                    waiting = int(bool(b.get('wait')))
                    answer = (a,b)[1-waiting]
                    choice = prefix[answer['step']] if answer['step']<len(prefix) else answer['choice']
                    if record is not None:
                        record(answer['step'],choice)
                    send(seats[waiting][0],choice)
                    if prefix:
                        send(seats[1-waiting][0],choice)
                    if answer['frame']:
                        if fixed_work or prefix or record is not None:
                            answer['frame'].update(step=answer['step'], choice=answer['choice'],
                                                   kind=answer['kind'])
                        frame(answer['frame'])
                    if stop_after is not None and answer['step']>=stop_after:
                        return dict(winner=None,stopped=answer['step'])
            finally:
                try:
                    if job and finished:
                        with contextlib.suppress(TimeoutError):
                            self.job_counts = job.wait_empty(timeout=5)
                    if not self.job_counts:
                        self.stop()
                        if job:
                            self.job_counts = job.wait_empty()
                finally:
                    with self._guard:
                        self._job = None
                        if job:
                            # Close before reaping even if termination or
                            # accounting failed; kill-on-close is the fallback.
                            job.close()
