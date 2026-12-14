@echo off
setlocal
cd /d "%~dp0"
wsl.exe -d Ubuntu -u root -- bash deploy/local/compose.sh start
if errorlevel 1 (pause & exit /b 1)
echo http://127.0.0.1:8080/
start "" "http://127.0.0.1:8080/"
