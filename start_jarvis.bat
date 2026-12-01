@echo off
REM Double-click this to wake JARVIS on Windows.
cd /d "%~dp0"
if exist ".venv\Scripts\activate.bat" call .venv\Scripts\activate.bat
python jarvis.py %*
pause
