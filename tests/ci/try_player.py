"""CI only, on Windows with a (virtual) sound card: is the sound really rendered, does the reported position match what is
heard, and does the window play, follow and save? Records the sound card's own output (WASAPI loopback)."""
import os, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
os.environ["KTV_DATA"] = tempfile.mkdtemp()
import numpy as np
import soundcard as sc
from ktv import paths, player, pipeline
SR = player.SR
spk = sc.default_speaker()
print("speaker:", spk, flush=True)
mic = sc.get_microphone(spk.id, include_loopback=True)
rng = np.random.default_rng(1)


def noise(sec):                             # band-limited noise: every place in the song sounds different
    x = np.convolve(rng.normal(size=int(sec * SR)), np.ones(6) / 6, "same")
    return np.repeat((x / np.abs(x).max() * 20000).astype("<i2")[:, None], 2, 1)


a, b = noise(30), noise(30)
rec, stop = [], [False]


def record():
    with mic.recorder(samplerate=SR, channels=2, blocksize=441) as r:
        while not stop[0]:
            x = r.record(numframes=441)
            rec.append((time.perf_counter(), x[:, 0].copy()))


th = threading.Thread(target=record); th.start(); time.sleep(0.5)


def where(track, t0, t1):
    """Which place of the song was heard between t0 and t1 -> (song time at t1, correlation)."""
    got = [(t, x) for t, x in rec if t0 < t <= t1]
    x = np.concatenate([g[1] for g in got])[-SR // 5:]
    s = track[:, 0].astype(float)
    n = len(s) + len(x)
    c = np.fft.irfft(np.fft.rfft(s, n) * np.conj(np.fft.rfft(x, n)), n)[:len(s)]
    k = int(c.argmax())
    ref = s[k:k + len(x)]
    q = float(np.dot(ref, x) / (np.linalg.norm(ref) * np.linalg.norm(x) + 1e-9))
    return (k + len(x)) / SR + (t1 - got[-1][0]), q


p = player.Player()
p.load({"vocal": a, "inst": b}, "vocal")
bad, lag = [], []


def check(label, track, wait=0.7):
    time.sleep(wait)
    at, t = p.pos(), time.perf_counter()
    time.sleep(0.15)
    heard, q = where(track, t - 0.25, t)
    lag.append(at - heard)
    print("%-22s reported %.3f  heard %.3f  diff %+.0f ms  match %.2f" % (label, at, heard, 1000 * (at - heard), q), flush=True)
    if q < 0.9 or abs(at - heard) > 0.12:
        bad.append(label)


p.play(0); check("start", a)
p.play(12.345); check("jump to a line", a)
for i in range(5):
    p.play(3 + 4.1 * i); check("jump %d" % i, a, 0.4)
p.switch("inst"); check("other version", b)
p.switch("vocal"); check("back again", a)
p.pause(); at = p.pos(); time.sleep(0.4)
quiet = max(np.abs(x).max() for t, x in rec if t > time.perf_counter() - 0.15)
print("paused at %.3f, still %.3f, level %.4f" % (at, p.pos(), quiet)); assert p.pos() == at and quiet < 0.01
p.play(); check("continue", a)
p.play(8.0); time.sleep(6)
check("after 6 s", a, 0.1)
# a busy computer: every core taken by background work, at the priority our own worker uses
import subprocess
busy = [subprocess.Popen([sys.executable, "-c", "while True: pass"], creationflags=0x4000) for _ in range(os.cpu_count())]
p.play(2.0); time.sleep(4); check("busy computer", a, 0.1)
t1 = time.perf_counter(); x = np.concatenate([y for t, y in rec if t1 - 3.5 < t <= t1])
gaps = int((np.convolve(np.abs(x) < 1e-6, np.ones(200), "valid") >= 200).sum())
print("silent holes while busy (samples):", gaps)
for w in busy: w.kill()
p.unload()
# ---- the real window with a real mp3
from ktv import gui
d = tempfile.mkdtemp(prefix="歌 "); wav = os.path.join(d, "x.wav")
for tag, tr in (("(有人聲)", a), ("(無人聲)", b)):
    pipeline.write_wav(wav, tr.T.astype(np.float32) / 32768)
    pipeline.encode(wav, os.path.join(d, "測試 - 歌 %s.mp3" % tag), "歌", "測試")
    open(os.path.join(d, "測試 - 歌 %s.lrc" % tag), "w", encoding="utf-8").write("[ti:歌]\n" + "".join("[00:%05.2f]第 %d 句\n" % (2 + 3 * i, i + 1) for i in range(9)))
x = player.decode(os.path.join(d, "測試 - 歌 (有人聲).mp3"))
print("mp3 decoded: %d samples, song %d" % (len(x), len(a)))
k = np.dot(x[SR:2 * SR, 0].astype(float), a[SR:2 * SR, 0]) / (np.linalg.norm(x[SR:2 * SR, 0].astype(float)) * np.linalg.norm(a[SR:2 * SR, 0].astype(float)))
print("mp3 lines up with the song, match %.3f" % k); assert k > 0.95
app = gui.App()


def pump(sec):
    t = time.time()
    while time.time() - t < sec:
        app.update(); time.sleep(0.005)


pump(1); app.add_old([os.path.join(d, "測試 - 歌 (無人聲).mp3")])
p = app.player
app.choose_line(3)
t = time.time()
while not p.playing and time.time() - t < 10: pump(0.02)
print("reading the song took %.1f s" % (time.time() - t))
seen = []
last = app.now
t = time.time()
while time.time() - t < 8:
    pump(0.02)
    if app.now != last:
        last = app.now; seen.append((last, round(p.pos() - app.rows_now()[last][0], 3)))
print("lines lit up, seconds after their time:", seen); assert len(seen) >= 2 and all(0 <= s <= 0.15 for _, s in seen[1:])
at, t = p.pos(), time.perf_counter(); pump(0.15); heard, q = where(a, t - 0.25, t)
print("window: reported %.3f heard %.3f match %.2f" % (at, heard, q))
if q < 0.9 or abs(at - heard) > 0.12: bad.append("window")
app.choose_line(5); pump(0.5); app.nudge(-0.1); pump(1.0)
for tag in ("(有人聲)", "(無人聲)"):
    s = open(os.path.join(d, "測試 - 歌 %s.lrc" % tag), encoding="utf-8").read()
    assert "[00:16.90]第 6 句" in s, s
    assert "[00:17.00]第 6 句" in open(os.path.join(d, "測試 - 歌 %s.lrc.原本" % tag), encoding="utf-8").read()
at, t = p.pos(), time.perf_counter(); pump(0.15); heard, q = where(a, t - 0.25, t)
print("replayed after the change: reported %.3f heard %.3f match %.2f" % (at, heard, q)); assert 15.9 < at < 17.5
app.pick_track("伴奏"); pump(0.6)
at, t = p.pos(), time.perf_counter(); pump(0.15); heard, q = where(b, t - 0.25, t)
print("instrumental: reported %.3f heard %.3f match %.2f" % (at, heard, q))
if q < 0.9: bad.append("window instrumental")
try:
    from PIL import ImageGrab
    app.geometry("1020x740+0+0"); pump(0.8); ImageGrab.grab().save("window-player.png")
except Exception as e:
    print("no picture", e)
app.quit_app(); stop[0] = True; th.join()
print("position error: worst %.0f ms" % (1000 * max(map(abs, lag))))
assert not bad, bad
print("player ok")
