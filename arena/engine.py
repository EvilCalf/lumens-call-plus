"""Create temporary host images and relay only the chosen prompt answers."""
import contextlib
import json
import subprocess
import threading

from lumens_zh import ai, lua_traits
from lumens_zh.paths import Game, ROOT

INTERNAL = ai.host.HOST.parent / '_internal'


def prepare(folder):
    original = ai.host.HOST.with_name('ygo-host.pre-ai-2075.bak')
    if not original.exists():
        original = ai.host.HOST
    data = original.read_bytes()
    if ai.fingerprint(data) != ai.STOCK:
        raise ValueError('缺少匹配的 0.2.2075 原版 AI 文件')
    (folder/'original.bin').write_bytes(data)
    (folder/'plus.bin').write_bytes(ai.build(data))
    (folder/lua_traits.NAME).write_bytes(lua_traits.compile_index())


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

    def stop(self):
        self.cancelled.set()
        for proc in self.processes.copy():
            kill(proc)

    def play(self, decks, versions, seed, lp, speed, frame, *, prefix=(), fixed_work=False,
             record=None, metrics_only=False, log_tag='seat', profile=False):
        game = Game()
        with contextlib.ExitStack() as stack:
            def launch(version, tag, **config):
                log = self.folder/f'{log_tag}{tag}.log'
                stderr = stack.enter_context(log.open('wb'))
                proc = subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive',
                    '-ExecutionPolicy','Bypass','-File','boot.ps1',str(INTERNAL)],
                    cwd=ROOT/'arena',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr)
                stack.callback(reap,proc)
                self.processes.append(proc)
                if self.cancelled.is_set():
                    kill(proc)
                    raise RuntimeError('duel cancelled during startup')
                proc.stdin.write(str(self.folder/(version+'.bin')).encode()+b'\n')
                send(proc,dict(runtime=str(game.runtime),db=str(game.card_db_dir),
                               plus=version!='original',**config))
                return proc,log

            try:
                seats = [launch(versions[i],str(i),seat=seat,fixed_work=fixed_work,
                                metrics_only=metrics_only,profile=profile,compare=bool(prefix),
                                decks=decks,seed=seed,lp=lp,speed=speed)
                         for i,seat in enumerate(('p1','ai'))]
                while not self.cancelled.is_set():
                    a,b = [read(proc,log) for proc,log in seats]
                    if 'winner' in a or 'winner' in b:
                        if a.get('winner') != b.get('winner'):
                            raise ValueError('双方对战结果不一致')
                        frame(dict(a['final'],team=-1,label='对局结束',scores=[],ms=0))
                        return dict(winner=a['winner'],searched=[a['searched'],b['searched']])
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
                            answer['frame'].update(step=answer['step'], choice=answer['choice'])
                        frame(answer['frame'])
            finally:
                self.stop()
