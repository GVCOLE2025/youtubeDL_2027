@echo off
setlocal
set "APP=%~dp0"
if not exist "%APP%.venv\Scripts\python.exe" (
    echo Creating Python environment...
    python -m venv "%APP%.venv" || goto :error
    "%APP%.venv\Scripts\python.exe" -m pip install --upgrade pip
    "%APP%.venv\Scripts\python.exe" -m pip install -r "%APP%requirements.txt" || goto :error
)
start "" "%APP%.venv\Scripts\pythonw.exe" "%APP%yt_downloader_gui.py"
exit /b 0
:error
echo Setup failed. Make sure Python 3.10+ is installed from python.org and on PATH.
pause
exit /b 1
