import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import yt_core as core


class OptsTests(unittest.TestCase):
    def test_mp3_options(self):
        opts = core.build_ydl_opts(core.QueueItem("u", "mp3", "320"), "/dl")
        self.assertEqual(opts["format"], "bestaudio/best")
        self.assertEqual(opts["postprocessors"][0]["preferredcodec"], "mp3")
        self.assertEqual(opts["postprocessors"][0]["preferredquality"], "320")
        self.assertTrue(opts["outtmpl"].startswith(str(Path("/dl") / "MP3")))

    def test_mp4_options(self):
        opts = core.build_ydl_opts(core.QueueItem("u", "mp4", "720"), "/dl")
        self.assertEqual(opts["merge_output_format"], "mp4")
        self.assertEqual(opts["format_sort"][0], "res:720")
        self.assertIn(str(Path("/dl") / "MP4"), opts["outtmpl"])
        best = core.build_ydl_opts(core.QueueItem("u", "mp4", "best"), "/dl")
        self.assertNotIn("res:best", best["format_sort"])

    def test_output_template_subfolders(self):
        import yt_dlp

        ydl = yt_dlp.YoutubeDL({"quiet": True})
        single = ydl.prepare_filename({"id": "x", "title": "Song", "ext": "mp3"}, outtmpl=core.OUTTMPL)
        listed = ydl.prepare_filename({"id": "x", "title": "Song", "ext": "mp3", "playlist_title": "Mix",
                                       "playlist_index": 7}, outtmpl=core.OUTTMPL)
        self.assertEqual(Path(single), Path("Singles/Song.mp3"))
        self.assertEqual(Path(listed), Path("Mix/007 - Song.mp3"))


class QueueAndLibraryTests(unittest.TestCase):
    def test_queue_roundtrip_resets_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "q.json"
            items = [core.QueueItem("a", "mp3", "192"), core.QueueItem("b", "mp4", "1080", status=core.RUNNING)]
            core.save_queue(items, path)
            loaded = core.load_queue(path)
            self.assertEqual([i.url for i in loaded], ["a", "b"])
            self.assertEqual(loaded[1].status, core.PENDING)

    def test_scan_library_groups_by_subfolder(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rel in ("MP3/Singles/a.mp3", "MP3/Mix/001 - b.mp3", "MP3/Mix/cover.jpg", "MP4/Singles/v.mp4"):
                p = Path(tmp) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            lib = core.scan_library(tmp, "mp3")
            self.assertEqual(sorted(lib), ["Mix", "Singles"])
            self.assertEqual([f.name for f in lib["Mix"]], ["001 - b.mp3"])
            self.assertEqual(list(core.scan_library(tmp, "mp4")), ["Singles"])
            self.assertEqual(core.scan_library(Path(tmp) / "missing", "mp3"), {})


class PlayTests(unittest.TestCase):
    def test_vlc_missing_raises(self):
        with mock.patch.object(core, "find_vlc", return_value=None), self.assertRaises(FileNotFoundError):
            core.play_files([Path("a.mp4")], use_vlc=True)

    def test_vlc_launch_with_all_files(self):
        with mock.patch.object(core, "find_vlc", return_value="vlc"), \
                mock.patch.object(core.subprocess, "Popen") as popen:
            self.assertEqual(core.play_files([Path("a.mp4"), Path("b.mp4")], use_vlc=True), "VLC")
            popen.assert_called_once_with(["vlc", "a.mp4", "b.mp4"])

    def test_configured_vlc_path(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            pass
        try:
            self.assertEqual(core.find_vlc(f.name), f.name)
        finally:
            os.unlink(f.name)


class WorkerTests(unittest.TestCase):
    def test_worker_skips_items_removed_while_running(self):
        import queue

        import yt_downloader_gui as gui

        items = [core.QueueItem("first", "mp3", "192"), core.QueueItem("removed", "mp3", "192"),
                 core.QueueItem("kept", "mp3", "192")]
        downloaded = []

        class FakeYDL:
            def __init__(self, opts):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def download(self, urls):
                downloaded.extend(urls)
                if urls == ["first"]:
                    items.pop(1)
                return 0

        with mock.patch("yt_dlp.YoutubeDL", FakeYDL):
            worker = gui.DownloadWorker(lambda: list(items), "/tmp/unused", queue.Queue())
            worker.run()
        self.assertEqual(downloaded, ["first", "kept"])


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform == "win32", "no display")
class WindowTests(unittest.TestCase):
    def test_window_builds_tabs(self):
        import tkinter as tk

        import yt_downloader_gui as gui

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(core, "QUEUE_FILE", Path(tmp) / "q.json"), \
                mock.patch.object(core, "SETTINGS_FILE", Path(tmp) / "s.json"):
            root = tk.Tk()
            try:
                app = gui.App(root)
                tabs = [app.notebook.tab(t, "text") for t in app.notebook.tabs()]
                self.assertEqual(tabs, ["Download Queue", "MP3 Library", "MP4 Library", "Settings"])
                app.url_var.set("https://youtu.be/abc https://www.youtube.com/playlist?list=PL1")
                app.fmt_var.set("mp4")
                app._on_fmt_change()
                app.add_to_queue()
                self.assertEqual([(i.fmt, i.quality) for i in app.items], [("mp4", "1080")] * 2)
            finally:
                root.destroy()


    def test_delete_top_level_keeps_other_folders(self):
        import tkinter as tk

        import yt_downloader_gui as gui

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(core, "QUEUE_FILE", Path(tmp) / "q.json"), \
                mock.patch.object(core, "SETTINGS_FILE", Path(tmp) / "s.json"), \
                mock.patch.object(gui.messagebox, "askyesno", return_value=True):
            for rel in ("MP3/loose.mp3", "MP3/Mix/a.mp3", "MP3/Singles/b.mp3"):
                (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / rel).write_bytes(b"x")
            root = tk.Tk()
            try:
                app = gui.App(root)
                app.settings["root"] = tmp
                tab = app.mp3_tab
                tab.refresh()
                top = next(i for i in tab.tree.get_children() if tab.tree.item(i, "text") == "(top level)")
                tab.tree.selection_set(top)
                tab.delete()
                self.assertFalse((Path(tmp) / "MP3/loose.mp3").exists())
                self.assertTrue((Path(tmp) / "MP3/Mix/a.mp3").exists())
                self.assertTrue((Path(tmp) / "MP3/Singles/b.mp3").exists())
                mix = next(i for i in tab.tree.get_children() if tab.tree.item(i, "text") == "Mix")
                tab.tree.selection_set(mix)
                tab.delete()
                self.assertFalse((Path(tmp) / "MP3/Mix").exists())
                self.assertTrue((Path(tmp) / "MP3").is_dir())
            finally:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
