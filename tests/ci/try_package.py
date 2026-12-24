"""CI only: drive the packaged exe like the window does, with no Python/Node/ffmpeg on PATH. Uses Creative Commons songs."""
import json, os, subprocess, sys, time, urllib.parse, urllib.request
app, level = sys.argv[1], sys.argv[2]
exe = os.path.join(app, "KTVGenerator.exe")
data = os.path.abspath("ktvdata")
env = dict(os.environ, KTV_DATA=data, PATH=r"C:\Windows\system32;C:\Windows")
for k in ("PYTHONUTF8", "PYTHONPATH", "PYTHONHOME"):
    env.pop(k, None)
HF = "https://huggingface.co/datasets/jamendolyrics/jamendolyrics/resolve/main/"
rows = [json.loads(x) for x in urllib.request.urlopen(HF + "metadata.jsonl").read().decode("utf-8").splitlines() if x.strip()]
song = [r for r in rows if r["language"] == "en"][{"fast": 1, "standard": 2, "fine": 3}[level]]
truth = song["lines"] if not isinstance(song["lines"], str) else json.loads(song["lines"])
probe = os.path.join(app, "tools", "ffprobe.exe")


def job(name, **o):
    d = os.path.abspath(name)
    os.makedirs(d, exist_ok=True)
    base = dict(mode="full", level=level, out=os.path.abspath("輸出 out"), title="", artist="")
    if os.path.exists(d + "/job.json"):
        base = json.load(open(d + "/job.json", encoding="utf-8"))
        for k in ("lyrics_text", "choice", "research"):
            base.pop(k, None)
    base.update(o)
    json.dump(base, open(d + "/job.json", "w", encoding="utf-8"))
    open(d + "/events.jsonl", "w").close()
    t = time.time()
    p = subprocess.run([exe, "--worker", d], env=env, cwd=d, timeout=3000)
    ev = [json.loads(x) for x in open(d + "/events.jsonl", encoding="utf-8")]
    msgs = []
    for e in ev:
        if e.get("msg") and (not msgs or msgs[-1][:12] != e["msg"][:12]):
            msgs.append(e["msg"])
    print("##", name, "exit", p.returncode, "%.0f s" % (time.time() - t), msgs, [e["log"] for e in ev if "log" in e])
    if "done" not in ev[-1]:
        print(ev[-1]); print(open(d + "/log.txt", encoding="utf-8").read()[-3000:])
        sys.exit(1)
    return ev[-1]["done"]


subprocess.run([exe, "--selftest", os.path.abspath("self.json")], env=env, timeout=120)
st = json.load(open("self.json", encoding="utf-8"))
print("dictionaries:", st)
assert st["zh"] == ["ni", "hao"] and "".join(st["ja"]).startswith("kyowa") and st["yue"] and st["nan"] and st["cc"] == "聽見"
# 1. from a web address through the bundled yt-dlp (a direct file link: YouTube turns cloud machines away)
s = job("一號", source=HF + urllib.parse.quote(song["file_name"]), title=song["title"], artist=song["artist"])
print("dur %.0f speed %.2f candidates %d lyrics=%s %s" % (s["duration"], s["speed"], len(s["candidates"]), s["lyrics"]["status"], s["lyrics"].get("reason") or s["lyrics"]["source"]))
for k, p in s["files"].items():
    print("  ", k, os.path.basename(p), os.path.getsize(p))
info = {}
for k in ("vocal", "inst"):
    j = json.loads(subprocess.run([probe, "-v", "error", "-show_format", "-show_streams", "-of", "json", s["files"][k]], capture_output=True).stdout)
    info[k] = float(j["format"]["duration"])
    print("  ", k, j["streams"][0]["codec_name"], j["format"]["bit_rate"], j["format"]["duration"], j["format"].get("tags"))
assert abs(info["vocal"] - info["inst"]) < 0.05 and abs(info["vocal"] - s["duration"]) < 0.2
# 2. the "paste my own lyrics" button, re-using the separated voice
s = job("一號", mode="lyrics", lyrics_text="\n".join(l["text"] for l in truth))
print("own lyrics:", s["lyrics"]["status"], len(s["lyrics"]["rows"]), "lines, unsure", sum(not r[2] for r in s["lyrics"]["rows"]))
err = sorted(abs(r[0] - float(t["start"])) for r, t in zip(s["lyrics"]["rows"], truth) if r[0] is not None)
print("line start error: median %.2f s, within 0.3 s %.0f%%, within 1 s %.0f%%, n=%d" % (err[len(err) // 2], 100 * sum(e < .3 for e in err) / len(err), 100 * sum(e < 1 for e in err) / len(err), len(err)))
assert s["lyrics"]["status"] == "ok" and err[len(err) // 2] < 0.3
a, b = (open(s["files"][k], encoding="utf-8").read() for k in ("lrc_vocal", "lrc_inst"))
assert a == b and a.count("\n") >= 0.8 * len(truth)
# 2b. the other choices of what to remove
for mode in {"fast": ["male"], "standard": ["lead"], "fine": ["female"]}[level]:
    m = job("去" + mode, source=s["files"]["vocal"], remove=mode, title=song["title"], artist=song["artist"])
    print("   %s speed %.2f lyrics=%s %s" % (mode, m["speed"], m["lyrics"]["status"], os.path.basename(m["files"]["inst"])))
    assert m["files"]["inst"] != s["files"]["inst"] and os.path.getsize(m["files"]["inst"]) > 500000
# 3. unreadable address gives a plain message
d = os.path.abspath("bad"); os.makedirs(d)
json.dump(dict(mode="full", level=level, out=d, source="https://example.com/nothing", title="", artist=""), open(d + "/job.json", "w"))
subprocess.run([exe, "--worker", d], env=env, cwd=d)
print("bad link ->", open(d + "/events.jsonl", encoding="utf-8").read().splitlines()[-1][:300])
# 4. the window itself
if level == "fast":
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"])
    from PIL import ImageGrab
    w = subprocess.Popen([exe], env=env)
    time.sleep(12)
    ImageGrab.grab().save("window.png")
    print("window still open:", w.poll() is None)
    assert w.poll() is None
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(w.pid)])
