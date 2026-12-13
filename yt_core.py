"""Download queue, yt-dlp options, library scanning and playback helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
SETTINGS_FILE = APP_DIR / "settings.json"
QUEUE_FILE = APP_DIR / "queue.json"
DEFAULT_ROOT = Path.home() / "YouTube Downloads"

FORMATS = ("mp3", "mp4")
MP3_QUALITIES = ("320", "256", "192", "128")
MP4_QUALITIES = ("best", "2160", "1440", "1080", "720", "480", "360")
DEFAULT_QUALITY = {"mp3": "192", "mp4": "1080"}
MEDIA_EXTS = {"mp3": {".mp3"}, "mp4": {".mp4"}}
OUTTMPL = "%(playlist_title|Singles)s/%(playlist_index&{:03d} - |)s%(title)s.%(ext)s"

PENDING, RUNNING, DONE, FAILED, STOPPED = "Pending", "Downloading", "Done", "Failed", "Stopped"


@dataclass
class QueueItem:
    url: str
    fmt: str
    quality: str
    status: str = PENDING
    title: str = ""
    message: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])


def load_settings() -> dict:
    settings = {"root": str(DEFAULT_ROOT), "vlc_path": "", "mp3_player": "vlc"}
    try:
        settings.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return settings


def save_settings(settings: dict) -> None:
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def load_queue(path: Path | None = None) -> list[QueueItem]:
    path = path or QUEUE_FILE
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = []
    for entry in raw:
        try:
            item = QueueItem(**entry)
        except TypeError:
            continue
        if item.status == RUNNING:
            item.status = PENDING
        items.append(item)
    return items


def save_queue(items: list[QueueItem], path: Path | None = None) -> None:
    path = path or QUEUE_FILE
    path.write_text(json.dumps([asdict(i) for i in items], indent=2), encoding="utf-8")


def library_dir(root: str | Path, fmt: str) -> Path:
    return Path(root) / fmt.upper()


def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError, OSError):
        return None


def deno_path() -> str | None:
    found = shutil.which("deno")
    if found:
        return found
    try:
        import deno

        return deno.find_deno_bin()
    except (ImportError, RuntimeError, OSError):
        return None


def build_ydl_opts(item: QueueItem, root: str | Path, hooks=(), pp_hooks=()) -> dict:
    opts = {
        "outtmpl": str(library_dir(root, item.fmt) / OUTTMPL),
        "windowsfilenames": True,
        "ignoreerrors": "only_download",
        "noprogress": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": list(hooks),
        "postprocessor_hooks": list(pp_hooks),
        "yes_playlist": True,
    }
    ffmpeg = ffmpeg_path()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg
    deno = deno_path()
    if deno:
        opts["js_runtimes"] = {"deno": {"path": deno}}
    if item.fmt == "mp3":
        opts["format"] = "bestaudio/best"
        opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": item.quality},
            {"key": "FFmpegMetadata"},
        ]
    else:
        sort = ["vcodec:h264", "ext:mp4:m4a"]
        if item.quality != "best":
            sort.insert(0, f"res:{item.quality}")
        opts["format"] = "bv*+ba/b"
        opts["format_sort"] = sort
        opts["merge_output_format"] = "mp4"
        opts["postprocessors"] = [{"key": "FFmpegMetadata"}]
    return opts


def scan_library(root: str | Path, fmt: str) -> dict[str, list[Path]]:
    """Return {subfolder relative name: [files]} for the MP3 or MP4 library."""
    base = library_dir(root, fmt)
    result: dict[str, list[Path]] = {}
    if not base.is_dir():
        return result
    for path in sorted(base.rglob("*"), key=lambda p: str(p).lower()):
        if path.is_file() and path.suffix.lower() in MEDIA_EXTS[fmt]:
            folder = path.parent.relative_to(base).as_posix()
            result.setdefault("." if folder == "." else folder, []).append(path)
    return result


def find_vlc(configured: str = "") -> str | None:
    if configured and Path(configured).is_file():
        return configured
    found = shutil.which("vlc")
    if found:
        return found
    candidates = []
    if sys.platform == "win32":
        for var in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            if os.environ.get(var):
                candidates.append(Path(os.environ[var]) / "VideoLAN" / "VLC" / "vlc.exe")
    elif sys.platform == "darwin":
        candidates.append(Path("/Applications/VLC.app/Contents/MacOS/VLC"))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def open_with_default(path: str | Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def play_files(files: list[Path], use_vlc: bool, vlc_path: str = "") -> str:
    """Play files; returns the player used. Raises FileNotFoundError if VLC is required but missing."""
    if not files:
        raise ValueError("Nothing selected to play.")
    if use_vlc:
        vlc = find_vlc(vlc_path)
        if not vlc:
            raise FileNotFoundError("VLC not found. Install VLC or set its path on the Settings tab.")
        subprocess.Popen([vlc, *map(str, files)])
        return "VLC"
    open_with_default(files[0])
    return "default player"
