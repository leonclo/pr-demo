@echo off
rem Windows equivalent of the Makefile target of the same name.
cd /d "%~dp0.."
if not exist .venv python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
call "%~dp0web.cmd"
