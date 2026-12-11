@echo off
rem Run RouterForge from source (Windows). Prefer the ready-made RouterForge.exe from GitHub Releases.
cd /d "%~dp0\.."
where py >nul 2>nul || (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
if not exist .venv (py -3 -m venv .venv && .venv\Scripts\pip install -q -e .[gui,secure,pdf])
.venv\Scripts\python -m routerforge gui
