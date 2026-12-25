"""整條流程：下載 → 找歌詞 → 去人聲 → 對時間 → 輸出。"""
import json
import os
import time
import wave

import numpy as np

from . import align, lrcfile, lyrics
from .paths import UserError, run, safe_name, tool

SR = 44100
VOCAL_TAG = "(有人聲)"


def read_wav(path):
    with wave.open(path, "rb") as w:
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        return (raw.reshape(-1, w.getnchannels()).T.astype(np.float32) / 32768.0)


def write_wav(path, x):
    data = (np.clip(x, -1.0, 32767 / 32768.0) * 32768.0).round().astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(x.shape[0]), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes(data.T.tobytes())


def to_wav(src, dst):
    run([tool("ffmpeg"), "-y", "-loglevel", "error", "-i", src, "-vn", "-ac", "2", "-ar", str(SR),
         "-c:a", "pcm_s16le", dst])


def mono16k(path):
    import subprocess
    from .paths import NO_WINDOW
    p = subprocess.run([tool("ffmpeg"), "-loglevel", "error", "-i", path, "-ac", "1", "-ar", "16000", "-f", "f32le",
                        "-"], stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, check=True, **NO_WINDOW)
    return np.frombuffer(p.stdout, dtype="<f4")


def encode(src, dst, title, artist, fmt="mp3"):
    tmp = dst + ".tmp"
    codec = ["-c:a", "aac", "-b:a", "256k", "-f", "ipod"] if fmt == "m4a" else \
        ["-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3", "-f", "mp3"]
    cmd = [tool("ffmpeg"), "-y", "-loglevel", "error", "-i", src, "-map_metadata", "-1"]
    if title:
        cmd += ["-metadata", "title=" + title]
    if artist:
        cmd += ["-metadata", "artist=" + artist]
    run(cmd + codec + [tmp])
    os.replace(tmp, dst)


class Job:
    """一首歌。folder 裡留著中間檔，換歌詞重新對時間時不必再去一次人聲。"""

    def __init__(self, folder, emit):
        self.folder, self.emit = folder, emit
        with open(self.p("job.json"), encoding="utf-8") as f:
            self.o = json.load(f)
        self.state = {}
        if os.path.exists(self.p("state.json")):
            with open(self.p("state.json"), encoding="utf-8") as f:
                self.state = json.load(f)

    def p(self, name):
        return os.path.join(self.folder, name)

    def save(self):
        with open(self.p("state.json"), "w", encoding="utf-8") as f:
            json.dump(self.state, f, ensure_ascii=False)

    def stage(self, name, p=0.0, msg=""):
        self.emit({"stage": name, "p": round(float(p), 4), "msg": msg})

    def downloading(self, stage, what):
        last = [0.0]

        def cb(done, total):
            if time.time() - last[0] > 0.3 or done >= total:
                last[0] = time.time()
                self.stage(stage, 0, "第一次使用，下載%s：%d / %d MB" % (what, done // 1000000, total // 1000000))
        return cb

    # ---- 各步驟 ----

    def run(self):
        t0 = time.time()
        if self.o.get("mode") != "lyrics":
            self.fetch()
            self.find_lyrics()
            self.split()
            self.export_audio()
        elif not os.path.exists(self.p("vocals.wav")):
            raise UserError("這首歌的暫存檔已經清掉了，請重新按一次開始。")
        elif self.o.get("research"):
            self.state.update(title=self.o.get("title", ""), artist=self.o.get("artist", ""), search_failed=False)
            self.find_lyrics()
        if self.o.get("no_lyrics"):
            self.state["lyrics"] = {"status": "none", "rows": [], "source": "", "reason": ""}
        else:
            self.time_lyrics()
        self.state["seconds"] = round(time.time() - t0, 1)
        self.save()
        return self.state

    def fetch(self):
        src = self.o["source"].strip().strip('"')
        self.stage("download", 0, "")
        info = {}
        if os.path.isfile(src):
            media, video_title = src, os.path.splitext(os.path.basename(src))[0]
        else:
            from . import download
            if not download.is_url(src):
                raise UserError("請貼上完整的 YouTube 網址（https:// 開頭）。")
            media, info = download.fetch(src, self.folder, lambda x: self.stage("download", x * 0.9),
                                         lambda s: self.stage("download", 0, s))
            video_title = info.get("title") or "song"
        to_wav(media, self.p("song.wav"))
        if media != src:
            os.remove(media)
        with wave.open(self.p("song.wav")) as w:
            seconds = w.getnframes() / SR
        if seconds < 5:
            raise UserError("這個檔案太短了，不像一首歌。")
        if seconds > 20 * 60:
            raise UserError("這段影片有 %d 分鐘，看起來是合輯。請貼單曲的網址（20 分鐘以內）。" % (seconds // 60))
        title, artist = self.o.get("title", "").strip(), self.o.get("artist", "").strip()
        name = " - ".join(x for x in (artist, title) if x) if title else video_title
        if not title:
            title, guessed = lyrics.guess_song(video_title, info.get("uploader") or "", info.get("track") or "",
                                               info.get("artist") or "")
            artist = artist or guessed
        self.state = dict(video_title=video_title, uploader=info.get("uploader") or "", title=title, artist=artist,
                          duration=seconds, name=safe_name(name), files={}, candidates=[])
        self.emit({"song": {k: self.state[k] for k in ("title", "artist", "duration", "video_title")}})
        self.save()
        self.stage("download", 1)

    def find_lyrics(self):
        s = self.state
        self.stage("lyrics", 0)
        if self.o.get("lyrics_text") or self.o.get("no_lyrics"):
            return
        try:
            found = lyrics.search(s["title"], s["artist"], s["duration"], s["video_title"] + " " + s["uploader"],
                                  log=lambda m: self.emit({"log": m}))
        except OSError as e:
            self.emit({"log": str(e)})
            found, s["search_failed"] = [], True
        s["candidates"] = [dict(label=c.label(), source=c.source, title=c.title, artist=c.artist, lines=c.lines,
                                synced=c.synced, duration=c.duration, rank=c.rank, same=c.same) for c in found[:8]]
        self.save()
        self.stage("lyrics", 1, "找到 %d 份歌詞" % len(found) if found else "網路上沒找到歌詞")

    def split(self):
        from . import separate
        mix = read_wav(self.p("song.wav"))
        self.stage("separate", 0, "")

        def progress(x):
            self.stage("separate", x)
        start = time.time()
        waited, last = [0.0], [None]
        down = self.downloading("separate", "去人聲模型")

        def on_dl(d, t):                    # 下載模型的時間不算進速度
            now = time.time()
            if last[0] and now - last[0] < 10:
                waited[0] += now - last[0]
            last[0] = now
            down(d, t)
        gone, voc = separate.split(mix, self.o["level"], self.o.get("remove", "all"), progress, on_dl)
        self.state["speed"] = round((time.time() - start - waited[0]) / self.state["duration"], 3)
        self.state["device"] = separate.pick_device()
        write_wav(self.p("vocals.wav"), voc)
        write_wav(self.p("inst.wav"), mix - gone)
        for old in ("emissions.npy",):
            if os.path.exists(self.p(old)):
                os.remove(self.p(old))

    def inst_tag(self):
        from .separate import REMOVE
        return REMOVE[self.o.get("remove", "all")]["tag"]

    def target(self, tag, ext):
        return os.path.join(self.o["out"], "%s %s.%s" % (self.state["name"], tag, ext))

    def export_audio(self):
        self.stage("export", 0)
        os.makedirs(self.o["out"], exist_ok=True)
        s = self.state
        fmt = self.o.get("format", "mp3")
        a, b = self.target(VOCAL_TAG, fmt), self.target(self.inst_tag(), fmt)
        try:
            encode(self.p("song.wav"), a, s["title"], s["artist"], fmt)
            self.stage("export", 0.5)
            encode(self.p("inst.wav"), b, s["title"] + " (伴奏)", s["artist"], fmt)
        except PermissionError:
            raise UserError("寫不進輸出檔，可能正被播放器開著。請關掉播放器後再試。")
        os.remove(self.p("inst.wav"))
        os.remove(self.p("song.wav"))       # 換歌詞只需要 vocals.wav，一次排很多首時省空間
        s["files"].update(vocal=a, inst=b)
        self.emit({"files": s["files"]})
        self.save()
        self.stage("export", 1)

    def time_lyrics(self):
        s = self.state
        own = (self.o.get("lyrics_text") or "").strip()
        if own:
            rows = lyrics.parse_lrc(own)
            cands = [dict(label="自己貼的歌詞", source="自己貼的", lines=rows, rank=99, duration=0,
                          synced=bool(rows and rows[0][0] is not None))]
        elif self.o.get("choice") is not None:
            cands = [s["candidates"][int(self.o["choice"])]]
        else:
            cands = s["candidates"][:5]
        s["lyrics"] = {"status": "none", "rows": [], "source": ""}
        old = [p for p in (s["files"].pop(k, None) for k in ("lrc_vocal", "lrc_inst")) if p]
        if not cands or not cands[0]["lines"]:
            s["lyrics"]["reason"] = ("歌詞網站連不上，稍後可以按「重新找歌詞」。" if s.get("search_failed")
                                     else "網路上沒找到這首歌的歌詞。")
            for p in old:
                lrcfile.discard(p)
            self.stage("align", 1)
            return
        self.stage("align", 0)
        v16 = mono16k(self.p("vocals.wav"))
        if os.path.exists(self.p("emissions.npy")):
            logp = np.load(self.p("emissions.npy"))
        else:
            logp = align.emissions(v16, lambda x: self.stage("align", x * 0.85),
                                   self.downloading("align", "對時間模型"))
            np.save(self.p("emissions.npy"), logp)
        best = pick(logp, v16, cands, s["duration"], forced=bool(own) or self.o.get("choice") is not None,
                    progress=lambda x: self.stage("align", 0.85 + 0.15 * x))
        if best is None:
            s["lyrics"]["reason"] = "找到的歌詞和這首歌唱的內容對不起來，所以沒有輸出，以免給你錯的。"
            for p in old:
                lrcfile.discard(p)
            self.stage("align", 1)
            return
        c, times, status = best
        self.emit({"log": "選用 %s（%s）" % (c["label"], status)})
        texts = [t for _, t in c["lines"]]
        body = align.to_lrc(texts, times, s["title"], s["artist"])
        kept = False
        for key, tag in (("lrc_vocal", VOCAL_TAG), ("lrc_inst", self.inst_tag())):
            path = self.target(tag, "lrc")
            kept = lrcfile.replace(path, body) or kept
            s["files"][key] = path
        if kept:                            # 以前調過這首的時間：兩份都用你調的
            path = next(p for p in (s["files"]["lrc_vocal"], s["files"]["lrc_inst"]) if os.path.exists(p + lrcfile.BACKUP))
            mine = lrcfile.rows_of(path)
            for p in (s["files"]["lrc_vocal"], s["files"]["lrc_inst"]):
                if p != path:
                    lrcfile.save([p], mine)
            mine = iter([r[0] for r in mine])
            times = [(next(mine), 0, True) if t else None for t in times]
            self.emit({"log": "沿用你調過的時間"})
        s["lyrics"] = dict(status=status, source=c["label"],
                           index=next((i for i, x in enumerate(s["candidates"]) if x is c), -1),
                           rows=[[round(t[0], 2) if t else None, x, bool(t and t[2])] for x, t in zip(texts, times)])
        self.stage("align", 1)


def pick(logp, v16, cands, duration, forced=False, progress=lambda x: None):
    """從幾份歌詞裡挑出真正和歌聲吻合的一份。回傳 (候選, 時間, 狀態) 或 None。

    狀態 ok：歌聲與歌詞吻合；check：聽不出對應，時間是推算的，請使用者自己聽一下。
    """
    tried = []
    for i, c in enumerate(cands):
        r = align.align_text(logp, [t for _, t in c["lines"]])
        if r:
            c_online = [t for t, _ in c["lines"]] if c["synced"] else None
            tried.append((r.quality, r, c, c_online))
        progress((i + 1) / len(cands))
    tried.sort(key=lambda x: -x[0])
    for _, r, c, online in tried:
        if matches(r, online, c.get("same") or forced):
            if not online:
                r.spans = align.fill_gaps(logp, r)
            return c, align.fuse(r, online), "ok"
    for c in sorted(cands, key=lambda c: -c["rank"]):
        close = not c.get("duration") or abs(c["duration"] - duration) < 4
        if c["synced"] and (forced or (close and c.get("same"))):
            online = [t for t, _ in c["lines"]]
            d = align.shift_by_energy(v16, online, 6.0 if close and not forced else 45.0)[0]
            ends = online[1:] + [online[-1] + 5]
            return c, [(max(0.0, a + d), max(0.0, b + d), False) for a, b in zip(online, ends)], "check"
    if forced and tried:
        _, r, c, _ = tried[0]
        r.spans = align.fill_gaps(logp, r)
        return c, [t and (t[0], t[1], False) for t in align.fuse(r)], "check"
    return None


def matches(r, online=None, same=False):
    """歌詞是不是這首歌的。網路時間和實唱時間前後一致就算；不然看唸起來像不像，歌手不符時門檻更嚴。"""
    if online and align.agreement(r, online) > 0.45:
        return True
    return r.score > (align.WRONG_SAME_SONG if same else align.WRONG) and r.coverage > 0.5
