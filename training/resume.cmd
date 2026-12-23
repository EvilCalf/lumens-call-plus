@echo off
cd /d "%~dp0"
..\python\python.exe -X utf8 progress.py
..\python\python.exe -X utf8 download.py
..\python\python.exe -X utf8 progress.py
pause
