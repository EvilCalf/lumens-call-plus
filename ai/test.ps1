# Run in a fresh PowerShell process. Requires the installed game data and a compatible host.
param([int]$Multiplier = 0)
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$testDir = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$env:LUMENS_TEST_FOLDER = $testDir.FullName
$env:LUMENS_TEST_MULTIPLIER = "$Multiplier"
try {
& .\python\python.exe -B -X utf8 -c @'
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,'.')
from lumens_zh import ai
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
class Loader:
 def find_spec(self,fullname,path=None,target=None):
  if fullname in entries:
   return bootstrap.spec_from_loader(fullname,self,is_package=bool(entries[fullname][0]))
 def create_module(self,spec):return None
 def exec_module(self,m):
  pkg,o,n=entries[m.__name__]
  p=os.path.join(internal,*m.__name__.split('.'))
  m.__file__=os.path.join(p,'__init__.py') if pkg else p+'.py'
  if pkg:m.__path__=[p]
  exec(marshal.loads(zlib.decompress(im[s+o:s+o+n])),m.__dict__)
import _struct
sys.modules['struct']=_struct
sys.meta_path.insert(0,Loader())
import json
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
from ygo_ai.search.simulator import TIER_BUDGETS, SearchBudget
from ygo_ai import factory
from ygo_ai.config import AISettings, BackendKind
from ygo_ai.types import Tier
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
    Remove-Item -LiteralPath $testDir.FullName
}
