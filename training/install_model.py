"""Install the policy adapter into an existing Windows translation hook."""
import argparse,os,sys,shutil,tempfile
from pathlib import Path

root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root),str(root/'training')]
from game_policy import read_policy
from lumens_zh.paths import Game
from lumens_zh.frozen_host import PATCH_DIR

def atomic(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(data)
    os.replace(f.name,path)

def deploy(folder,model):
    hook=folder/'zh_hook.py'
    target=folder/'lumens-policy.json'
    if model is None:
        target.unlink(missing_ok=True)
        return
    read_policy(model)
    current=hook.read_bytes()
    marker=b'# LUMENS RL ADAPTER'
    if marker not in current:
        if b'def install(' not in current:
            raise ValueError('Unexpected zh_hook.py')
        src=(root/'lumens_zh/zh_hook.py').read_bytes()
        patched=current+b'\n'+src[src.index(marker):]
        compile(patched,str(hook),'exec')
        backup=folder/'zh_hook.before-rl.bak'
        if not backup.exists():
            shutil.copy2(hook,backup)
        atomic(hook,patched)
    atomic(folder/'game_policy.py',(root/'training/game_policy.py').read_bytes())
    atomic(target,model.read_bytes())

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('model',type=Path,nargs='?')
    parser.add_argument('--disable',action='store_true')
    args=parser.parse_args()
    if bool(args.model)==args.disable:
        parser.error('Pass a policy file or --disable')
    folder=Game().host_pkg or PATCH_DIR
    if not (folder/'zh_hook.py').is_file():
        parser.error('Apply the Chinese patch first')
    deploy(folder,args.model)
    print('Disabled' if args.disable else 'Installed',folder)
