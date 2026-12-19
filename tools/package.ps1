$ErrorActionPreference = 'Stop'
Set-Location "$PSScriptRoot/.."
New-Item -ItemType Directory -Force dist | Out-Null
git archive --format=zip --prefix=lumens-call-plus/ -o dist/lumens-call-plus.zip HEAD -- README.md 增强包.bat launcher.py patch.py python data lumens_zh ai translations
if ($LASTEXITCODE) { throw 'git archive failed' }
