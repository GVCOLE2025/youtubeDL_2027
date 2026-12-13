#!/usr/bin/env sh
# Linux/macOS launcher: creates .venv on first run, then starts the GUI.
APP="$(cd "$(dirname "$0")" && pwd)"
if [ ! -x "$APP/.venv/bin/python" ]; then
    python3 -m venv "$APP/.venv" && "$APP/.venv/bin/pip" install -r "$APP/requirements.txt" || exit 1
fi
exec "$APP/.venv/bin/python" "$APP/yt_downloader_gui.py"
