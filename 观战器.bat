@echo off
cd /d "%~dp0"
python\python.exe -X utf8 arena\server.py
if errorlevel 1 pause
