@echo off
rem Windows equivalent of the Makefile target of the same name.
cd /d "%~dp0.."
docker compose up -d --wait || exit /b 1
.venv\Scripts\python.exe -m app.cli setup || exit /b 1
if not exist app\static\index.html call "%~dp0web.cmd" || exit /b 1
echo App: http://localhost:8000
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
