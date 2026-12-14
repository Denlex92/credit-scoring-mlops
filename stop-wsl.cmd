@echo off
setlocal
cd /d "%~dp0"
wsl.exe -d Ubuntu -u root -- bash deploy/local/compose.sh stop
if errorlevel 1 pause
