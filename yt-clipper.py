#!/usr/bin/env python3
"""
YT Clipper — download a time-ranged clip from a YouTube VOD.
Requirements:
    pip install yt-dlp
    ffmpeg must be installed and on PATH
        macOS:   brew install ffmpeg
        Ubuntu:  sudo apt install ffmpeg
        Windows: https://ffmpeg.org/download.html
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import subprocess
import os
import sys
import re
import glob
import shutil


# ── helpers ──────────────────────────────────────────────────────────────────

def parse_time(text: str) -> str:
    """Accept 'MM:SS', 'HH:MM:SS', or plain seconds and return HH:MM:SS."""
    text = text.strip()
    if re.fullmatch(r"\d+", text):
        total = int(text)
        h, rem = divmod(total, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"
    parts = text.split(":")
    if len(parts) == 2:
        return f"00:{int(parts[0]):02d}:{int(parts[1]):02d}"
    if len(parts) == 3:
        return f"{int(parts[0]):02d}:{int(parts[1]):02d}:{int(parts[2]):02d}"
    raise ValueError(f"Cannot parse time: {text!r}")


def time_to_seconds(t: str) -> int:
    parts = list(map(int, t.split(":")))
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", name)


# ── core download logic ───────────────────────────────────────────────────────

def download_clip(url: str, start: str, end: str, out_path: str, log):
    """
    Download only the requested section via yt-dlp --download-sections.
    This properly handles DASH/HLS live-stream VODs that ffmpeg can't seek directly.
    """

    start_fmt = parse_time(start)
    end_fmt   = parse_time(end)

    if time_to_seconds(end_fmt) <= time_to_seconds(start_fmt):
        raise ValueError("End time must be after start time.")

    # yt-dlp section syntax: *HH:MM:SS-HH:MM:SS
    section = f"*{start_fmt}-{end_fmt}"

    # We need a stable output template so we can find and rename the file afterward.
    # yt-dlp appends section timestamps to the filename, so we use a temp base.
    out_dir  = os.path.dirname(os.path.abspath(out_path))
    tmp_base = os.path.join(out_dir, "__ytclip_tmp__")
    tmp_tmpl = tmp_base + ".%(ext)s"

    # Clean up any leftover temp files from a previous run
    for f in glob.glob(tmp_base + "*"):
        try:
            os.remove(f)
        except OSError:
            pass

    log("▶ Downloading section with yt-dlp (this handles all stream types)…")
    log(f"   Section: {start_fmt}  →  {end_fmt}\n")

    cmd = [
        sys.executable, "-m", "yt_dlp",
        "--download-sections", section,
        # HLS (m3u8) is the only protocol that supports --download-sections on
        # YouTube live VODs. DASH (formats 137/140 etc.) uses fragmented manifests
        # that ffmpeg cannot seek into, causing the "Error loading first fragment" crash.
        # We rank: best HLS quality > any HLS > generic best as last resort.
        "-f", (
            "bestvideo[protocol=m3u8_native]+bestaudio[protocol=m3u8_native]"
            "/bestvideo[protocol=m3u8]+bestaudio[protocol=m3u8]"
            "/best[protocol=m3u8_native]/best[protocol=m3u8]/best"
        ),
        "--remux-video", "mp4",
        "--merge-output-format", "mp4",
        "-o", tmp_tmpl,
        "--no-quiet",
        url,
    ]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            log(line)
    proc.wait()

    if proc.returncode != 0:
        raise RuntimeError("yt-dlp exited with an error — see log above.")

    # Find the file yt-dlp produced (it may have appended timestamps to the name)
    candidates = glob.glob(tmp_base + "*.mp4")
    if not candidates:
        # Fallback: any file starting with the tmp base
        candidates = glob.glob(tmp_base + "*")
    if not candidates:
        raise RuntimeError("yt-dlp finished but no output file was found.")

    produced = candidates[0]
    log(f"\n▶ Renaming output to final path…")
    shutil.move(produced, out_path)

    # Clean up any remaining temp files (e.g. partial fragments)
    for f in glob.glob(tmp_base + "*"):
        try:
            os.remove(f)
        except OSError:
            pass

    log(f"\n✅ Saved to: {out_path}")


# ── GUI ───────────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("YT Clipper")
        self.resizable(False, False)
        self._build_ui()

    def _build_ui(self):
        PAD = dict(padx=10, pady=6)

        # ── inputs ──
        frm = ttk.Frame(self, padding=14)
        frm.grid(row=0, column=0, sticky="nsew")

        ttk.Label(frm, text="YouTube URL").grid(row=0, column=0, sticky="w", **PAD)
        self.url_var = tk.StringVar()
        ttk.Entry(frm, textvariable=self.url_var, width=52).grid(row=0, column=1, columnspan=2, sticky="ew", **PAD)

        ttk.Label(frm, text="Start time").grid(row=1, column=0, sticky="w", **PAD)
        self.start_var = tk.StringVar(value="0:00")
        ttk.Entry(frm, textvariable=self.start_var, width=14).grid(row=1, column=1, sticky="w", **PAD)
        ttk.Label(frm, text="(MM:SS or HH:MM:SS)", foreground="gray").grid(row=1, column=2, sticky="w")

        ttk.Label(frm, text="End time").grid(row=2, column=0, sticky="w", **PAD)
        self.end_var = tk.StringVar(value="0:30")
        ttk.Entry(frm, textvariable=self.end_var, width=14).grid(row=2, column=1, sticky="w", **PAD)
        ttk.Label(frm, text="(MM:SS or HH:MM:SS)", foreground="gray").grid(row=2, column=2, sticky="w")

        ttk.Label(frm, text="Save as").grid(row=3, column=0, sticky="w", **PAD)
        self.out_var = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "clip.mp4"))
        ttk.Entry(frm, textvariable=self.out_var, width=38).grid(row=3, column=1, sticky="ew", **PAD)
        ttk.Button(frm, text="Browse…", command=self._browse).grid(row=3, column=2, **PAD)

        # ── action button ──
        self.btn = ttk.Button(frm, text="⬇  Download Clip", command=self._start)
        self.btn.grid(row=4, column=0, columnspan=3, pady=(6, 2))

        # ── log box ──
        log_frm = ttk.LabelFrame(self, text="Log", padding=6)
        log_frm.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 14))

        self.log_text = tk.Text(log_frm, width=70, height=14, state="disabled",
                                font=("Courier", 9), wrap="word")
        sb = ttk.Scrollbar(log_frm, command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=sb.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")

    # ── callbacks ──────────────────────────────────────────────────────────

    def _browse(self):
        path = filedialog.asksaveasfilename(
            defaultextension=".mp4",
            filetypes=[("MP4 video", "*.mp4"), ("All files", "*.*")],
            initialfile="clip.mp4",
        )
        if path:
            self.out_var.set(path)

    def _log(self, msg: str):
        """Append a message to the log box (thread-safe via after)."""
        def _append():
            self.log_text.configure(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.after(0, _append)

    def _set_busy(self, busy: bool):
        self.after(0, lambda: self.btn.configure(
            state="disabled" if busy else "normal",
            text="⏳ Working…" if busy else "⬇  Download Clip",
        ))

    def _start(self):
        url   = self.url_var.get().strip()
        start = self.start_var.get().strip()
        end   = self.end_var.get().strip()
        out   = self.out_var.get().strip()

        if not url:
            messagebox.showerror("Missing input", "Please enter a YouTube URL.")
            return
        if not out:
            messagebox.showerror("Missing input", "Please choose an output file.")
            return

        self._set_busy(True)

        def worker():
            try:
                download_clip(url, start, end, out, self._log)
            except Exception as exc:
                self._log(f"\n❌ Error: {exc}")
                self.after(0, lambda: messagebox.showerror("Error", str(exc)))
            finally:
                self._set_busy(False)

        threading.Thread(target=worker, daemon=True).start()


# ── entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app = App()
    app.mainloop()