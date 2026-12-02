@echo off
chcp 65001 >nul
cd /d "%~dp0..\.."
start "" "http://127.0.0.1:8765/"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m mpp dashboard --host 127.0.0.1 --port 8765
) else (
    python -m mpp dashboard --host 127.0.0.1 --port 8765
)
pause
