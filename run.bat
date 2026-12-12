@echo off
cd /d "%~dp0"
set "PY=py"
where py >nul 2>nul || set "PY=python"
%PY% -m pip install -r requirements.txt --quiet
if errorlevel 1 goto piperr
%PY% main.py
if errorlevel 1 pause
exit /b 0
:piperr
echo Failed to install dependencies.
pause
exit /b 1
