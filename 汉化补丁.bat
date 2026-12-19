@echo off
rem Lumen's Call zh-patch: the menu is printed by patch.py (cmd misreads UTF-8 Chinese in .bat files)
cd /d "%~dp0"
python\python.exe launcher.py
if errorlevel 1 pause
