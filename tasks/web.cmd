@echo off
rem Windows equivalent of the Makefile target of the same name.
cd /d "%~dp0.."
cd web || exit /b 1
call npm ci || exit /b 1
call npm run build
