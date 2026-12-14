@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.11 -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -m pip install -r requirements-demo.txt || goto failed
echo Open http://127.0.0.1:8000/demo/
".venv\Scripts\python.exe" -m scripts.demo || goto failed
exit /b 0
:failed
echo Check Python 3.11, network access and the error above.
pause
exit /b 1
