"""操作介面。實際工作都在另一個程序，這裡只負責按鈕、進度與歌詞顯示。"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import __version__, lrcfile, models, paths, player, update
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
REMOVE_TEXT = {
    "all": ("全部人聲", "主唱、和聲都去掉。"),
    "lead": ("只去主唱", "後面的和聲會留在伴奏裡，比較像 KTV。"),
    "male": ("只去男聲", "對唱用：男生的部分給你唱，女聲還在。男生音很高時會分錯。"),
    "female": ("只去女聲", "對唱用：女生的部分給你唱，男聲還在。男生音很高時會分錯。"),
}
STEPS = {"download": "下載歌曲", "lyrics": "找網路歌詞", "separate": "去人聲", "export": "輸出兩個 mp3",
         "align": "對歌詞時間"}
TRACKS = {"有人聲": "vocal", "伴奏": "inst"}
LEAD_IN = 1.0                               # 試聽一句時，從它前面幾秒開始
STATUS = {"wait": ("等待中", MUTED), "run": ("處理中", ACCENT), "done": ("完成", OKC), "fail": ("沒做成", WARN),
          "stop": ("已停止", WARN)}


def minutes(sec):
    return "不到 1 分鐘" if sec < 50 else "約 %d 分鐘" % max(1, round(sec / 60))


def find_sources(text):
    """從貼上的文字找出每一首歌；回傳 (清單, 錯誤訊息)。一次可以貼好幾個網址。"""
    text = text.strip()
    if os.path.isfile(text.strip('"')):
        return [text.strip('"')], ""
    found = [u.strip("<>\"'，,") for u in re.findall(r"https?://[^\s，]+", text)]
    if not found:
        return [], "這不像網址。請貼完整的網址（https:// 開頭）。"
    single = [u for u in dict.fromkeys(found) if not re.search(r"youtube\.com/playlist\?", u, re.I)]
    if not single:
        return [], "這是整份播放清單的網址，請改貼單首歌的網址，可以一次貼好幾個。"
    return single, ""


class Item:
    """清單裡的一首歌。"""

    def __init__(self, src, level, remove, title="", artist=""):
        self.src, self.level, self.remove, self.title, self.artist = src, level, remove, title, artist
        self.status, self.note, self.folder, self.state = "wait", "", None, None
        self.line, self.rev = None, 0       # 選到第幾句、歌詞改過幾次
        self.undo, self.first = [], None    # 可以復原的時間、第一次微調前的時間
        self.old = False                    # 從硬碟打開的舊歌，沒有暫存檔，不能重找歌詞
        self.name = " - ".join(x for x in (artist, title) if x) or (
            os.path.basename(src) if os.path.isfile(src) else re.sub(r"^https?://(www\.)?", "", src))


class App(ctk.CTk):
    def __init__(self):
        super().__init__(fg_color=BG)
        self.title("KTV 伴奏產生器 %s" % __version__)
        self.geometry("1120x800")
        self.minsize(980, 760)
        self.cfg = paths.load_settings()
        self.items, self.sel, self.cur, self.proc = [], None, None, None
        self.pos, self.mode, self.step, self.step_began, self.p0 = 0, "full", None, 0.0, 0.0
        self.rows = {}
        self.names = []
        self.player = player.Player()
        self.loaded = self.loading = self.shown = None      # 播放器裡、正在讀進來、畫面上的是哪首歌
        self.now = self.replay = None                       # 正在唱第幾句；排定的重聽
        self.dragging = False
        self.level = tk.StringVar(value=self.cfg.get("level", "standard"))
        self.remove = self.cfg.get("remove", "all")
        self.out = self.cfg.get("out") or paths.default_output()
        self.f = lambda size, bold=False: ctk.CTkFont(FONT, size, "bold" if bold else "normal")
        self.clean_jobs()
        self.grid_columnconfigure(0, weight=0, minsize=480)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.build_left()
        self.build_right()
        self.build_update()
        self.refresh()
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
        left.grid(row=1, column=0, sticky="nsew", padx=(18, 9), pady=16)
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(4, weight=1)

        c = self.card(left)
        c.grid(row=0, column=0, sticky="ew")
        c.grid_columnconfigure(0, weight=1)
        self.label(c, "YouTube 網址（可以一次貼好幾個）", 14, True).grid(row=0, column=0, columnspan=2, sticky="w",
                                                               padx=16, pady=(12, 4))
        self.entry = self.field(c, "https://www.youtube.com/watch?v=…")
        self.entry.grid(row=1, column=0, sticky="ew", padx=(16, 8))
        self.entry.bind("<Return>", lambda e: self.start())
        self.ghost(c, "貼上", self.paste, 64).grid(row=1, column=1, padx=(0, 16))
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 14))
        row.grid_columnconfigure((0, 1), weight=1)
        self.e_title = self.field(row, "歌名（可不填）")
        self.e_title.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.e_artist = self.field(row, "歌手（可不填）")
        self.e_artist.grid(row=0, column=1, sticky="ew", padx=4)
        self.ghost(row, "選音檔", self.pick_file, 64).grid(row=0, column=2, padx=(4, 0))

        c = self.card(left)
        c.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        c.grid_columnconfigure(0, weight=1)
        self.label(c, "要去掉什麼", 14, True).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        names = [t[0] for t in REMOVE_TEXT.values()]
        self.seg = ctk.CTkSegmentedButton(c, values=names, command=self.pick_remove, height=36, font=self.f(13, True),
                                          fg_color=BG, unselected_color=BG, unselected_hover_color=SOFT,
                                          selected_color=ACCENT, selected_hover_color=ACCENT_DARK, text_color=TEXT,
                                          corner_radius=8, dynamic_resizing=False)
        self.seg.grid(row=1, column=0, sticky="ew", padx=16)
        self.l_remove = self.label(c, "", 12, color=MUTED)
        self.l_remove.grid(row=2, column=0, sticky="w", padx=16, pady=(4, 10))

        c = self.card(left)
        c.grid(row=2, column=0, sticky="ew", pady=10)
        c.grid_columnconfigure(0, weight=1)
        self.label(c, "精細度", 14, True).grid(row=0, column=0, sticky="w", padx=16, pady=(12, 4))
        self.level_rows = {}
        for i, key in enumerate(LEVEL_TEXT):
            r = ctk.CTkFrame(c, fg_color="transparent", corner_radius=8, border_width=1, border_color=LINE)
            r.grid(row=i + 1, column=0, sticky="ew", padx=16, pady=(0, 6 if i < 2 else 14))
            r.grid_columnconfigure(1, weight=1)
            b = ctk.CTkRadioButton(r, text=LEVEL_TEXT[key][0], variable=self.level, value=key, font=self.f(14, True),
                                   text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_DARK, border_color=MUTED,
                                   radiobutton_width=18, radiobutton_height=18, border_width_checked=5,
                                   command=self.show_choice, width=72)
            b.grid(row=0, column=0, padx=(12, 4), pady=8)
            d = self.label(r, LEVEL_TEXT[key][1], 12, color=MUTED)
            d.grid(row=0, column=1, sticky="w")
            t = self.label(r, "", 12, color=MUTED)
            t.grid(row=0, column=2, padx=12)
            for w in (r, d, t):
                w.bind("<Button-1>", lambda e, k=key: self.set_level(k))
            self.level_rows[key] = (r, t, b)

        c = ctk.CTkFrame(left, fg_color="transparent")
        c.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        c.grid_columnconfigure(0, weight=1)
        self.l_out = self.label(c, "", 12, color=MUTED)
        self.l_out.grid(row=0, column=0, sticky="w", padx=4)
        self.ghost(c, "換資料夾", self.pick_out, 92).grid(row=0, column=1)
        self.b_go = ctk.CTkButton(c, text="開始", command=self.start, height=46, font=self.f(16, True), corner_radius=10,
                                  fg_color=ACCENT, hover_color=ACCENT_DARK, text_color="#FFFFFF")
        self.b_go.grid(row=1, column=0, sticky="ew", pady=(10, 0), padx=(0, 8))
        self.b_stop = self.ghost(c, "停止", self.cancel, 92)
        self.b_stop.configure(height=46)
        self.b_stop.grid(row=1, column=1, pady=(10, 0))

        c = self.card(left)
        c.grid(row=4, column=0, sticky="nsew")
        c.grid_columnconfigure(0, weight=1)
        self.l_step = self.label(c, "", 13, True)
        self.l_step.grid(row=0, column=0, sticky="w", padx=16, pady=(12, 0))
        self.l_left = self.label(c, "", 12, color=MUTED)
        self.l_left.grid(row=0, column=1, sticky="e", padx=16, pady=(12, 0))
        self.bar = ctk.CTkProgressBar(c, height=8, progress_color=ACCENT, fg_color=LINE, corner_radius=4)
        self.bar.set(0)
        self.bar.grid(row=1, column=0, columnspan=2, sticky="ew", padx=16, pady=(6, 4))
        self.l_msg = self.label(c, "", 12, color=MUTED, wraplength=420)
        self.l_msg.grid(row=2, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 10))
        c.grid_rowconfigure(3, weight=1)
        self.l_ver = self.label(c, "版本 %s" % __version__, 12, color=MUTED)
        self.l_ver.grid(row=4, column=0, sticky="w", padx=16, pady=(0, 10))
        self.b_check = self.ghost(c, "檢查更新", lambda: self.check_update(True), 80)
        self.b_check.configure(height=28, font=self.f(12))
        self.b_check.grid(row=4, column=1, padx=16, pady=(0, 10))
        self.show_choice()
        self.show_out()

    def build_right(self):
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(9, 18), pady=16)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        c = self.card(right)
        c.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        c.grid_columnconfigure(0, weight=1)
        self.l_list = self.label(c, "清單", 14, True)
        self.l_list.grid(row=0, column=0, sticky="w", padx=16, pady=(10, 2))
        self.b_clear = self.ghost(c, "清掉做完的", self.clear_done, 92)
        self.b_clear.configure(height=28, font=self.f(12))
        self.b_clear.grid(row=0, column=2, padx=(0, 16), pady=(10, 2))
        self.b_old = self.ghost(c, "開以前做好的歌", self.open_old, 112)
        self.b_old.configure(height=28, font=self.f(12))
        self.b_old.grid(row=0, column=1, padx=8, pady=(10, 2))
        self.list = ctk.CTkScrollableFrame(c, height=140, fg_color="transparent", corner_radius=0)
        self.list.grid(row=1, column=0, columnspan=3, sticky="ew", padx=6, pady=(0, 8))
        self.list.grid_columnconfigure(0, weight=1)
        self.l_empty = self.label(self.list, "貼上網址按「開始」，歌會排在這裡一首一首做。", 12, color=MUTED)

        c = self.card(right)
        c.grid(row=1, column=0, sticky="nsew")
        c.grid_columnconfigure(0, weight=1)
        c.grid_rowconfigure(3, weight=1)
        self.l_song = self.label(c, "歌詞", 16, True)
        self.l_song.grid(row=0, column=0, sticky="w", padx=(16, 110), pady=(12, 0))
        w = self.ghost(c, "打開資料夾", self.open_folder, 84)
        w.configure(height=28, font=self.f(12))
        w.grid(row=0, column=0, sticky="e", padx=16, pady=(12, 0))
        self.l_lyr = self.label(c, "", 12, color=MUTED, wraplength=520)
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
        inner = self.inner = self.box._textbox
        inner.configure(cursor="hand2", exportselection=False)
        inner.bind("<ButtonRelease-1>", self.click_line)
        for keys, cmd in ((("<space>",), self.toggle), (("<Left>",), lambda: self.nudge(-0.1)),
                          (("<Right>",), lambda: self.nudge(0.1)), (("<Up>",), lambda: self.step(-1)),
                          (("<Down>",), lambda: self.step(1)), (("<Return>",), self.set_now),
                          (("<Control-z>", "<Control-Z>"), self.undo_edit)):
            for k in keys:
                inner.bind(k, lambda e, f=cmd: (f(), "break")[1])

        # 微調選到的那一句
        row = self.edit = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=4, column=0, sticky="ew", padx=16, pady=(8, 0))
        row.grid_columnconfigure(6, weight=1)
        self.edits = []

        def small(text, cmd, width, col, pad=(0, 4)):
            w = self.ghost(row, text, cmd, width)
            w.configure(height=30, font=self.f(12))
            w.grid(row=0, column=col, padx=pad)
            self.edits.append(w)
            return w
        small("早 0.5", lambda: self.nudge(-0.5), 52, 0)
        small("早 0.1", lambda: self.nudge(-0.1), 52, 1)
        self.l_time = ctk.CTkLabel(row, text="--:--.--", width=74, font=self.f(14, True), text_color=TEXT)
        self.l_time.grid(row=0, column=2, padx=(0, 4))
        small("晚 0.1", lambda: self.nudge(0.1), 52, 3)
        small("晚 0.5", lambda: self.nudge(0.5), 52, 4)
        small("設成現在", self.set_now, 70, 5)
        self.follow = ctk.CTkCheckBox(row, text="後面的一起移", font=self.f(12), text_color=TEXT, fg_color=ACCENT,
                                      hover_color=ACCENT_DARK, border_color=MUTED, checkbox_width=18, checkbox_height=18,
                                      border_width=2, width=100)
        self.follow.grid(row=0, column=6, sticky="e")
        self.edits.append(self.follow)
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=5, column=0, sticky="ew", padx=16, pady=(4, 0))
        row.grid_columnconfigure(0, weight=1)
        self.l_edit = self.label(row, "", 12, color=MUTED)
        self.l_edit.grid(row=0, column=0, sticky="w")
        self.b_undo = self.ghost(row, "復原", self.undo_edit, 52)
        self.b_undo.grid(row=0, column=1, padx=(0, 4))
        self.b_orig = self.ghost(row, "還原成原本的", self.restore, 92)
        self.b_orig.grid(row=0, column=2)
        for w in (self.b_undo, self.b_orig):
            w.configure(height=28, font=self.f(12))

        # 播放
        row = ctk.CTkFrame(c, fg_color="transparent")
        row.grid(row=6, column=0, sticky="ew", padx=16, pady=(6, 12))
        row.grid_columnconfigure(1, weight=1)
        self.b_play = ctk.CTkButton(row, text="播放", command=self.toggle, width=72, height=34, font=self.f(13, True),
                                    corner_radius=8, fg_color=ACCENT, hover_color=ACCENT_DARK, text_color="#FFFFFF",
                                    text_color_disabled="#FFFFFF")
        self.b_play.grid(row=0, column=0, padx=(0, 6))
        self.slide = ctk.CTkSlider(row, from_=0, to=1, height=16, progress_color=ACCENT, button_color=ACCENT,
                                   button_hover_color=ACCENT_DARK, fg_color=LINE, command=self.drag)
        self.slide.set(0)
        self.slide.grid(row=0, column=1, sticky="ew")
        self.slide.bind("<ButtonRelease-1>", self.drop_slide)
        self.l_pos = self.label(row, "0:00 / 0:00", 12, color=MUTED, width=84)
        self.l_pos.grid(row=0, column=2, padx=(6, 6))
        self.track = ctk.CTkSegmentedButton(row, values=list(TRACKS), command=self.pick_track, height=34, width=124,
                                            font=self.f(12), fg_color=BG, unselected_color=BG,
                                            unselected_hover_color=SOFT, selected_color=ACCENT,
                                            selected_hover_color=ACCENT_DARK, text_color=TEXT, corner_radius=8,
                                            dynamic_resizing=False)
        self.track.grid(row=0, column=3)
        self.pick_track("有人聲")

    # ---------- 更新 ----------

    def build_update(self):
        """有新版時才出現在最上面的一條。"""
        c = self.bar_new = ctk.CTkFrame(self, fg_color=SOFT, corner_radius=12, border_width=1, border_color=ACCENT)
        c.grid_columnconfigure(0, weight=1)
        self.l_new = self.label(c, "", 13, True, wraplength=820)
        self.l_new.grid(row=0, column=0, sticky="w", padx=16, pady=10)
        self.b_new = ctk.CTkButton(c, text="更新", height=32, width=110, font=self.f(13, True), corner_radius=8,
                                   fg_color=ACCENT, hover_color=ACCENT_DARK, text_color="#FFFFFF")
        self.b_new.grid(row=0, column=1, padx=(8, 6))
        ctk.CTkButton(c, text="✕", width=28, height=28, font=self.f(12), fg_color="transparent", hover_color=LINE,
                      text_color=MUTED, command=self.bar_new.grid_forget).grid(row=0, column=2, padx=(0, 10))
        self.up_state = "idle"              # idle → checking → found → loading → ready
        self.plan = None
        if update.available():
            threading.Thread(target=update.tidy, daemon=True).start()
            self.after(1500, self.check_update)

    def show_update(self, text, button=None, cmd=None):
        self.l_new.configure(text=text)
        if button:
            self.b_new.configure(text=button, command=cmd)
            self.b_new.grid(row=0, column=1, padx=(8, 6))
        else:
            self.b_new.grid_forget()
        self.bar_new.grid(row=0, column=0, columnspan=2, sticky="ew", padx=18, pady=(16, 0))

    def background(self, work, done, failed="連不上更新網站，請確認網路後再試。"):
        """在旁邊的執行緒做事，做完回到介面呼叫 done(結果, 錯誤訊息)。"""
        box = []

        def go():
            try:
                box.append((work(), ""))
            except paths.UserError as e:
                box.append((None, str(e)))
            except Exception as e:
                box.append((None, "%s（%s）" % (failed, e)))

        def wait():
            if box:
                done(*box[0])
            else:
                self.after(100, wait)
        threading.Thread(target=go, daemon=True).start()
        wait()

    def check_update(self, asked=False):
        if not update.available():
            self.l_ver.configure(text="版本 %s（從原始碼執行，不能自動更新）" % __version__)
            return
        if self.up_state != "idle":
            return
        self.up_state = "checking"
        if asked:
            self.l_ver.configure(text="版本 %s・檢查中…" % __version__)

        def done(plan, err):
            self.up_state = "idle"
            if plan:
                self.plan = plan
                self.offer_update()
            elif err and "下載頁" in err:
                self.show_update(err, "打開下載頁", lambda: webbrowser.open(update.PAGE))
            if asked or plan:
                self.l_ver.configure(text="版本 %s・%s" % (__version__, "有新版" if plan else err and "檢查不到" or "已經是最新版"))
        self.background(update.check, done)

    def offer_update(self):
        p = self.plan
        self.up_state = "idle"
        self.show_update("有新版 %s，只要下載 %s。%s" % (p.version, size(max(1, p.size / 1e6)), p.notes.split("\n")[0]),
                         "更新", self.load_update)

    def load_update(self):
        if self.up_state != "idle":
            return
        self.up_state, at = "loading", [0.0]

        def tick():
            if self.up_state == "loading":
                self.l_new.configure(text="正在下載新版 %s… %d%%　可以繼續用，還沒換檔。" % (self.plan.version, at[0] * 100))
                self.after(300, tick)

        def done(_, err):
            self.up_state = "idle" if err else "ready"
            if err:
                self.show_update(err, "再試一次", self.load_update)
            else:
                self.show_update("新版 %s 已下載並核對完成。重新開啟就會換上，歌曲、設定和模型都會留著。" % self.plan.version,
                                 "換上並重開", self.finish_update)
        self.show_update("")
        tick()
        self.background(lambda: update.download(self.plan, lambda x: at.__setitem__(0, x)), done)

    def finish_update(self):
        if self.proc:
            self.show_update("清單還在處理。等做完或按「停止」後，再按一次。", "換上並重開", self.finish_update)
            return
        try:
            update.install(self.plan)
        except paths.UserError as e:
            self.show_update(str(e), "再試一次", self.finish_update)
            return
        self.player.unload()
        update.restart()
        self.destroy()

    # ---------- 選項 ----------

    def tone(self, color):
        return color[1] if ctk.get_appearance_mode() == "Dark" else color[0]

    def set_level(self, key):
        from . import separate
        if key not in separate.levels(self.remove):
            return
        self.level.set(key)
        self.show_choice()

    def set_remove(self, key):
        self.remove = key
        self.show_choice()

    def pick_remove(self, name):
        self.set_remove(next(k for k, t in REMOVE_TEXT.items() if t[0] == name))

    def show_choice(self):
        from . import separate
        self.seg.set(REMOVE_TEXT[self.remove][0])
        for t in REMOVE_TEXT.values():      # 選到的字用白色，其他跟著主題
            self.seg._buttons_dict[t[0]].configure(
                text_color="#FFFFFF" if t is REMOVE_TEXT[self.remove] else TEXT)
        self.l_remove.configure(text=REMOVE_TEXT[self.remove][1])
        can = separate.levels(self.remove)
        if self.level.get() not in can:
            self.level.set("standard")
        speeds = self.cfg.get("speeds", {})
        for key, (row, t, b) in self.level_rows.items():
            on = self.level.get() == key
            b.configure(state="normal" if key in can else "disabled")
            row.configure(border_color=ACCENT if on else LINE, fg_color=SOFT if on else "transparent")
            sec = speeds.get(key + "/" + self.remove, separate.estimate(key, self.remove)) * 240
            t.configure(text="4 分鐘的歌" + minutes(sec) if key in can else "只去主唱沒有這一級")
        todo = sum(models.MODELS[m][1] for m in separate.needed(self.level.get(), self.remove) + ["mms_fa"]
                   if not models.have(m))
        if not self.proc:
            self.say("這個選項第一次用會先下載 %s 的模型，只下載一次。" % size(todo) if todo else "")

    def show_out(self):
        s = self.out if len(self.out) < 46 else "…" + self.out[-44:]
        self.l_out.configure(text="存到：" + s)

    def paste(self):
        try:
            s = self.clipboard_get()
        except tk.TclError:
            return
        old = self.entry.get().strip()
        new = " ".join(s.split())
        self.set_entry(self.entry, old + " " + new if old and new.startswith("http") and new not in old else new)

    def set_entry(self, e, s):
        e.delete(0, "end")
        if s:
            e.insert(0, s)

    def pick_file(self):
        ps = filedialog.askopenfilenames(title="選歌，可以一次選好幾首", filetypes=[
            ("音樂與影片", "*.mp3 *.m4a *.wav *.flac *.aac *.ogg *.opus *.wma *.mp4 *.mkv *.webm"), ("所有檔案", "*.*")])
        if len(ps) == 1:
            self.set_entry(self.entry, os.path.normpath(ps[0]))
        elif ps:
            self.add([os.path.normpath(p) for p in ps])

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

    def open_folder(self):
        os.makedirs(self.out, exist_ok=True)
        p = ((self.sel and self.sel.state or {}).get("files") or {})
        p = p.get("inst") or p.get("vocal")
        if p and os.name == "nt" and os.path.exists(p):
            subprocess.Popen('explorer /select,"%s"' % p)
        else:
            self.open_path(os.path.dirname(p) if p else self.out)

    def say(self, text, color=MUTED):
        self.l_msg.configure(text=text, text_color=color)

    # ---------- 清單 ----------

    def add(self, sources, title="", artist=""):
        new = [Item(s, self.level.get(), self.remove, title, artist) for s in sources]
        self.items += new
        paths.save_settings(level=self.level.get(), remove=self.remove)
        if self.sel is None:
            self.sel = new[0]
        self.refresh()
        return new

    def drop(self, it):
        if it is self.cur and self.proc:
            self.kill()
            it.status, it.note = "stop", ""
            self.after(10, self.next)
        self.items.remove(it)
        if self.sel is it:
            self.sel = self.cur if self.cur in self.items else (self.items[-1] if self.items else None)
        self.refresh()

    def clear_done(self):
        self.items = [i for i in self.items if i.status != "done"]
        if self.sel not in self.items:
            self.sel = self.cur if self.cur in self.items else (self.items[0] if self.items else None)
        self.refresh()

    def select(self, it):
        self.sel = it
        self.refresh()

    def open_old(self):
        """開以前做好的歌來聽、來調歌詞時間。"""
        ps = filedialog.askopenfilenames(title="選做好的歌（mp3 或 lrc 都可以）",
                                         initialdir=self.out if os.path.isdir(self.out) else None,
                                         filetypes=[("做好的歌", "*.mp3 *.m4a *.lrc"), ("所有檔案", "*.*")])
        if ps:
            self.add_old(ps)

    def add_old(self, ps):
        last = None
        for p in ps:
            song = lrcfile.find_song(p)
            f = song["files"]
            if not (f.get("vocal") or f.get("inst")):
                self.say("「%s」旁邊沒有同名的 mp3，沒辦法播放。" % os.path.basename(p), WARN)
                continue
            same = [i for i in self.items if i.state and set((i.state.get("files") or {}).values()) & set(f.values())]
            if same:                        # 清單裡已經有了，直接選它
                last = same[0]
                continue
            tag = os.path.splitext(os.path.basename(f.get("inst", "")))[0]
            it = Item(p, "", next((k for k, t in (("lead", "(留和聲)"), ("male", "(去男聲)"), ("female", "(去女聲)"))
                                   if tag.endswith(t)), "all"), "", "")
            it.name, it.status, it.old = song["name"], "done", True
            ok = bool(song["rows"])
            it.state = dict(name=song["name"], title=song["title"], artist=song["artist"], files=f, candidates=[],
                            lyrics=dict(status="ok" if ok else "none", rows=song["rows"], index=-1,
                                        source=os.path.basename(f.get("lrc_vocal") or f.get("lrc_inst") or ""),
                                        reason="這首歌旁邊沒有同名的 .lrc 歌詞。"))
            self.items.append(it)
            last = it
        if last:
            self.sel = last
        self.refresh()

    def refresh(self):
        """依目前狀態重畫清單、歌詞與按鈕。"""
        for it in [i for i in self.rows if i not in self.items]:
            self.rows.pop(it)[0].destroy()
        for n, it in enumerate(self.items):
            if it not in self.rows:
                r = ctk.CTkFrame(self.list, fg_color="transparent", corner_radius=8)
                r.grid_columnconfigure(0, weight=1)
                a = self.label(r, "", 13)
                a.grid(row=0, column=0, sticky="w", padx=(10, 4), pady=5)
                b = self.label(r, "", 12, color=MUTED)
                b.grid(row=0, column=1, padx=4)
                x = ctk.CTkButton(r, text="✕", width=28, height=26, font=self.f(12), fg_color="transparent",
                                  hover_color=LINE, text_color=MUTED, command=lambda i=it: self.drop(i))
                x.grid(row=0, column=2, padx=(0, 6))
                for w in (r, a, b):
                    w.bind("<Button-1>", lambda e, i=it: self.select(i))
                self.rows[it] = (r, a, b)
            r, a, b = self.rows[it]
            r.grid(row=n, column=0, sticky="ew", pady=1)
            r.configure(fg_color=SOFT if it is self.sel else "transparent")
            a.configure(text=it.name if len(it.name) < 34 else it.name[:33] + "…")
            b.configure(text="・".join(([] if it.old else [REMOVE_TEXT[it.remove][0], LEVEL_TEXT[it.level][0]])
                                      + ["以前做好的" if it.old else STATUS[it.status][0]]),
                        text_color=STATUS[it.status][1])
        if self.items:
            self.l_empty.grid_forget()
        else:
            self.l_empty.grid(row=0, column=0, sticky="w", padx=10, pady=6)
        n = {k: sum(i.status == k for i in self.items) for k in STATUS}
        self.l_list.configure(text="清單" + ("　%d 首，完成 %d" % (len(self.items), n["done"]) if self.items else ""))
        self.b_clear.configure(state="normal" if n["done"] else "disabled")
        self.b_go.configure(text="加到清單" if self.proc else "開始")
        self.b_stop.configure(state="normal" if self.proc else "disabled")
        self.show_result()

    # ---------- 執行 ----------

    def start(self):
        text = self.entry.get().strip()
        if text:
            found, bad = find_sources(text)
            if bad:
                self.say(bad, WARN)
                return
            one = len(found) == 1
            self.add(found, self.e_title.get().strip() if one else "", self.e_artist.get().strip() if one else "")
            for e, hint in ((self.entry, None), (self.e_title, "歌名（可不填）"), (self.e_artist, "歌手（可不填）")):
                self.set_entry(e, "")
                if hint:
                    e.configure(placeholder_text=hint)
        elif not self.proc and not any(i.status == "wait" for i in self.items):
            again = [i for i in self.items if i.status in ("fail", "stop")]
            if not again:
                self.say("請先貼上 YouTube 網址，或選一個音檔。", WARN)
                self.entry.focus_set()
                return
            for i in again:                 # 沒做成的再試一次
                i.status, i.note = "wait", ""
        if not self.proc:
            self.next()

    def next(self):
        """做清單裡的下一首；都做完就收工。"""
        if self.proc:
            return
        it = next((i for i in self.items if i.status == "wait"), None)
        if it is None:
            self.cur = None
            awake(False)
            done, bad = (sum(i.status in k for i in self.items) for k in (("done",), ("fail", "stop")))
            self.l_step.configure(text="")
            self.l_left.configure(text="")
            if done or bad:
                self.say("全部做完：%d 首完成%s。" % (done, "，%d 首沒做成，點它看原因，按「開始」會重試" % bad if bad else ""),
                         WARN if bad else OKC)
            self.refresh()
            return
        if self.sel is None or self.sel is self.cur or self.sel.status == "wait":
            self.sel = it
        it.status, it.state = "run", None
        it.folder = os.path.join(JOB_DIR, time.strftime("%Y%m%d-%H%M%S-") + "%03d" % (int(time.time() * 1000) % 1000))
        os.makedirs(it.folder, exist_ok=True)
        self.launch(it, "full", source=it.src, level=it.level, remove=it.remove, out=self.out, title=it.title,
                    artist=it.artist)

    def launch(self, it, mode, **job):
        self.cur, self.mode = it, mode
        base = {}
        path = os.path.join(it.folder, "job.json")
        if mode == "lyrics":
            with open(path, encoding="utf-8") as f:
                base = json.load(f)
            for k in ("choice", "lyrics_text", "research"):
                base.pop(k, None)
        base.update(job, mode=mode)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(base, f, ensure_ascii=False)
        open(os.path.join(it.folder, "events.jsonl"), "w").close()
        self.pos, self.step = 0, None
        self.bar.set(0)
        self.say("")
        cmd = [sys.executable] if FROZEN else [sys.executable, os.path.join(APP_DIR, "KTVGenerator.py")]
        flags = {"creationflags": 0x08000000 | 0x00004000} if os.name == "nt" else {}  # 不開黑視窗、讓出電腦
        self.proc = subprocess.Popen(cmd + ["--worker", it.folder], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=it.folder, **flags)
        awake(True)
        self.refresh()
        self.after(150, self.poll, self.proc)

    def poll(self, proc):
        if proc is not self.proc:           # 已經停止或換下一首
            return
        ended = proc.poll() is not None
        try:
            with open(os.path.join(self.cur.folder, "events.jsonl"), encoding="utf-8") as f:
                f.seek(self.pos)
                while True:
                    line = f.readline()
                    if not line.endswith("\n"):
                        break
                    self.pos = f.tell()
                    self.event(json.loads(line))
        except OSError:
            pass
        if proc is not self.proc:
            return
        if ended:
            self.failed("背景工作意外結束了。常見原因是記憶體不夠，請關掉其他程式，或把精細度調低一級再試。")
            return
        self.after(150, self.poll, proc)

    def event(self, ev):
        it = self.cur
        if "stage" in ev:
            self.on_stage(ev["stage"], ev["p"], ev.get("msg", ""))
        elif "song" in ev:
            s = ev["song"]
            it.name = " - ".join(x for x in (s["artist"], s["title"]) if x) or s["video_title"]
            self.refresh()
        elif "done" in ev:
            self.proc = None
            it.state, it.status, it.note = ev["done"], "done", ""
            it.line, it.undo, it.first, it.rev = None, [], None, it.rev + 1
            if self.loaded is it:           # 檔案重做過，播放器要重讀
                self.unload()
            it.name = " - ".join(x for x in (it.state["artist"], it.state["title"]) if x) or it.state["name"]
            if self.mode == "full" and it.state.get("speed"):
                sp = dict(self.cfg.get("speeds", {}))
                sp[it.level + "/" + it.remove] = it.state["speed"]
                self.cfg["speeds"] = sp
                paths.save_settings(speeds=sp)
            self.bar.set(1)
            self.show_choice()
            self.next()
        elif "error" in ev:
            self.failed(ev["error"])

    def on_stage(self, key, p, msg):
        if key != self.step:
            self.step, self.step_began, self.p0 = key, time.time(), p
        self.l_step.configure(text=STEPS[key])
        self.bar.set(p)
        if p <= 0:
            self.step_began, self.p0 = time.time(), 0
        left = "%d%%" % (p * 100) if p > 0 else ""
        spent = time.time() - self.step_began
        if p - self.p0 > 0.04 and spent > 4 and p < 1:
            left += "，剩" + minutes(spent * (1 - p) / (p - self.p0))
        self.l_left.configure(text=left)
        self.say(msg or self.cur.name)

    def failed(self, text):
        """這一首沒做成：記下原因，繼續下一首。"""
        self.proc = None
        it = self.cur
        if self.mode == "lyrics":
            it.status = "done"
            self.next()
            self.say("歌詞沒有更新。" + text, WARN)
            return
        it.status, it.note = "fail", text
        only = len(self.items) == 1
        self.next()
        if only:
            self.say(text, WARN)

    def cancel(self):
        """停止目前這首，後面的先不做；按「開始」會接著做。"""
        it = self.cur
        self.kill()
        awake(False)
        if it:
            it.status, it.note = ("done", "") if self.mode == "lyrics" else ("stop", "你按了停止。")
        self.cur = None
        self.l_step.configure(text="")
        self.l_left.configure(text="")
        self.bar.set(0)
        self.say("已停止。按「開始」會接著做清單裡剩下的。", WARN)
        self.refresh()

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

    def clean_jobs(self):
        """開程式時清掉以前留下的暫存檔。"""
        try:
            old = [d for d in os.listdir(JOB_DIR) if re.fullmatch(r"\d{8}-\d{6}(-\d{3})?", d)]
        except OSError:
            return
        for d in old:
            d = os.path.join(JOB_DIR, d)
            try:                            # 兩小時內還有動靜的，可能是另一個開著的視窗正在用
                busy = time.time() - max(e.stat().st_mtime for e in os.scandir(d)) < 7200
            except (OSError, ValueError):
                busy = False
            if not busy:
                shutil.rmtree(d, ignore_errors=True)

    def quit_app(self):
        left = sum(i.status in ("wait", "run") for i in self.items) if self.proc else 0
        if left and not messagebox.askyesno("還在處理", "還有 %d 首沒做完，確定要關掉嗎？" % left):
            return
        self.kill()
        self.player.unload()
        awake(False)
        self.destroy()

    # ---------- 播放 ----------

    def unload(self):
        self.player.unload()
        self.loaded = self.now = None
        self.show_play()

    def pick_track(self, name):
        self.track.set(name)
        for k in TRACKS:
            self.track._buttons_dict[k].configure(text_color="#FFFFFF" if k == name else TEXT)
        self.player.switch(TRACKS[name])

    def toggle(self):
        self.inner.focus_set()              # 之後空白鍵、方向鍵就能用
        if self.player.playing:
            self.player.pause()
            self.show_play()
        else:
            self.play_at(None)

    def play_at(self, at):
        """從 at 秒開始播；第一次要先把 mp3 讀進來。"""
        it = self.sel
        if not it or it.status != "done" or self.loading:
            return
        if self.loaded is it:
            try:
                self.player.play(at)
            except paths.UserError as e:
                self.show_edit(str(e), WARN)
            self.show_play()
            return
        files = it.state.get("files") or {}

        def work():
            got = {k: player.decode(files[k]) for k in ("vocal", "inst") if files.get(k)}
            if not got:
                raise paths.UserError("找不到這首歌的 mp3。")
            return got

        def done(tracks, err):
            self.loading = None
            if self.sel is it and it.status == "done" and tracks:
                want = TRACKS[self.track.get()]
                self.player.load(tracks, want if want in tracks else next(iter(tracks)))
                self.loaded = it
                if want not in tracks:
                    self.pick_track(next(k for k, v in TRACKS.items() if v in tracks))
                self.play_at(at)
            else:
                self.show_play()
                if err and self.sel is it:
                    self.show_edit(err, WARN)
        self.loading = it
        self.b_play.configure(text="讀取中", state="disabled")
        self.background(work, done, "這首歌沒辦法播放。")

    def show_play(self):
        p = self.player
        ok = bool(self.sel and self.sel.status == "done")
        if not self.loading:
            self.b_play.configure(text="暫停" if p.playing else "播放", state="normal" if ok else "disabled")
        if p.playing and not getattr(self, "ticking", False):
            self.ticking = True
            self.tick()
        self.show_pos()

    def tick(self):
        """播放時每 50 毫秒更新一次位置和正在唱的那一句。"""
        self.show_pos()
        if self.player.playing:
            self.after(50, self.tick)
        else:
            self.ticking = False
            self.show_play()
            if self.player.error:
                self.show_edit(self.player.error, WARN)

    def show_pos(self):
        p = self.player
        at, n = p.pos(), p.length
        if not self.dragging:
            self.slide.set(at / n if n else 0)
        self.l_pos.configure(text="%d:%02d / %d:%02d" % (*divmod(int(at), 60), *divmod(int(n), 60)))
        rows = self.rows_now()
        now = None
        if n:
            for i, r in enumerate(rows):
                if r[0] is not None and r[0] <= at + 0.02:
                    now = i
        if now != self.now:
            self.now = now
            self.mark()
            if now is not None and p.playing:
                self.box.see("%d.0" % min(len(rows), now + 4))
                self.box.see("%d.0" % (now + 1))

    def drag(self, x):
        self.dragging = True
        n = self.player.length
        self.l_pos.configure(text="%d:%02d / %d:%02d" % (*divmod(int(x * n), 60), *divmod(int(n), 60)))

    def drop_slide(self, _=None):
        self.dragging = False
        if self.loaded:
            self.player.seek(self.slide.get() * self.player.length)
        self.show_pos()

    # ---------- 微調歌詞時間 ----------

    def rows_now(self):
        it = self.sel
        return it.state["lyrics"]["rows"] if it and it.status == "done" and it.state else []

    def lrcs(self):
        f = self.sel.state.get("files") or {}
        return [f[k] for k in ("lrc_vocal", "lrc_inst") if f.get(k)]

    def mark(self):
        """標出選到的和正在唱的那一句。"""
        b = self.box
        for tag, i in (("pick", self.sel.line if self.sel else None), ("now", self.now)):
            b.tag_remove(tag, "1.0", "end")
            if i is not None:
                b.tag_add(tag, "%d.0" % (i + 1), "%d.0" % (i + 2))

    def click_line(self, e):
        self.inner.focus_set()
        i = int(self.inner.index("@%d,%d" % (e.x, e.y)).split(".")[0]) - 1
        if i < len(self.rows_now()):
            self.choose_line(i)

    def choose_line(self, i):
        """選一句，並從它前面一點開始播。"""
        self.sel.line = i
        self.mark()
        self.show_edit()
        self.box.see("%d.0" % (i + 1))
        self.hear()

    def step(self, d):
        rows, i = self.rows_now(), self.sel.line if self.sel else None
        if rows:
            i = (self.now or 0) if i is None else i + d
            self.choose_line(min(max(i, 0), len(rows) - 1))

    def hear(self):
        self.replay = None
        rows = self.rows_now()
        i = self.sel.line if self.sel else None
        if i is not None and i < len(rows) and rows[i][0] is not None:
            self.play_at(max(0.0, rows[i][0] - LEAD_IN))

    def show_edit(self, text="", color=MUTED):
        it, rows = self.sel, self.rows_now()
        i = it.line if it and rows else None
        if rows and self.proc and self.cur is it:           # 這首正在重對歌詞，等它好了再調
            i, text = None, "正在重新對這首歌的時間，好了再調。"
        for w in self.edits:
            w.configure(state="normal" if i is not None else "disabled")
        self.l_time.configure(text="--:--.--" if i is None or rows[i][0] is None else clock(rows[i][0]))
        redo = bool(self.proc and self.cur is it)
        self.b_undo.configure(state="normal" if rows and it.undo and not redo else "disabled")
        changed = bool(rows) and any(os.path.exists(p + lrcfile.BACKUP) for p in self.lrcs())
        self.b_orig.configure(state="normal" if changed and not redo else "disabled")
        if not text and rows:
            text = ("點一句就從那裡唱。空白鍵暫停，← → 調 0.1 秒，↑ ↓ 換句。" if i is None
                    else "這句在歌裡沒聽到。聽到時按「設成現在」就會加進歌詞。" if rows[i][0] is None else
                    "第 %d 句。改完會再唱一次這句，並存進 .lrc。" % (i + 1))
        self.l_edit.configure(text=text, text_color=color)

    def nudge(self, d):
        i = self.sel.line if self.sel else None
        rows = self.rows_now()
        if i is not None and rows and rows[i][0] is not None:
            self.move_line(rows[i][0] + d)

    def set_now(self):
        if self.sel and self.sel.line is not None and self.loaded is self.sel:
            self.move_line(self.player.pos())
        elif self.rows_now():
            self.show_edit("先點一句讓它播，聽到那句開口時再按「設成現在」。", WARN)

    def move_line(self, t):
        """把選到的那句移到 t 秒。不會超過前後句，順序才不會亂。"""
        it, rows = self.sel, self.rows_now()
        if self.proc and self.cur is it:
            return
        i, was = it.line, rows[it.line][0]
        before = max([r[0] + 0.01 for r in rows[:i] if r[0] is not None], default=0.0)
        after = min([r[0] - 0.01 for r in rows[i + 1:] if r[0] is not None], default=self.player.length or 1e9)
        both = bool(self.follow.get()) and was is not None
        new = round(max(before, t if both else min(t, after)), 2)
        if was is not None and abs(new - was) < 0.005:
            self.show_edit("已經貼到前一句或後一句，不能再移了。要整段移，可以勾「後面的一起移」。", WARN)
            return
        old = [list(r) for r in rows]
        for k in range(i, len(rows) if both else i + 1):
            if k == i or rows[k][0] is not None:
                rows[k][0] = new if k == i else round(rows[k][0] + new - was, 2)
                rows[k][2] = "mine"
        if self.store(rows, old):
            it.undo.append(old)
            it.first = it.first or old
            limited = abs(new - t) > 0.006
            self.after_edit("貼到旁邊那句了，只能移到這裡。" if limited else "第 %d 句改成 %s，已存進 .lrc。" % (i + 1, clock(new)),
                            WARN if limited else OKC)
        else:
            it.state["lyrics"]["rows"] = old

    def store(self, rows, old):
        try:
            lrcfile.save(self.lrcs(), rows)
            return True
        except OSError as e:
            for p in self.lrcs():           # 兩份只存成一份時改回來，才不會不一樣
                try:
                    lrcfile.save([p], old)
                except OSError:
                    pass
            self.show_edit("存不進 .lrc，檔案可能被別的程式開著，或資料夾不能寫入。這次沒有改。（%s）" % e, WARN)
            return False

    def after_edit(self, text, color=OKC):
        self.sel.rev += 1
        self.show_result()
        self.show_edit(text, color)
        if self.replay:
            self.after_cancel(self.replay)
        self.replay = self.after(350, self.hear)        # 連按幾下時，等停手再重唱

    def undo_edit(self):
        it = self.sel
        if it and self.rows_now() and it.undo and not (self.proc and self.cur is it):
            if self.store(it.undo[-1], self.rows_now()):
                it.state["lyrics"]["rows"] = it.undo.pop()
                self.after_edit("復原了上一個改動，也存回 .lrc 了。")

    def restore(self):
        """整首回到程式原本對的時間。"""
        it, rows = self.sel, self.rows_now()
        orig = lrcfile.original(self.lrcs()) if rows else None
        if not orig:
            return
        if not messagebox.askyesno("還原成原本的", "整首歌詞會回到程式原本對的時間，你調過的都會取消。要還原嗎？"):
            return
        try:
            lrcfile.restore(self.lrcs())
        except OSError as e:
            self.show_edit("還原不了，檔案可能被別的程式開著。（%s）" % e, WARN)
            return
        # 剛做好的歌還記得哪幾句沒把握、沒唱到；開舊歌時就照檔案
        first = it.first
        it.state["lyrics"]["rows"] = first if first and lrcfile.texts(first) == lrcfile.texts(orig) else orig
        it.first = None
        it.undo, it.line = [], it.line if it.line is not None and it.line < len(self.rows_now()) else None
        it.rev += 1
        self.show_result()
        self.show_edit("已經還原成程式原本對的時間。", OKC)

    # ---------- 歌詞 ----------

    def fill(self, rows):
        b = self.box
        b.configure(state="normal")
        b.delete("1.0", "end")
        b.tag_config("t", foreground=self.tone(MUTED))
        b.tag_config("warn", foreground=self.tone(WARN))
        b.tag_config("mine", foreground=self.tone(OKC))
        b.tag_config("pick", background=self.tone(SOFT))
        b.tag_config("now", background=self.tone(ACCENT), foreground="#FFFFFF")
        for t, text, sure in rows:
            tag = {True: "t", False: "warn"}.get(sure, "mine")
            b.insert("end", (clock(t) if t is not None else "沒唱到　") + "　", tag)
            b.insert("end", text + "\n", "warn" if tag == "warn" else None)
        b.configure(state="disabled")

    def show_result(self):
        """右邊顯示選到的那首歌。"""
        it = self.sel
        s = it.state if it else None
        ok = bool(s and it.status == "done")
        if self.loaded and self.loaded is not it:
            self.unload()
        for b in (self.b_again, self.b_own):
            b.configure(state="normal" if ok and not self.proc and not it.old else "disabled")
        self.b_play.configure(state="normal" if ok else "disabled")
        self.show_edit()
        self.names = ["%d. %s" % (i + 1, c["label"]) for i, c in enumerate(s.get("candidates", []))] if ok else []
        self.pick_lyr.configure(values=self.names or ["沒有其他歌詞"],
                                state="normal" if self.names and not self.proc else "disabled")
        self.pick_lyr.set("換另一份歌詞")
        self.l_song.configure(text=it.name if it else "歌詞")
        if not ok:
            text = {None: "做好後，對好時間的歌詞會出現在這裡。", "wait": "排隊中。", "run": "處理中…"}.get(
                it.status if it else None, it.note if it else "")
            self.l_lyr.configure(text=text, text_color=WARN if it and it.status in ("fail", "stop") else MUTED)
            self.fill([])
            self.shown = None
            return
        ly = s["lyrics"]
        if self.shown != (it, it.rev):      # 只在歌詞真的變了才重畫，播放中不會閃
            top = self.box.yview()[0] if self.shown and self.shown[0] is it else 0
            self.fill(ly["rows"])
            self.box.yview_moveto(top)
            self.shown, self.now = (it, it.rev), None
            self.mark()
        unsure = sum(1 for r in ly["rows"] if r[2] is False)
        color = MUTED
        if ly["status"] == "ok":
            text = ("歌詞檔：%s" if it.old else "歌詞來源：%s") % ly["source"]
            if unsure:
                text += "\n橘色的 %d 句時間比較沒把握，點一下就能聽。" % unsure
        elif ly["status"] == "check":
            text = "歌詞來源：%s\n聽不出歌詞與歌聲的對應，時間是用網路上的時間推算的，請聽一下再用。" % ly["source"]
            color = WARN
        else:
            text = ly.get("reason", "") + ("" if it.old else "\n兩個 mp3 已經存好。可以按「重新找歌詞」或「自己貼歌詞」。")
            color = WARN
        if self.proc and not it.old:
            text += "\n清單做完或停止後，才能換歌詞。"
        self.l_lyr.configure(text=text, text_color=color)
        i = ly.get("index", -1)
        if 0 <= i < len(self.names):
            self.pick_lyr.set(self.names[i])

    def choose(self, name):
        if name in self.names and not self.proc:
            self.launch(self.sel, "lyrics", choice=self.names.index(name))

    def search_again(self):
        it = self.sel
        d = Dialog(self, "重新找歌詞", "確認歌名和歌手，會重新上網找。", [
            ("歌名", it.state.get("title", "")), ("歌手", it.state.get("artist", ""))])
        if d.result and d.result[0].strip() and not self.proc:
            self.launch(it, "lyrics", research=True, title=d.result[0].strip(), artist=d.result[1].strip())

    def own_lyrics(self):
        it = self.sel
        d = Dialog(self, "自己貼歌詞", "一行一句，照唱的順序貼上。重複唱的副歌也要重複貼。", None)
        if d.result and d.result.strip() and not self.proc:
            self.launch(it, "lyrics", lyrics_text=d.result)


def clock(t):
    return lrcfile.stamp(t)[1:-1]


def awake(on):
    """處理清單時不讓電腦自己睡著（螢幕還是會關）。"""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if on else 0x80000000)
        except Exception:
            pass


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
