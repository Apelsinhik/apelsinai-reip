@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Install the local Python environment first. See docs\07_release\One-Click-Startup-Guide.md.
    exit /b 1
)
".venv\Scripts\python.exe" -m scripts.local_app start %*
exit /b %ERRORLEVEL%
