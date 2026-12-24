"""CI only: make a pretend newer version of the packaged program, serve it locally, and let the packaged exe update itself."""
import functools, glob, http.server, json, os, shutil, subprocess, sys, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "packaging"))
import make_update
app = sys.argv[1]
win = os.name == "nt"
exe = os.path.join(app, "KTVGenerator" + (".exe" if win else ""))
work = os.path.abspath("up")
new, web, data = (os.path.join(work, n) for n in ("new", "web", "data"))
env = dict(os.environ, KTV_DATA=data)
if win:
    env["PATH"] = r"C:\Windows\system32;C:\Windows"
for k in ("PYTHONUTF8", "PYTHONPATH", "PYTHONHOME", "PYTHONHASHSEED"):
    env.pop(k, None)


def run(arg):
    t = time.time()
    p = subprocess.run([exe, arg, os.path.join(work, "out.json")], env=env, timeout=600)
    r = json.load(open(os.path.join(work, "out.json"), encoding="utf-8"))
    print(arg, "exit", p.returncode, "%.1f s" % (time.time() - t), r, flush=True)
    return r


def sums(top):
    return {k: v[1] for p in json.load(open(os.path.join(top, "manifest.json"), encoding="utf-8"))["parts"] for k, v in p["files"].items()}


os.makedirs(data, exist_ok=True)
settings = os.path.join(data, "settings.json")
open(settings, "w").write('{"level": "fast"}')
v1 = run("--selftest")["version"]
# only our own code changed: the usual kind of update
shutil.copytree(app, new)
init = os.path.join(new, "_internal", "app", "ktv", "__init__.py")
text = open(init, encoding="utf-8").read()
notes = os.path.join(work, "notes"); open(notes, "w").write("x")


def publish(version):
    open(init, "w", encoding="utf-8").write(text.replace(v1, version))
    shutil.rmtree(web, ignore_errors=True)
    make_update.main(new, web, notes)
    shutil.copy(os.path.join(new, "manifest.json"), web)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


publish("9.0.0")
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=web))
threading.Thread(target=srv.serve_forever, daemon=True).start()
env["KTV_UPDATE_URL"] = "http://127.0.0.1:%d/manifest.json" % srv.server_port
r = run("--update")
assert r["updated"] and [p.split("-")[0] for p in r["parts"]] == ["app"], r
print("small update: %.2f MB" % (r["bytes"] / 1e6))
assert run("--selftest")["version"] == "9.0.0" and not run("--update")["updated"]
# exe and libraries changed too, one file gone, while a window of the same program is open
open(os.path.join(new, os.path.basename(exe)), "ab").write(b"\0" * 64)
for n in glob.glob(os.path.join(new, "_internal", "python312.dll")) + glob.glob(os.path.join(new, "_internal", "torch", "lib", "c10.dll")):
    open(n, "ab").write(b"\0" * 16)
gone = os.path.join("_internal", "app", "ktv", "romanize.py")
os.rename(os.path.join(new, gone), os.path.join(new, "_internal", "app", "ktv", "zz.py"))
publish("9.1.0")
if win:
    w = subprocess.Popen([exe], env=dict(env, KTV_UPDATE_URL="http://127.0.0.1:9/none"))
    time.sleep(10)
    assert w.poll() is None
r = run("--update")
assert r["updated"], r
print("big update: %.1f MB" % (r["bytes"] / 1e6), r["parts"])
assert sums(app) == sums(new) and not os.path.exists(os.path.join(app, gone))
import hashlib
for rel, sha in sums(app).items():
    assert hashlib.sha256(open(os.path.join(app, rel), "rb").read()).hexdigest() == sha, rel
os.rename(os.path.join(new, "_internal", "app", "ktv", "zz.py"), os.path.join(new, gone))
if win:
    print("old window still open:", w.poll() is None)
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(w.pid)])
publish("9.2.0")
r = run("--update")                         # the updated exe can update again
assert r["updated"] and run("--selftest")["version"] == "9.2.0"
if win:
    w = subprocess.Popen([exe], env=env)
    time.sleep(12)
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"])
    from PIL import ImageGrab
    ImageGrab.grab().save("window-updated.png")
    print("window open:", w.poll() is None, "old files cleaned:", not os.path.exists(os.path.join(app, "_update")))
    assert w.poll() is None and not os.path.exists(os.path.join(app, "_update"))
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(w.pid)])
assert open(settings).read() == '{"level": "fast"}'
print("update ok")
