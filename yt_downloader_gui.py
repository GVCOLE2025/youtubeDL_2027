"""YouTube Downloader: queue MP3/MP4 downloads (videos or playlists) and browse/play the libraries."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import yt_core as core


class Cancelled(Exception):
    pass


class DownloadWorker(threading.Thread):
    """Runs pending queue items one after another, reporting through a thread-safe queue."""

    def __init__(self, get_items, root: str, events: queue.Queue):
        super().__init__(daemon=True)
        self.get_items = get_items
        self.attempted: set[str] = set()
        self.root = root
        self.events = events
        self.stop_flag = threading.Event()

    def run(self):
        import yt_dlp

        while not self.stop_flag.is_set():
            item = next((i for i in self.get_items()
                         if i.status == core.PENDING and i.id not in self.attempted), None)
            if item is None:
                break
            self.attempted.add(item.id)
            self.events.put(("status", item.id, core.RUNNING, "Starting..."))
            errors: list[str] = []
            done_count = [0]

            def hook(d, item=item, done_count=done_count):
                if self.stop_flag.is_set():
                    raise yt_dlp.utils.DownloadCancelled("Stopped by user")
                info = d.get("info_dict") or {}
                prefix = ""
                if info.get("playlist_index"):
                    total = info.get("n_entries") or info.get("playlist_count") or "?"
                    prefix = f"[{info['playlist_index']}/{total}] "
                    if info.get("playlist_title"):
                        self.events.put(("title", item.id, info["playlist_title"]))
                elif info.get("title"):
                    self.events.put(("title", item.id, info["title"]))
                if d["status"] == "downloading":
                    pct = d.get("_percent_str", "").strip() or "..."
                    speed = d.get("_speed_str", "").strip()
                    self.events.put(("status", item.id, core.RUNNING, f"{prefix}{pct} {speed}".strip()))
                elif d["status"] == "finished":
                    done_count[0] += 1
                    self.events.put(("status", item.id, core.RUNNING, f"{prefix}converting..."))

            class Logger:
                def __init__(self, errors=errors):
                    self.errors = errors

                def debug(self, msg):
                    pass

                def info(self, msg):
                    pass

                def warning(self, msg):
                    pass

                def error(self, msg):
                    self.errors.append(msg.replace("ERROR: ", "", 1))

            opts = core.build_ydl_opts(item, self.root, hooks=[hook])
            opts["logger"] = Logger()
            try:
                with yt_dlp.YoutubeDL(opts) as ydl:
                    ret = ydl.download([item.url])
            except yt_dlp.utils.DownloadCancelled:
                self.events.put(("status", item.id, core.STOPPED, "Stopped"))
                break
            except Exception as exc:  # noqa: BLE001 - report any failure to the user
                self.events.put(("status", item.id, core.FAILED, str(exc)))
                continue
            if self.stop_flag.is_set():
                self.events.put(("status", item.id, core.STOPPED, "Stopped"))
                break
            if errors and (ret or not done_count[0]):
                status = core.FAILED if not done_count[0] else core.DONE
                self.events.put(("status", item.id, status, f"{len(errors)} error(s): {errors[-1]}"))
            else:
                self.events.put(("status", item.id, core.DONE, "Complete"))
        self.events.put(("finished",))


class LibraryTab(ttk.Frame):
    def __init__(self, master, app: App, fmt: str):
        super().__init__(master, padding=8)
        self.app = app
        self.fmt = fmt
        self.paths: dict[str, Path] = {}

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Play", command=self.play).pack(side="left")
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="left", padx=4)
        ttk.Button(bar, text="Open Folder", command=self.open_folder).pack(side="left")
        ttk.Button(bar, text="Delete", command=self.delete).pack(side="left", padx=4)
        ttk.Label(bar, text="Search:").pack(side="left", padx=(16, 2))
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(bar, textvariable=self.search, width=30).pack(side="left")
        self.count = ttk.Label(bar, text="")
        self.count.pack(side="right")

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("size", "modified"), selectmode="extended")
        self.tree.heading("#0", text=f"{fmt.upper()} files (by folder)")
        self.tree.heading("size", text="Size")
        self.tree.heading("modified", text="Modified")
        self.tree.column("#0", width=560)
        self.tree.column("size", width=90, anchor="e")
        self.tree.column("modified", width=140)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.play())
        self.tree.bind("<Return>", lambda e: self.play())
        hint = "Select a folder to play all of it." + (" MP4 plays in VLC." if fmt == "mp4" else "")
        ttk.Label(self, text=hint, foreground="#555").pack(anchor="w", pady=(4, 0))

    def refresh(self):
        import time

        open_folders = {self.tree.item(i, "text") for i in self.tree.get_children() if self.tree.item(i, "open")}
        self.tree.delete(*self.tree.get_children())
        self.paths.clear()
        term = self.search.get().lower().strip()
        total = 0
        for folder, files in core.scan_library(self.app.settings["root"], self.fmt).items():
            files = [f for f in files if term in f.name.lower() or term in folder.lower()]
            if not files:
                continue
            label = "(top level)" if folder == "." else folder
            node = self.tree.insert("", "end", text=label, open=bool(term) or label in open_folders,
                                    values=(f"{len(files)} files", ""))
            self.paths[node] = core.library_dir(self.app.settings["root"], self.fmt) / folder
            for f in files:
                st = f.stat()
                iid = self.tree.insert(node, "end", text=f.name, values=(
                    f"{st.st_size / 1048576:.1f} MB", time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))))
                self.paths[iid] = f
                total += 1
        self.count.config(text=f"{total} file(s)")

    def selected_files(self) -> list[Path]:
        files: list[Path] = []
        for iid in self.tree.selection():
            path = self.paths.get(iid)
            if path is None:
                continue
            if path.is_dir():
                files.extend(self.paths[c] for c in self.tree.get_children(iid))
            elif path not in files:
                files.append(path)
        return files

    def play(self):
        files = self.selected_files()
        if not files:
            messagebox.showinfo("Play", "Select a file or folder first.", parent=self)
            return
        settings = self.app.settings
        use_vlc = self.fmt == "mp4" or settings.get("mp3_player") == "vlc"
        try:
            player = core.play_files(files, use_vlc, settings.get("vlc_path", ""))
        except FileNotFoundError as exc:
            if self.fmt == "mp3" and messagebox.askyesno(
                    "VLC not found", f"{exc}\n\nPlay with the system default player instead?", parent=self):
                player = core.play_files(files, False)
            else:
                messagebox.showerror("VLC not found", str(exc), parent=self)
                return
        except OSError as exc:
            messagebox.showerror("Play failed", str(exc), parent=self)
            return
        self.app.set_status(f"Playing {len(files)} file(s) in {player}")

    def open_folder(self):
        sel = self.tree.selection()
        path = self.paths.get(sel[0]) if sel else None
        target = (path if path and path.is_dir() else path.parent) if path else core.library_dir(
            self.app.settings["root"], self.fmt)
        target.mkdir(parents=True, exist_ok=True)
        core.open_with_default(target)

    def delete(self):
        files = self.selected_files()
        if not files:
            return
        names = "\n".join(p.name for p in files[:10]) + ("\n..." if len(files) > 10 else "")
        if not messagebox.askyesno("Delete", f"Permanently delete {len(files)} file(s)?\n\n{names}", parent=self):
            return
        base = core.library_dir(self.app.settings["root"], self.fmt)
        for p in files:
            p.unlink(missing_ok=True)
            if p.parent != base and not any(p.parent.iterdir()):
                p.parent.rmdir()
        self.refresh()


class App:
    COLUMNS = ("fmt", "quality", "status", "progress", "title", "url")

    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = core.load_settings()
        self.items = core.load_queue()
        self.events: queue.Queue = queue.Queue()
        self.worker: DownloadWorker | None = None

        root.title("YouTube Downloader")
        scale = max(1.0, root.winfo_fpixels("1i") / 96)
        root.geometry(f"{int(1050 * scale)}x{int(640 * scale)}")
        root.minsize(int(760 * scale), int(440 * scale))
        line = tkfont.nametofont("TkDefaultFont").metrics("linespace")
        ttk.Style(root).configure("Treeview", rowheight=int(line * 1.4))
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True, padx=6, pady=6)
        self.notebook.add(self._build_queue_tab(), text="Download Queue")
        self.mp3_tab = LibraryTab(self.notebook, self, "mp3")
        self.mp4_tab = LibraryTab(self.notebook, self, "mp4")
        self.notebook.add(self.mp3_tab, text="MP3 Library")
        self.notebook.add(self.mp4_tab, text="MP4 Library")
        self.notebook.add(self._build_settings_tab(), text="Settings")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self.status = ttk.Label(root, text="Ready", anchor="w", relief="sunken", padding=(6, 2))
        self.status.pack(fill="x", side="bottom")

        self.refresh_queue()
        self.root.after(100, self.poll_events)

    # ---- Queue tab -------------------------------------------------------
    def _build_queue_tab(self):
        tab = ttk.Frame(self.notebook, padding=8)
        add = ttk.LabelFrame(tab, text="Add video or playlist", padding=8)
        add.pack(fill="x")
        ttk.Label(add, text="YouTube URL(s):").grid(row=0, column=0, sticky="w")
        self.url_var = tk.StringVar()
        entry = ttk.Entry(add, textvariable=self.url_var)
        entry.grid(row=0, column=1, columnspan=5, sticky="ew", padx=4)
        entry.bind("<Return>", lambda e: self.add_to_queue())
        ttk.Button(add, text="Paste", command=self.paste_url).grid(row=0, column=6)

        ttk.Label(add, text="Format:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.fmt_var = tk.StringVar(value="mp3")
        for col, fmt in enumerate(core.FORMATS, start=1):
            ttk.Radiobutton(add, text=fmt.upper() + (" (audio)" if fmt == "mp3" else " (video)"), value=fmt,
                            variable=self.fmt_var, command=self._on_fmt_change).grid(
                row=1, column=col, sticky="w", pady=(6, 0))
        ttk.Label(add, text="Quality:").grid(row=1, column=3, sticky="e", pady=(6, 0))
        self.quality_var = tk.StringVar()
        self.quality_box = ttk.Combobox(add, textvariable=self.quality_var, state="readonly", width=12)
        self.quality_box.grid(row=1, column=4, sticky="w", padx=4, pady=(6, 0))
        ttk.Button(add, text="Add to Queue", command=self.add_to_queue).grid(row=1, column=6, pady=(6, 0))
        add.columnconfigure(5, weight=1)
        self._on_fmt_change()

        frame = ttk.Frame(tab)
        frame.pack(fill="both", expand=True, pady=8)
        self.queue_tree = ttk.Treeview(frame, columns=self.COLUMNS, show="headings", selectmode="extended")
        for col, text, width in (("fmt", "Format", 60), ("quality", "Quality", 70), ("status", "Status", 90),
                                 ("progress", "Progress", 230), ("title", "Title", 250), ("url", "URL", 260)):
            self.queue_tree.heading(col, text=text)
            self.queue_tree.column(col, width=width, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.queue_tree.yview)
        self.queue_tree.configure(yscrollcommand=scroll.set)
        self.queue_tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.queue_tree.bind("<Delete>", lambda e: self.remove_selected())

        bar = ttk.Frame(tab)
        bar.pack(fill="x")
        self.run_btn = ttk.Button(bar, text="Run Queue", command=self.run_queue)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="Stop", command=self.stop_queue, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        for text, cmd in (("Move Up", lambda: self.move(-1)), ("Move Down", lambda: self.move(1)),
                          ("Remove Selected", self.remove_selected), ("Retry Failed", self.retry_failed),
                          ("Clear Finished", self.clear_finished)):
            ttk.Button(bar, text=text, command=cmd).pack(side="left", padx=(0, 4))
        return tab

    def _on_fmt_change(self):
        fmt = self.fmt_var.get()
        values = core.MP3_QUALITIES if fmt == "mp3" else core.MP4_QUALITIES
        labels = [f"{v} kbps" if fmt == "mp3" else (v if v == "best" else f"{v}p") for v in values]
        self.quality_box.configure(values=labels)
        self.quality_var.set(labels[values.index(core.DEFAULT_QUALITY[fmt])])

    def paste_url(self):
        try:
            self.url_var.set(self.root.clipboard_get().strip())
        except tk.TclError:
            pass

    def add_to_queue(self):
        urls = [u for u in self.url_var.get().replace(",", " ").split() if u]
        valid = [u for u in urls if u.startswith(("http://", "https://"))]
        if not valid:
            messagebox.showwarning("Add to Queue", "Enter a YouTube video or playlist URL.", parent=self.root)
            return
        quality = self.quality_var.get().replace(" kbps", "").rstrip("p") if self.quality_var.get() != "best" \
            else "best"
        for url in valid:
            self.items.append(core.QueueItem(url=url, fmt=self.fmt_var.get(), quality=quality))
        self.url_var.set("")
        self.save_and_refresh()
        self.set_status(f"Added {len(valid)} item(s) to the queue")

    def refresh_queue(self):
        selected = set(self.queue_tree.selection())
        self.queue_tree.delete(*self.queue_tree.get_children())
        for item in self.items:
            quality = f"{item.quality}k" if item.fmt == "mp3" else (item.quality if item.quality == "best"
                                                                     else f"{item.quality}p")
            self.queue_tree.insert("", "end", iid=item.id, values=(
                item.fmt.upper(), quality, item.status, item.message, item.title, item.url))
        self.queue_tree.selection_set([i for i in selected if self.queue_tree.exists(i)])

    def save_and_refresh(self):
        core.save_queue(self.items)
        self.refresh_queue()

    def _selected_items(self):
        sel = set(self.queue_tree.selection())
        return [i for i in self.items if i.id in sel]

    def move(self, delta: int):
        if self.worker:
            return
        sel = self._selected_items()
        order = self.items if delta < 0 else list(reversed(self.items))
        for item in sel:
            idx = order.index(item)
            if idx > 0 and order[idx - 1] not in sel:
                order[idx - 1], order[idx] = order[idx], order[idx - 1]
        self.items = order if delta < 0 else list(reversed(order))
        self.save_and_refresh()

    def remove_selected(self):
        running = {i.id for i in self.items if i.status == core.RUNNING}
        sel = {i.id for i in self._selected_items()} - running
        self.items = [i for i in self.items if i.id not in sel]
        self.save_and_refresh()

    def retry_failed(self):
        for item in self.items:
            if item.status in (core.FAILED, core.STOPPED):
                item.status, item.message = core.PENDING, ""
        self.save_and_refresh()

    def clear_finished(self):
        self.items = [i for i in self.items if i.status != core.DONE]
        self.save_and_refresh()

    def run_queue(self):
        if self.worker:
            return
        if not any(i.status == core.PENDING for i in self.items):
            messagebox.showinfo("Run Queue", "No pending items. Add URLs or use Retry Failed.", parent=self.root)
            return
        Path(self.settings["root"]).mkdir(parents=True, exist_ok=True)
        self.worker = DownloadWorker(lambda: list(self.items), self.settings["root"], self.events)
        self.worker.start()
        self.run_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.set_status("Running queue...")

    def stop_queue(self):
        if self.worker:
            self.worker.stop_flag.set()
            self.set_status("Stopping after current step...")

    def poll_events(self):
        changed = False
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "finished":
                    self.worker = None
                    self.run_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                    done = sum(i.status == core.DONE for i in self.items)
                    failed = sum(i.status == core.FAILED for i in self.items)
                    self.set_status(f"Queue finished: {done} done, {failed} failed")
                    self.mp3_tab.refresh()
                    self.mp4_tab.refresh()
                    changed = True
                    continue
                item = next((i for i in self.items if i.id == event[1]), None)
                if item is None:
                    continue
                if event[0] == "title":
                    item.title = event[2]
                else:
                    if item.status != event[2]:
                        changed = True
                    item.status, item.message = event[2], event[3]
                if self.queue_tree.exists(item.id):
                    self.queue_tree.set(item.id, "status", item.status)
                    self.queue_tree.set(item.id, "progress", item.message)
                    self.queue_tree.set(item.id, "title", item.title)
        except queue.Empty:
            pass
        if changed:
            core.save_queue(self.items)
        self.root.after(150, self.poll_events)

    # ---- Settings tab ----------------------------------------------------
    def _build_settings_tab(self):
        tab = ttk.Frame(self.notebook, padding=12)
        self.root_var = tk.StringVar(value=self.settings["root"])
        self.vlc_var = tk.StringVar(value=self.settings.get("vlc_path", ""))
        self.mp3_player_var = tk.StringVar(value=self.settings.get("mp3_player", "vlc"))

        ttk.Label(tab, text="Download folder:").grid(row=0, column=0, sticky="w")
        ttk.Entry(tab, textvariable=self.root_var, width=70).grid(row=0, column=1, sticky="ew", padx=4)
        ttk.Button(tab, text="Browse...", command=self.browse_root).grid(row=0, column=2)
        ttk.Label(tab, text="Files go into MP3\\<playlist or Singles> and MP4\\<playlist or Singles> "
                            "subfolders here.", foreground="#555").grid(row=1, column=1, sticky="w", padx=4)

        ttk.Label(tab, text="VLC program:").grid(row=2, column=0, sticky="w", pady=(12, 0))
        ttk.Entry(tab, textvariable=self.vlc_var, width=70).grid(row=2, column=1, sticky="ew", padx=4, pady=(12, 0))
        ttk.Button(tab, text="Browse...", command=self.browse_vlc).grid(row=2, column=2, pady=(12, 0))
        found = core.find_vlc(self.settings.get("vlc_path", ""))
        self.vlc_info = ttk.Label(tab, text=f"Detected: {found}" if found else
                                  "VLC not detected - install from videolan.org or browse to vlc.exe",
                                  foreground="#555")
        self.vlc_info.grid(row=3, column=1, sticky="w", padx=4)

        ttk.Label(tab, text="Play MP3 with:").grid(row=4, column=0, sticky="w", pady=(12, 0))
        players = ttk.Frame(tab)
        players.grid(row=4, column=1, sticky="w", pady=(12, 0))
        ttk.Radiobutton(players, text="VLC", value="vlc", variable=self.mp3_player_var).pack(side="left")
        ttk.Radiobutton(players, text="System default player", value="default",
                        variable=self.mp3_player_var).pack(side="left", padx=12)

        ttk.Button(tab, text="Save Settings", command=self.save_settings).grid(row=5, column=1, sticky="w",
                                                                               padx=4, pady=(18, 0))
        tab.columnconfigure(1, weight=1)
        return tab

    def browse_root(self):
        path = filedialog.askdirectory(initialdir=self.root_var.get(), parent=self.root)
        if path:
            self.root_var.set(path)

    def browse_vlc(self):
        path = filedialog.askopenfilename(title="Select vlc.exe", parent=self.root)
        if path:
            self.vlc_var.set(path)

    def save_settings(self):
        self.settings.update(root=self.root_var.get().strip() or str(core.DEFAULT_ROOT),
                             vlc_path=self.vlc_var.get().strip(), mp3_player=self.mp3_player_var.get())
        core.save_settings(self.settings)
        found = core.find_vlc(self.settings["vlc_path"])
        self.vlc_info.config(text=f"Detected: {found}" if found else "VLC not detected")
        self.mp3_tab.refresh()
        self.mp4_tab.refresh()
        self.set_status("Settings saved")

    # ---- misc ------------------------------------------------------------
    def _on_tab_changed(self, _event):
        current = self.notebook.nametowidget(self.notebook.select())
        if isinstance(current, LibraryTab):
            current.refresh()

    def set_status(self, text: str):
        self.status.config(text=text)

    def on_close(self):
        if self.worker and not messagebox.askyesno("Quit", "Downloads are running. Stop and quit?",
                                                   parent=self.root):
            return
        if self.worker:
            self.worker.stop_flag.set()
        core.save_queue(self.items)
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("vista")
    except tk.TclError:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
