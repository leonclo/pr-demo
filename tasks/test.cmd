@echo off
rem Windows equivalent of the Makefile target of the same name.
cd /d "%~dp0.."
.venv\Scripts\python.exe -m pytest -q %*
