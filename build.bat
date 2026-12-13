@echo off
cd /d "%~dp0"
set "PY=py"
where py >nul 2>nul || set "PY=python"
%PY% -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto fail
%PY% -m PyInstaller --noconfirm --onefile --noconsole --windowed --name ChessOverlay --add-data "shapes.npz;." --add-data "icons;icons" main.py
if errorlevel 1 goto fail
echo.
echo Done: dist\ChessOverlay.exe
echo Put the stockfish folder next to the exe.
pause
exit /b 0
:fail
echo Build failed.
pause
exit /b 1
