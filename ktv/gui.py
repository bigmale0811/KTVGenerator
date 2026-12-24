"""操作介面。實際工作都在另一個程序，這裡只負責按鈕、進度與歌詞顯示。"""
import json
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, models, paths
from .paths import APP_DIR, FROZEN, JOB_DIR

FONT = "Microsoft JhengHei UI" if os.name == "nt" else "Noto Sans CJK TC"
BG = ("#F4F5F8", "#15171C")
CARD = ("#FFFFFF", "#1F2229")
LINE = ("#DFE2E9", "#333844")
TEXT = ("#1B1E25", "#ECEEF3")
MUTED = ("#646B7A", "#9AA2B3")
ACCENT = ("#C4315A", "#E0527A")
ACCENT_DARK = ("#A32549", "#C43F66")
SOFT = ("#FBEAF0", "#3A2530")
WARN = ("#A15C00", "#F0B35A")
OKC = ("#1D7F4E", "#5CCB92")

LEVEL_TEXT = {
    "fast": ("快速", "趕時間時用，會留一點人聲"),
    "standard": ("標準", "人聲去得乾淨，建議用這個"),
    "fine": ("精細", "只再好一點點，時間多一倍以上"),
}
STEPS = [("download", "下載歌曲"), ("lyrics", "找網路歌詞"), ("separate", "去人聲"), ("export", "輸出兩個 mp3"),
         ("align", "對歌詞時間")]


def minutes(sec):
    return "不到 1 分鐘" if sec < 50 else "約 %d 分鐘" % max(1, round(sec / 60))


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("KTV 伴奏產生器 %s" % __version__)
        self.geometry("1080x760")
        self.minsize(940, 680)
        self.cfg = paths.load_settings()
        self.proc = self.folder = self.state_ = None
        self.pos = 0
        self.mode = "full"
        self.step = None
        self.last = None
        self.run_level = self.cfg.get("level", "standard")
        self.step_began = 0.0
        self.level = tk.StringVar(value=self.cfg.get("level", "standard"))
        self.out = self.cfg.get("out") or paths.default_output()
        self.f = lambda size, bold=False: ctk.CTkFont(FONT, size, "bold" if bold else "normal")
        self.grid_columnconfigure(0, weight=0, minsize=470)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.build_left()
        self.build_right()
        self.idle()
        self.protocol("WM_DELETE_WINDOW", self.quit_app)
        icon = os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "assets", "icon.ico")
        if os.name == "nt" and os.path.exists(icon):
            self.after(300, lambda: self.iconbitmap(icon))
        self.entry.focus_set()

    # ---------- 版面 ----------

    def card(self, parent, **kw):
        return ctk.CTkFrame(parent, fg_color=CARD, corner_radius=12, border_width=1, border_color=LINE, **kw)

    def label(self, parent, text, size=13, bold=False, color=TEXT, **kw):
        return ctk.CTkLabel(parent, text=text, font=self.f(size, bold), text_color=color, anchor="w", justify="left",
                            **kw)

    def ghost(self, parent, text, cmd, width=80):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=34, font=self.f(13),
                             fg_color="transparent", hover_color=SOFT, text_color=TEXT, border_width=1,
                             border_color=LINE, corner_radius=8)

    def field(self, parent, hint, **kw):
        return ctk.CTkEntry(parent, placeholder_text=hint, height=38, font=self.f(13), corner_radius=8,
                            border_width=1, border_color=LINE, fg_color=BG, text_color=TEXT,
                            placeholder_text_color=MUTED, **kw)

    def build_left(self):
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(18, 9), pady=16)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(3, weight=1)

        c = self.card(left)
        c.grid(row=0, column=0, sticky="ew")
        c.grid_columnconfigure(0, weight=1)
        self.label(c, "YouTube 網址", 14, True).grid(row=0, column=0, columnspan=2, sticky="w", padx=16, pady=(12, 4))
        self.entry = self.field(c, "https://www.youtube.com/watch?v=…")
        self.entry.grid(row=1, column=0, sticky="ew", padx=(16, 8))
        self.entry.bind("<Return>", lambda e: self.start())
        self.b_paste = self.ghost(c, "貼上", self.paste, 64)
        self.b_paste.grid(row=1, column=1, padx=(0, 16))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 14))
        row.grid_columnconfigure((0, 1), weight=1)
        self.e_title = self.field(row, "歌名（可不填）")
        self.e_title.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.e_artist = self.field(row, "歌手（可不填）")
        self.e_artist.grid(row=0, column=1, sticky="ew", padx=4)
        self.b_file = self.ghost(row, "選音檔", self.pick_file, 64)
        self.b_file.grid(row=0, column=2, padx=(4, 0))

        c = self.card(left)
        c.grid(row=1, column=0, sticky="ew", pady=10)
        c.grid_columnconfigure(0, weight=1)
        self.label(c, "去人聲的精細度", 14, True).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        self.level_rows = {}
        for i, key in enumerate(LEVEL_TEXT):
            r = ctk.CTkFrame(c, fg_color="transparent", corner_radius=8, border_width=1, border_color=LINE)
            r.grid(row=i + 1, column=0, sticky="ew", padx=16, pady=(0, 6 if i < 2 else 14))
            r.grid_columnconfigure(1, weight=1)
            b = ctk.CTkRadioButton(r, text=LEVEL_TEXT[key][0], variable=self.level, value=key, font=self.f(14, True),
                                   text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_DARK, border_color=MUTED,
                                   radiobutton_width=18, radiobutton_height=18, border_width_checked=5,
                                   command=self.show_levels, width=72)
            b.grid(row=0, column=0, padx=(12, 4), pady=9)
            d = self.label(r, LEVEL_TEXT[key][1], 12, color=MUTED)
            d.grid(row=0, column=1, sticky="w")
            t = self.label(r, "", 12, color=MUTED)
            t.grid(row=0, column=2, padx=12)
            for w in (r, d, t):
                w.bind("<Button-1>", lambda e, k=key: self.set_level(k))
            self.level_rows[key] = (r, t, b)

        c = ctk.CTkFrame(left, fg_color="transparent")
        c.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        c.grid_columnconfigure(0, weight=1)
        self.l_out = self.label(c, "", 12, color=MUTED)
        self.l_out.grid(row=0, column=0, sticky="w", padx=4)
        self.b_out = self.ghost(c, "換資料夾", self.pick_out, 80)
        self.b_out.grid(row=0, column=1)
        self.b_go = ctk.CTkButton(c, text="開始", command=self.start, height=46, font=self.f(16, True), corner_radius=10,
                                  fg_color=ACCENT, hover_color=ACCENT_DARK, text_color="#FFFFFF")
        self.b_go.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))

        c = self.card(left)
        c.grid(row=3, column=0, sticky="nsew")
        c.grid_columnconfigure(1, weight=1)
        self.step_rows = {}
        for i, (key, name) in enumerate(STEPS):
            dot = self.label(c, "○", 14, color=MUTED, width=20)
            dot.grid(row=i, column=0, padx=(16, 6), pady=(12 if i == 0 else 1, 1))
            nm = self.label(c, name, 13, color=MUTED)
            nm.grid(row=i, column=1, sticky="w", pady=(12 if i == 0 else 1, 1))
            pc = self.label(c, "", 12, color=MUTED)
            pc.grid(row=i, column=2, padx=16, pady=(12 if i == 0 else 1, 1))
            self.step_rows[key] = (dot, nm, pc)
        self.bar = ctk.CTkProgressBar(c, height=8, progress_color=ACCENT, fg_color=LINE, corner_radius=4)
        self.bar.set(0)
        self.bar.grid(row=9, column=0, columnspan=3, sticky="ew", padx=16, pady=(8, 4))
        self.l_msg = self.label(c, "", 12, color=MUTED, wraplength=400)
        self.l_msg.grid(row=10, column=0, columnspan=3, sticky="w", padx=16, pady=(0, 10))

        self.show_levels()
        self.show_out()

    def build_right(self):
        c = self.card(self)
        c.grid(row=0, column=1, sticky="nsew", padx=(9, 18), pady=16)
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(3, weight=1)
        self.l_song = self.label(c, "歌詞", 16, True)
        self.l_song.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        self.l_lyr = self.label(c, "做好後，對好時間的歌詞會出現在這裡。", 12, color=MUTED, wraplength=500)
        self.l_lyr.grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=16, pady=(0, 8))
        row.grid_columnconfigure(0, weight=1)
        self.pick_lyr = ctk.CTkOptionMenu(row, values=["換另一份歌詞"], command=self.choose, height=34, font=self.f(12),
                                          dropdown_font=self.f(12), fg_color=BG, button_color=LINE,
                                          button_hover_color=SOFT, text_color=TEXT, corner_radius=8,
                                          dynamic_resizing=False)
        self.pick_lyr.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.b_again = self.ghost(row, "重新找歌詞", self.search_again, 92)
        self.b_again.grid(row=0, column=1, padx=(0, 8))
        self.b_own = self.ghost(row, "自己貼歌詞", self.own_lyrics, 92)
        self.b_own.grid(row=0, column=2)
        self.box = ctk.CTkTextbox(c, font=self.f(14), fg_color=BG, text_color=TEXT, corner_radius=8, border_width=0,
                                  wrap="word", spacing3=5)
        self.box.grid(row=3, column=0, sticky="nsew", padx=16)
        self.box.configure(state="disabled")
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=4, column=0, sticky="ew", padx=16, pady=12)
        row.grid_columnconfigure((0, 1, 2), weight=1)
        self.b_play1 = self.ghost(row, "播放有人聲", lambda: self.open_file("vocal"))
        self.b_play1.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.b_play2 = self.ghost(row, "播放無人聲", lambda: self.open_file("inst"))
        self.b_play2.grid(row=0, column=1, sticky="ew", padx=4)
        self.b_folder = self.ghost(row, "打開資料夾", self.open_folder)
        self.b_folder.grid(row=0, column=2, sticky="ew", padx=(4, 0))

    # ---------- 小動作 ----------

    def tone(self, color):
        return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]

    def set_level(self, key):
        if not self.proc:
            self.level.set(key)
            self.show_levels()

    def show_levels(self):
        from .separate import LEVELS
        speeds = self.cfg.get("speed", {})
        for key, (row, t, _) in self.level_rows.items():
            on = self.level.get() == key
            row.configure(border_color=ACCENT if on else LINE, fg_color=SOFT if on else "transparent")
            sec = speeds.get(key, LEVELS[key]["sec_per_sec"]) * 240
            t.configure(text="4 分鐘的歌" + minutes(sec))
        need = self.level.get()
        todo = sum(models.MODELS[m][1] for m in (LEVELS[need]["model"], "mms_fa") if not models.have(m))
        if not self.proc and self.state_ is None:
            self.say("第一次使用會先下載 %s 的模型，只下載一次。" % size(todo) if todo else "")

    def show_out(self):
        s = self.out if len(self.out) < 46 else "…" + self.out[-44:]
        self.l_out.configure(text="存到：" + s)

    def paste(self):
        try:
            s = self.clipboard_get().strip()
        except tk.TclError:
            return
        self.set_entry(self.entry, s)

    def set_entry(self, e, s):
        e.delete(0, "end")
        if s:
            e.insert(0, s)

    def pick_file(self):
        p = filedialog.askopenfilename(title="選一首歌", filetypes=[
            ("音樂與影片", "*.mp3 *.m4a *.wav *.flac *.aac *.ogg *.opus *.wma *.mp4 *.mkv *.webm"), ("所有檔案", "*.*")])
        if p:
            self.set_entry(self.entry, os.path.normpath(p))

    def pick_out(self):
        p = filedialog.askdirectory(title="檔案要存到哪裡", initialdir=self.out if os.path.isdir(self.out) else None)
        if p:
            self.out = os.path.normpath(p)
            paths.save_settings(out=self.out)
            self.show_out()

    def open_path(self, p):
        if not os.path.exists(p):
            messagebox.showinfo("找不到檔案", "檔案可能已經移走或改名了：\n" + p)
        elif os.name == "nt":
            os.startfile(p)
        else:
            subprocess.Popen(["xdg-open", p])

    def open_file(self, key):
        if self.state_ and self.state_["files"].get(key):
            self.open_path(self.state_["files"][key])

    def open_folder(self):
        os.makedirs(self.out, exist_ok=True)
        files = (self.state_ or {}).get("files") or {}
        p = files.get("inst")
        if p and os.name == "nt" and os.path.exists(p):
            subprocess.Popen('explorer /select,"%s"' % p)
        else:
            self.open_path(os.path.dirname(p) if p else self.out)

    def say(self, text, color=MUTED):
        self.l_msg.configure(text=text, text_color=color)

    # ---------- 執行 ----------

    def idle(self):
        self.b_go.configure(text="開始", fg_color=ACCENT, hover_color=ACCENT_DARK, command=self.start)
        for b in (self.b_paste, self.b_file, self.b_out):
            b.configure(state="normal")
        done = bool(self.state_ and self.state_.get("files"))
        for b in (self.b_again, self.b_own, self.b_play1, self.b_play2):
            b.configure(state="normal" if done else "disabled")
        has = bool(done and self.state_.get("candidates"))
        self.pick_lyr.configure(state="normal" if has else "disabled")

    def busy(self):
        self.b_go.configure(text="取消", fg_color=MUTED, hover_color=TEXT, command=self.cancel)
        for b in (self.b_paste, self.b_file, self.b_out, self.b_again, self.b_own, self.b_play1, self.b_play2,
                  self.pick_lyr):
            b.configure(state="disabled")

    def start(self):
        src = self.entry.get().strip()
        if self.proc:
            return
        if not src:
            self.say("請先貼上 YouTube 網址，或選一個音檔。", WARN)
            self.entry.focus_set()
            return
        if not os.path.isfile(src.strip('"')) and not src.lower().startswith(("http://", "https://")):
            self.say("這不像網址。請貼完整的網址（https:// 開頭）。", WARN)
            return
        names = (self.e_title.get().strip(), self.e_artist.get().strip())
        if self.last and self.last[0] != src and self.last[1] == names and any(names):
            for e, hint in ((self.e_title, "歌名（可不填）"), (self.e_artist, "歌手（可不填）")):
                self.set_entry(e, "")       # 換了一首歌，上一首填的歌名不能沿用
                e.configure(placeholder_text=hint)
            names = ("", "")
        self.last = (src, names)
        paths.save_settings(level=self.level.get())
        self.clean_jobs()
        self.folder = os.path.join(JOB_DIR, time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(self.folder, exist_ok=True)
        self.state_ = None
        self.l_song.configure(text="歌詞")
        self.l_lyr.configure(text="處理中…", text_color=MUTED)
        self.fill([])
        self.run_level = self.level.get()       # 處理途中改選精細度，不影響這一次
        self.launch("full", source=src, level=self.run_level, out=self.out, title=names[0], artist=names[1])

    def launch(self, mode, **job):
        self.mode = mode
        base = {"source": "", "level": self.level.get(), "out": self.out}
        if mode == "lyrics":
            with open(os.path.join(self.folder, "job.json"), encoding="utf-8") as f:
                base = json.load(f)
            for k in ("choice", "lyrics_text", "research"):
                base.pop(k, None)
        base.update(job, mode=mode)
        with open(os.path.join(self.folder, "job.json"), "w", encoding="utf-8") as f:
            json.dump(base, f, ensure_ascii=False)
        ev = os.path.join(self.folder, "events.jsonl")
        open(ev, "w").close()
        self.pos, self.step = 0, None
        for key, (dot, nm, pc) in self.step_rows.items():
            skip = mode == "lyrics" and key not in ("align", "lyrics") or mode == "lyrics" and key == "lyrics" \
                and not job.get("research")
            dot.configure(text="–" if skip else "○", text_color=MUTED)
            nm.configure(text_color=MUTED)
            pc.configure(text="")
        self.bar.set(0)
        self.say("")
        cmd = [sys.executable] if FROZEN else [sys.executable, os.path.join(APP_DIR, "KTVGenerator.py")]
        flags = {"creationflags": 0x08000000 | 0x00004000} if os.name == "nt" else {}  # 不開黑視窗、讓出電腦
        self.proc = subprocess.Popen(cmd + ["--worker", self.folder], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.folder, **flags)
        self.busy()
        self.after(150, self.poll)

    def poll(self):
        if not self.proc:
            return
        ended = self.proc.poll() is not None
        try:
            with open(os.path.join(self.folder, "events.jsonl"), encoding="utf-8") as f:
                f.seek(self.pos)
                while True:
                    line = f.readline()
                    if not line.endswith("\n"):
                        break
                    self.pos = f.tell()
                    self.event(json.loads(line))
        except OSError:
            pass
        if self.proc is None:
            return
        if ended:
            self.finish_error("背景工作意外結束了。常見原因是記憶體不夠，請關掉其他程式，或把精細度調低一級再試。")
            return
        self.after(150, self.poll)

    def event(self, ev):
        if "stage" in ev:
            self.on_stage(ev["stage"], ev["p"], ev.get("msg", ""))
        elif "song" in ev:
            s = ev["song"]
            self.l_song.configure(text=" - ".join(x for x in (s["artist"], s["title"]) if x) or s["video_title"])
        elif "files" in ev:
            pass
        elif "done" in ev:
            self.proc = None
            self.state_ = ev["done"]
            if self.mode == "full" and self.state_.get("speed"):
                sp = dict(self.cfg.get("speed", {}))
                sp[self.run_level] = self.state_["speed"]
                self.cfg["speed"] = sp
                paths.save_settings(speed=sp)
            for key, (dot, nm, pc) in self.step_rows.items():
                if dot.cget("text") != "–":
                    self.mark(key, not (key == "align" and self.state_["lyrics"]["status"] == "none"
                                        or key == "lyrics" and self.mode == "full" and not self.state_["candidates"]))
            self.bar.set(1)
            self.show_result()
            self.show_levels()
            self.idle()
        elif "error" in ev:
            self.finish_error(ev["error"])

    def mark(self, key, ok):
        dot, nm, pc = self.step_rows[key]
        dot.configure(text="✓" if ok else "✕", text_color=OKC if ok else WARN)
        nm.configure(text_color=TEXT)
        pc.configure(text="")

    def on_stage(self, key, p, msg):
        if key != self.step:
            if self.step and self.step != key:
                self.mark(self.step, True)
            self.step, self.step_began, self.p0 = key, time.time(), p
            dot, nm, _ = self.step_rows[key]
            dot.configure(text="●", text_color=ACCENT)
            nm.configure(text_color=TEXT)
        self.bar.set(p)
        if p <= 0:
            self.step_began, self.p0 = time.time(), 0
        left = ""
        spent = time.time() - self.step_began
        if p - self.p0 > 0.04 and spent > 4 and p < 1:
            left = "，剩" + minutes(spent * (1 - p) / (p - self.p0))
        self.step_rows[key][2].configure(text="%d%%%s" % (p * 100, left) if p > 0 else "")
        self.say(msg)

    def finish_error(self, text):
        self.proc = None
        if self.step:
            self.mark(self.step, False)
        self.say(text, WARN)
        self.l_lyr.configure(text="這次沒有做完。" if self.mode == "full" else "歌詞沒有更新。", text_color=WARN)
        self.idle()

    def cancel(self):
        self.kill()
        self.finish_error("已取消。")

    def kill(self):
        p, self.proc = self.proc, None
        if not p or p.poll() is not None:
            return
        if os.name == "nt":  # 連同 ffmpeg、yt-dlp 一起結束
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], creationflags=0x08000000,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            p.kill()
        p.wait()

    def clean_jobs(self, keep=2):
        """只留最近幾首的暫存檔（換歌詞時要用），其餘刪掉。"""
        try:
            old = sorted(d for d in os.listdir(JOB_DIR) if len(d) == 15 and d[8] == "-")[:-keep]
        except OSError:
            return
        for d in old:
            shutil.rmtree(os.path.join(JOB_DIR, d), ignore_errors=True)

    def quit_app(self):
        if self.proc and not messagebox.askyesno("還在處理", "這首歌還沒做完，確定要關掉嗎？"):
            return
        self.kill()
        self.destroy()

    # ---------- 歌詞 ----------

    def fill(self, rows):
        b = self.box
        b.configure(state="normal")
        b.delete("1.0", "end")
        b.tag_config("t", foreground=self.tone(MUTED))
        b.tag_config("warn", foreground=self.tone(WARN))
        for t, text, sure in rows:
            stamp = "%02d:%05.2f" % divmod(t, 60) if t is not None else "沒唱到　"
            b.insert("end", stamp + "　", "t" if sure else "warn")
            b.insert("end", text + "\n", None if sure else "warn")
        b.configure(state="disabled")

    def show_result(self):
        s = self.state_
        ly = s["lyrics"]
        self.l_song.configure(text=" - ".join(x for x in (s["artist"], s["title"]) if x) or s["name"])
        rows = ly["rows"]
        self.fill(rows)
        unsure = sum(1 for r in rows if not r[2])
        if ly["status"] == "ok":
            text = "歌詞來源：%s" % ly["source"]
            if unsure:
                text += "\n橘色的 %d 句時間比較沒把握，建議聽一下。" % unsure
            self.l_lyr.configure(text=text, text_color=MUTED)
            self.say("完成，檔案已經存好。", OKC)
        elif ly["status"] == "check":
            self.l_lyr.configure(text="歌詞來源：%s\n聽不出歌詞與歌聲的對應，時間是用網路上的時間推算的，請聽一下再用。"
                                 % ly["source"], text_color=WARN)
            self.say("兩個 mp3 已經存好，歌詞時間請確認。", WARN)
        else:
            self.l_lyr.configure(text=ly.get("reason", "") + "\n可以改歌名、歌手後按「重新找歌詞」，或按「自己貼歌詞」。",
                                 text_color=WARN)
            self.say("兩個 mp3 已經存好，這次沒有歌詞檔。", WARN)
        self.labels = [c["label"] for c in s.get("candidates", [])]
        self.names = ["%d. %s" % (i + 1, x) for i, x in enumerate(self.labels)]
        self.pick_lyr.configure(values=self.names or ["沒有其他歌詞"])
        i = ly.get("index", -1)
        self.pick_lyr.set(self.names[i] if 0 <= i < len(self.names) else "換另一份歌詞")

    def choose(self, name):
        if name in getattr(self, "names", []) and self.state_:
            self.launch("lyrics", choice=self.names.index(name))

    def search_again(self):
        d = Dialog(self, "重新找歌詞", "確認歌名和歌手，會重新上網找。", [
            ("歌名", self.state_.get("title", "")), ("歌手", self.state_.get("artist", ""))])
        if d.result and d.result[0].strip():
            self.launch("lyrics", research=True, title=d.result[0].strip(), artist=d.result[1].strip())

    def own_lyrics(self):
        d = Dialog(self, "自己貼歌詞", "一行一句，照唱的順序貼上。重複唱的副歌也要重複貼。", None)
        if d.result and d.result.strip():
            self.launch("lyrics", lyrics_text=d.result)


class Dialog(ctk.CTkToplevel):
    """fields 有給就是幾個單行欄位；None 就是一大塊文字。"""

    def __init__(self, app, title, hint, fields):
        super().__init__(app, fg_color=BG)
        self.title(title)
        self.result = None
        self.transient(app)
        self.grid_columnconfigure(0, weight=1)
        app.label(self, hint, 13, color=MUTED).grid(row=0, column=0, sticky="w", padx=18, pady=(16, 8))
        if fields is None:
            self.geometry("560x560")
            self.grid_rowconfigure(1, weight=1)
            t = ctk.CTkTextbox(self, font=app.f(14), fg_color=CARD, text_color=TEXT, border_width=1,
                               border_color=LINE, corner_radius=8)
            t.grid(row=1, column=0, sticky="nsew", padx=18)
            self.read = lambda: t.get("1.0", "end")
            first = t
        else:
            self.geometry("460x240")
            es = []
            for i, (name, val) in enumerate(fields):
                e = app.field(self, name)
                e.grid(row=i + 1, column=0, sticky="ew", padx=18, pady=4)
                app.set_entry(e, val)
                es.append(e)
            self.read = lambda: [e.get() for e in es]
            first = es[0]
        ctk.CTkButton(self, text="對時間" if fields is None else "找歌詞", height=40, font=app.f(14, True), command=self.ok,
                      fg_color=ACCENT, hover_color=ACCENT_DARK, text_color="#FFFFFF").grid(
            row=9, column=0, sticky="ew", padx=18, pady=14)
        self.after(150, lambda: (self.lift(), first.focus_set()))
        self.after(100, self.grab_set)
        app.wait_window(self)

    def ok(self):
        self.result = self.read()
        self.destroy()


def size(mb):
    return "%.1f GB" % (mb / 1000) if mb >= 1000 else "%d MB" % mb


def main():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KTVGenerator")
        except Exception:
            pass
    ctk.set_appearance_mode("system")
    App().mainloop()
