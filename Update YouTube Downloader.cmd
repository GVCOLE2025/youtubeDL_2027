@echo off
set "APP=%~dp0"
if not exist "%APP%.venv\Scripts\python.exe" python -m venv "%APP%.venv"
"%APP%.venv\Scripts\python.exe" -m pip install --upgrade -r "%APP%requirements.txt"
pause
