"""Create temporary host images and relay only the chosen prompt answers."""
import contextlib
import json
import subprocess
import threading
from pathlib import Path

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


class Duel:
    def __init__(self, folder):
        self.folder = folder
        self.processes = []
        self.cancelled = threading.Event()

    def stop(self):
        self.cancelled.set()
        for proc in self.processes.copy():
            if proc.poll() is None:
                proc.kill()

    def play(self, decks, versions, seed, lp, speed, frame):
        game = Game()
        logs = [self.folder/f'seat{i}.log' for i in range(2)]
        with contextlib.ExitStack() as stack:
            try:
                for i, seat in enumerate(('p1','ai')):
                    log = stack.enter_context(logs[i].open('wb'))
                    p = stack.enter_context(subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive',
                        '-ExecutionPolicy','Bypass','-File','boot.ps1',str(INTERNAL)],
                        cwd=ROOT/'arena', stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log))
                    self.processes.append(p)
                    if self.cancelled.is_set():
                        return
                    p.stdin.write(str(self.folder/(versions[i]+'.bin')).encode()+b'\n')
                    send(p,dict(runtime=str(game.runtime), db=str(game.card_db_dir), seat=seat,
                                plus=versions[i]=='plus',
                                decks=decks, seed=seed, lp=lp, speed=speed))
                while not self.cancelled.is_set():
                    a,b = [read(proc,log) for proc,log in zip(self.processes,logs)]
                    if 'winner' in a or 'winner' in b:
                        if a.get('winner') != b.get('winner'):
                            raise ValueError('双方对战结果不一致')
                        frame(dict(a['final'],team=-1,label='对局结束',scores=[],ms=0))
                        return dict(winner=a['winner'],searched=[a['searched'],b['searched']])
                    if (a['step'],a['kind']) != (b['step'],b['kind']) or bool(a.get('wait'))==bool(b.get('wait')):
                        raise ValueError('双方决策不同步，请换一个种子重试')
                    waiting = int(bool(b.get('wait')))
                    answer = (a,b)[1-waiting]
                    send(self.processes[waiting],answer['choice'])
                    if answer['frame']:
                        frame(answer['frame'])
            finally:
                self.stop()
