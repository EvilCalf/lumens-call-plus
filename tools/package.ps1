$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/.."
New-Item -ItemType Directory -Force dist | Out-Null
git archive --format=zip --prefix=zh-patch/ -o dist/lumens-call-zh.zip HEAD -- README.md 汉化补丁.bat launcher.py patch.py python data lumens_zh translations
if ($LASTEXITCODE) { throw 'git archive failed' }
