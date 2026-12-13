# YouTube Downloader

Tkinter app that queues YouTube videos and playlists, downloads them as MP3 (audio) or MP4 (video), and browses/plays the results.

## Start (Windows)

1. Install Python 3.10+ from python.org (tick "Add python.exe to PATH"). Install VLC from videolan.org for playback.
2. Double-click `YouTube Downloader.cmd` in the repo root. The first run creates `.venv` and installs `yt-dlp`, a bundled `ffmpeg` (`imageio-ffmpeg`) and `deno` (needed by yt-dlp for YouTube).
3. If downloads start failing after YouTube changes, double-click `Update YouTube Downloader.cmd`.

Linux/macOS: `./run.sh`.

## Use

- **Download Queue**: paste one or more video/playlist URLs, pick MP3 (128-320 kbps) or MP4 (360p-2160p, H.264/AAC), *Add to Queue*, then *Run Queue*. Items run one at a time; *Stop*, *Retry Failed*, *Move Up/Down* and *Clear Finished* manage the list. The queue is saved between runs.
- **MP3 Library / MP4 Library**: files grouped by subfolder. Double-click or *Play* a file, or select a folder to play the whole playlist. MP4 always plays in VLC; MP3 plays in VLC or the system default player (Settings).
- **Settings**: download folder (default `%USERPROFILE%\YouTube Downloads`), VLC path (auto-detected), MP3 player.

Files are saved as:

```
<download folder>\MP3\Singles\<title>.mp3
<download folder>\MP3\<playlist title>\001 - <title>.mp3
<download folder>\MP4\Singles\<title>.mp4
<download folder>\MP4\<playlist title>\001 - <title>.mp4
```

Only download content you have the right to download.

## Tests

`python -B -m unittest discover -v` (window test skips without a display).
