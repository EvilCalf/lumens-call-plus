# Run in a fresh PowerShell process. Requires the installed game data and its stock AI backup (ygo-host.pre-ai.bak).
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..')
$testDir = New-Item -ItemType Directory -Path (Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString()))
$env:LUMENS_TEST_INDEX = $testDir.FullName
try {
& .\python\python.exe -B -X utf8 -c @'
import os
import sys
from pathlib import Path
sys.path.insert(0,'.')
from lumens_zh import ai, lua_traits
lab=Path(os.environ['LUMENS_TEST_INDEX'])
data=ai.backup_path().read_bytes()
assert ai.fingerprint(data)==ai.STOCK
image=ai.build(data)
slots=sorted(ai.slots(data),key=lambda s:s.start)
assert len(data)==len(image)
for start, end in zip([0]+[s.stop for s in slots],[s.start for s in slots]+[len(data)]):
    assert data[start:end]==image[start:end]
(lab/'plus.bin').write_bytes(image)
(lab/lua_traits.NAME).write_bytes(lua_traits.compile_index())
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
lab=bytes.fromhex('INDEX_HEX').decode()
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
import hashlib
modules=('ygo_ai.search.simulator','ygo_ai.search.evaluate','ygo_engine.hidden',
         'ygo_host.duel.sim_opponent','ygo_host.duel.native_sim','ygo_host.duel.simulator')
print('AI fingerprint:',hashlib.sha256(b''.join(im[s+o:s+o+n] for _,o,n in map(entries.get,modules))).hexdigest(),flush=True)
import ygo_host.duel.simulator as m
from ygo_ai.search.simulator import lua_index
sys._MEIPASS=internal+'/missing-test-index'
assert lua_index()=={}
lua_index.cache_clear()
sys._MEIPASS=lab
assert lua_index()
sys._MEIPASS=internal
print(m.RolloutTask,m._Rollout)
exec(open('ai/regression.py',encoding='utf8').read())
sys.stdout.flush()
'@.Replace('INDEX_HEX',([BitConverter]::ToString([Text.Encoding]::UTF8.GetBytes($testDir.FullName))).Replace('-','')))
if ($status -ne 0) { throw 'AI regression failed' }
} finally {
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'lumens-plus-effects-v6.json.z') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath (Join-Path $testDir.FullName 'plus.bin') -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $testDir.FullName
}
