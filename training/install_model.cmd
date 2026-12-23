@echo off
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag a trained policy-N.json onto this file to install.
  pause
  exit /b 1
)
"..\python\python.exe" -X utf8 install_model.py "%~f1"
pause
