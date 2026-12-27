@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" -B -X utf8 desktop.py
if errorlevel 1 pause
