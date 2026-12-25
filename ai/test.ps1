# Run in a fresh PowerShell process. Requires the installed game data and a compatible host.
param([int]$Multiplier = 0, [switch]$Online)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$testDir = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$env:LUMENS_TEST_FOLDER = $testDir.FullName
$env:LUMENS_TEST_MULTIPLIER = "$Multiplier"
$env:LUMENS_TEST_ONLINE = "$([int]$Online.IsPresent)"
try {
& .\python\python.exe -B -X utf8 -c @'
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,'.')
from lumens_zh import ai, online_ai
from lumens_zh.paths import Game
lab=Path(os.environ['LUMENS_TEST_FOLDER'])
data=ai.stock_image()
stock=ai.fingerprint(data)
assert stock in ai.STOCK_TO_PLUS
image=ai.build(data)
slots=sorted(ai.slots(data,ai.PATCH_MODULES),key=lambda slot:slot.start)
assert len(data)==len(image)
for start, end in zip([0]+[s.stop for s in slots],[s.start for s in slots]+[len(data)]):
    assert data[start:end]==image[start:end]
(lab/'plus.bin').write_bytes(image)
(lab/'original.bin').write_bytes(data)
(lab/ai.SEARCH_CONFIG).write_bytes(json.dumps({
    'boss_multiplier': int(os.environ['LUMENS_TEST_MULTIPLIER']) or ai.search_multiplier()
}).encode('ascii'))
assert ai.fingerprint(image)==ai.STOCK_TO_PLUS[stock]
if os.environ['LUMENS_TEST_ONLINE']=='1':
    game=Game()
    assert game.update is not None
    sources={}
    for module,suffix in online_ai.suffixes().items():
        path=game.update/'py'/(module.replace('.','/')+'.py')
        base=online_ai._stock(module,path.read_bytes(),suffix)
        sources[module]={'original':base.decode('utf8'), 'patched':(base+suffix).decode('utf8')}
    (lab/'online.json').write_text(json.dumps({'root':str(game.update/'py'),'sources':sources}),encoding='utf8')
'@
if ($LASTEXITCODE) { throw 'AI image or index build failed' }
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class GamePy {
[DllImport("kernel32.dll",CharSet=CharSet.Unicode)] public static extern bool SetDllDirectory(string path);
[DllImport("python314.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] public static extern void Py_SetPath(string path);
[DllImport("python314.dll")] public static extern void Py_Initialize();
[DllImport("python314.dll")] public static extern int PyRun_SimpleString(string code);
}
'@
$internal=(Resolve-Path ../app/resources/sidecar/_internal).Path
[GamePy]::SetDllDirectory($internal)
[GamePy]::Py_SetPath("$internal\base_library.zip;$internal")
[GamePy]::Py_Initialize()
$status = [GamePy]::PyRun_SimpleString(@'

import sys,os,marshal,zlib
lab=bytes.fromhex('FOLDER_HEX').decode()
config=os.path.join(lab,'lumens-plus-search.json')
os.environ['LUMENS_PLUS_SEARCH_CONFIG']=config
with open(os.path.join(lab,'plus.bin'),'rb') as f:
 im=f.read()
s=im.rindex(b'PYZ'+bytes(1))
entries=dict(marshal.loads(im[s+int.from_bytes(im[s+8:s+12],'big'):]))
internal=sys.path[1]
sys._MEIPASS=internal
import _frozen_importlib as bootstrap
online=None
class Loader:
 def source(self,name):
  if online is None:return None
  base=os.path.join(online['root'],*name.split('.'))
  pkg=os.path.join(base,'__init__.py')
  if os.path.isfile(pkg):return pkg,True
  if os.path.isfile(base+'.py'):return base+'.py',False
  return None
 def find_spec(self,fullname,path=None,target=None):
  source=self.source(fullname)
  if source:return bootstrap.spec_from_loader(fullname,self,is_package=source[1])
  if fullname in entries:
   return bootstrap.spec_from_loader(fullname,self,is_package=bool(entries[fullname][0]))
 def create_module(self,spec):return None
 def exec_module(self,m):
  source=self.source(m.__name__)
  if source:
   m.__file__,pkg=source
   if pkg:m.__path__=[os.path.dirname(m.__file__)]
   if m.__name__ in online['sources']:
    code=online['sources'][m.__name__]['patched']
   else:
    with open(m.__file__,'rb') as f:code=f.read()
   exec(compile(code,m.__file__,'exec'),m.__dict__)
   return
  pkg,o,n=entries[m.__name__]
  p=os.path.join(internal,*m.__name__.split('.'))
  m.__file__=os.path.join(p,'__init__.py') if pkg else p+'.py'
  if pkg:m.__path__=[p]
  exec(marshal.loads(zlib.decompress(im[s+o:s+o+n])),m.__dict__)
import _struct
sys.modules['struct']=_struct
sys.meta_path.insert(0,Loader())
import json
if os.path.isfile(os.path.join(lab,'online.json')):
 with open(os.path.join(lab,'online.json'),encoding='utf8') as f:
  online=json.load(f)
from types import ModuleType
name='ygo_ai.search.simulator'
pkg,o,n=entries[name]
with open(os.path.join(lab,'original.bin'),'rb') as f:
 stock=f.read()
stock_start=stock.rindex(b'PYZ'+bytes(1))
def verified_original(module):
 _,o,n=entries[module]
 base=marshal.loads(zlib.decompress(stock[stock_start+o:stock_start+o+n]))
 wrapped=marshal.loads(zlib.decompress(im[s+o:s+o+n]))
 embedded,= [c for c in wrapped.co_consts if isinstance(c,type(base))]
 compact=base.replace(co_consts=("",)+base.co_consts[1:])
 assert embedded in (base,compact,compact.replace(co_linetable=b"")), module
 return base
base=verified_original(name)
verified_original('ygo_ai.factory')
if online:
 base=compile(online['sources'][name]['original'],name,'exec')
from ygo_ai.search.simulator import TIER_BUDGETS, SearchBudget
from ygo_ai import factory
from ygo_ai.config import AISettings, BackendKind
from ygo_ai.types import Tier
if online:
 assert factory.__file__.startswith(online['root'])
 assert sys.modules[name].__file__.startswith(online['root'])
patched_module=sys.modules[name]
original_module=ModuleType(name)
sys.modules[name]=original_module
exec(base,original_module.__dict__)
sys.modules[name]=patched_module
assert TIER_BUDGETS.keys()==original_module.TIER_BUDGETS.keys()
with open(config,encoding='utf-8') as f:
 factor=json.load(f)['boss_multiplier']
expected={k:v*factor for k,v in original_module.TIER_BUDGETS[Tier.BOSS].items()}
for tier, base_budget in original_module.TIER_BUDGETS.items():
 assert TIER_BUDGETS[tier]==expected, (tier,TIER_BUDGETS[tier],expected)
 effective=SearchBudget.for_tier(tier)
 assert {k:getattr(effective,k) for k in expected}==expected, (tier,effective)
 agent=factory.build_agent(tier,AISettings(backend=BackendKind.SEARCH))
 assert agent.rollout_policy.tier==Tier.BOSS
 print(tier,base_budget,'->',expected)
import ygo_host.duel.simulator
print('Only search budgets and local Bot tier selection changed; all tiers verified')
sys.stdout.flush()
'@.Replace('FOLDER_HEX',([BitConverter]::ToString([Text.Encoding]::UTF8.GetBytes($testDir.FullName))).Replace('-','')))
if ($status -ne 0) { throw 'AI regression failed' }
} finally {
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'original.bin') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'plus.bin') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'lumens-plus-search.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'online.json') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $testDir.FullName
}
