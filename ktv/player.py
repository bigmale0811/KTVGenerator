"""播放 mp3 並精準回報唱到哪裡，用來對歌詞。

整首先用 ffmpeg 解成 PCM，再一小段一小段交給 Windows 內建的 waveOut，所以不必多附播放元件；
位置用音效裝置實際播出的取樣數算，跳到哪一句也都準。兩個版本（有人聲、伴奏）等長，可以在同一個位置切換。
"""
import ctypes
import os
import subprocess
import threading
import time

from .paths import NO_WINDOW, UserError, tool

SR = 44100
CHUNK = SR // 25                            # 一段 40 毫秒
QUEUE = 5                                   # 先排好 5 段，電腦忙時也不會斷


def decode(path):
    """整首解成 (n, 2) 的 int16。"""
    import numpy as np
    if not os.path.isfile(path):
        raise UserError("找不到 %s，可能已經移走或改名了。" % os.path.basename(path))
    p = subprocess.run([tool("ffmpeg"), "-loglevel", "error", "-i", path, "-vn", "-ac", "2", "-ar", str(SR), "-f", "s16le",
                        "-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **NO_WINDOW)
    if p.returncode or len(p.stdout) < 4:
        raise UserError("%s 沒辦法播放，檔案可能壞了。" % os.path.basename(path))
    return np.frombuffer(p.stdout, dtype="<i2").reshape(-1, 2)


class WaveOut:
    """Windows 的 waveOut。只會被 Player 在鎖裡面呼叫。"""

    class Format(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("tag", ctypes.c_uint16), ("channels", ctypes.c_uint16), ("rate", ctypes.c_uint32),
                    ("bytes_per_sec", ctypes.c_uint32), ("block", ctypes.c_uint16), ("bits", ctypes.c_uint16),
                    ("extra", ctypes.c_uint16)]

    class Header(ctypes.Structure):
        _fields_ = [("data", ctypes.c_void_p), ("length", ctypes.c_uint32), ("recorded", ctypes.c_uint32),
                    ("user", ctypes.c_size_t), ("flags", ctypes.c_uint32), ("loops", ctypes.c_uint32),
                    ("next", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]

    class Time(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("type", ctypes.c_uint32), ("value", ctypes.c_uint32), ("pad", ctypes.c_uint32)]

    DONE = 1

    def __init__(self):
        self.mm = ctypes.WinDLL("winmm")
        for name in ("waveOutPrepareHeader", "waveOutUnprepareHeader", "waveOutWrite", "waveOutGetPosition"):
            getattr(self.mm, name).argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        for name in ("waveOutReset", "waveOutClose"):
            getattr(self.mm, name).argtypes = [ctypes.c_void_p]
        self.mm.waveOutOpen.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_size_t,
                                        ctypes.c_size_t, ctypes.c_uint32]
        self.h, self.queue = None, []

    def open(self):
        fmt = self.Format(1, 2, SR, SR * 4, 4, 16, 0)
        h = ctypes.c_void_p()
        code = self.mm.waveOutOpen(ctypes.byref(h), 0xFFFFFFFF, ctypes.byref(fmt), 0, 0, 0)     # 0xFFFFFFFF：預設裝置
        if code:
            raise UserError("找不到可以播放聲音的裝置。請接上喇叭或耳機，確認 Windows 的音效輸出後再按一次播放。（%d）" % code)
        self.h = h

    def _check(self, code):
        if code:
            raise UserError("聲音播到一半中斷了，喇叭或耳機可能被拔掉了。請再按一次播放。（%d）" % code)

    def room(self):
        """還能再排幾段。"""
        while self.queue and self.queue[0][0].flags & self.DONE:
            self.mm.waveOutUnprepareHeader(self.h, ctypes.byref(self.queue.pop(0)[0]), ctypes.sizeof(self.Header))
        return QUEUE - len(self.queue)

    def write(self, data):
        buf = ctypes.create_string_buffer(data, len(data))
        head = self.Header(ctypes.cast(buf, ctypes.c_void_p), len(data))
        self._check(self.mm.waveOutPrepareHeader(self.h, ctypes.byref(head), ctypes.sizeof(head)))
        self.queue.append((head, buf))      # 播完之前記憶體不能放掉
        self._check(self.mm.waveOutWrite(self.h, ctypes.byref(head), ctypes.sizeof(head)))

    def played(self):
        """從上次 reset 到現在實際播了幾個取樣。"""
        t = self.Time(2)                    # 以取樣數回報；有的裝置只肯給毫秒或位元組
        self._check(self.mm.waveOutGetPosition(self.h, ctypes.byref(t), ctypes.sizeof(t)))
        return {2: t.value, 1: t.value * SR // 1000, 4: t.value // 4}.get(t.type, 0)

    def reset(self):
        self.mm.waveOutReset(self.h)
        self.room()

    def close(self):
        if self.h:
            self.reset()
            self.mm.waveOutClose(self.h)
            self.h, self.queue = None, []


class Player:
    def __init__(self, out=None):
        self.make = out or (WaveOut if os.name == "nt" else None)
        self.out, self.tracks, self.track = None, {}, None
        self.lock = threading.RLock()
        self.playing, self.error = False, ""
        self.base = self.next = self.size = 0   # base：這次從哪裡開始播；next：下一段要送的位置

    def load(self, tracks, track):
        """tracks: {名稱: decode() 的結果}。"""
        self.unload()
        with self.lock:
            self.tracks, self.track = tracks, track
            self.size = max(len(x) for x in tracks.values())

    def unload(self):
        self.pause()
        with self.lock:
            self.tracks, self.track = {}, None
            self.base = self.next = self.size = 0

    @property
    def length(self):
        return self.size / SR

    def pos(self):
        with self.lock:
            if self.playing:
                try:
                    return min(self.base + self.out.played(), self.next) / SR
                except UserError as e:
                    self._fail(e)
            return self.base / SR

    def play(self, at=None):
        """從 at 秒（沒給就是現在的位置）開始播。"""
        with self.lock:
            if not self.tracks:
                return
            at = self.pos() if at is None else at
            at = int(min(max(0.0, at) * SR, self.size))
            if at >= self.size - SR // 10:
                at = 0                      # 已經到底，從頭來
            if self.playing:
                self.out.reset()
            else:
                if self.make is None:
                    raise UserError("播放功能只支援 Windows。")
                self.out = self.make()
                try:
                    self.out.open()         # 每次重新開啟，才會用到剛接上的耳機
                except UserError:
                    self.out = None
                    raise
            self.error, self.base, self.next = "", at, at
            if not self.playing:
                self.playing = True
                self._feed()
                threading.Thread(target=self._run, args=(self.out,), daemon=True).start()
            else:
                self._feed()

    def pause(self):
        with self.lock:
            if self.playing:
                self.base = int(self.pos() * SR)
                self._stop()

    def seek(self, at):
        with self.lock:
            if self.playing:
                self.play(at)
            else:
                self.base = int(min(max(0.0, at) * SR, self.size))

    def switch(self, track):
        """在同一個位置換成另一個版本。"""
        with self.lock:
            if track in self.tracks and track != self.track:
                at = self.pos()
                self.track = track
                self.seek(at)

    def _stop(self):
        if self.out:
            self.out.close()
        self.out, self.playing = None, False

    def _fail(self, e):
        self.error, self.base = str(e), min(self.next, self.size)
        self._stop()

    def _feed(self):
        import numpy as np
        x = self.tracks[self.track]
        for _ in range(self.out.room()):
            if self.next >= self.size:
                return
            part = x[self.next:self.next + CHUNK]
            if len(part) < CHUNK:           # 兩個版本差幾個取樣時補靜音
                part = np.concatenate([part, np.zeros((min(CHUNK, self.size - self.next) - len(part), 2), "<i2")])
            if self.next == self.base:      # 從歌的中間開始，頭 5 毫秒慢慢變大聲才不會啪一聲
                part = part.copy()
                k = min(len(part), SR // 200)
                part[:k] = part[:k] * np.linspace(0, 1, k)[:, None]
            self.next += len(part)
            self.out.write(part.tobytes())

    def _run(self, out):
        while True:
            with self.lock:
                if self.out is not out:
                    return
                try:
                    self._feed()
                    if self.next >= self.size and out.room() >= QUEUE:  # 播完了
                        self.base = self.size
                        self._stop()
                        return
                except UserError as e:
                    self._fail(e)
                    return
            time.sleep(0.01)


class Silent:
    """沒有聲音、照時鐘走的假裝置，給測試用。"""

    def open(self):
        self.reset()

    def reset(self):
        self.t, self.sent, self.log = time.perf_counter(), 0, []

    def played(self):
        return min(self.sent, int((time.perf_counter() - self.t) * SR))

    def room(self):
        return QUEUE - -(-(self.sent - self.played()) // CHUNK)

    def write(self, data):
        self.sent += len(data) // 4
        self.log.append(data)

    def close(self):
        pass
