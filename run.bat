@echo off
cd /d "%~dp0"
if "%~1"=="" (
    start "" pythonw.exe watcher.py
) else (
    python watcher.py %*
)
