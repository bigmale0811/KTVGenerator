"""CI only: take the version people have now, and let its own update button code fetch the new one."""
import functools, http.server, json, os, shutil, subprocess, sys, threading, time, zipfile
top, new_zip, parts, sound = sys.argv[1:5]  # folder with the old program; new package; its parts ("live" = the real release page)
exe = os.path.join(top, "KTVGenerator.exe")
env = dict(os.environ, KTV_DATA=os.path.abspath("updata"), PATH=r"C:\Windows\system32;C:\Windows")
for k in ("PYTHONUTF8", "PYTHONHASHSEED"):
    env.pop(k, None)
os.makedirs(env["KTV_DATA"], exist_ok=True)


def run(arg):
    t = time.time()
    p = subprocess.run([exe, arg, os.path.abspath("out.json")], env=env, timeout=900)
    r = json.load(open("out.json", encoding="utf-8"))
    print(arg, "exit", p.returncode, "%.1f s" % (time.time() - t), r, flush=True)
    return r


want = json.loads(zipfile.ZipFile(new_zip).read("KTVGenerator/manifest.json"))["version"]
old = run("--selftest")["version"]
print("from", old, "to", want)
if old == want:
    print("nothing to update"); sys.exit()
if parts != "live":
    open(os.path.join(parts, "manifest.json"), "wb").write(zipfile.ZipFile(new_zip).read("KTVGenerator/manifest.json"))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=parts))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env["KTV_UPDATE_URL"] = "http://127.0.0.1:%d/manifest.json" % srv.server_port
r = run("--update")
assert r.get("updated") and r["version"] == want, r
print("downloaded %.2f MB: %s" % (r["bytes"] / 1e6, r["parts"]))
s = run("--selftest")
assert s["version"] == want and "error" not in s
print("sound in the packaged program:", s["sound"])
assert sound != "sound" or s["sound"] == "ok"
w = subprocess.Popen([exe], env=env); time.sleep(12)
print("window open:", w.poll() is None); assert w.poll() is None
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"])
from PIL import ImageGrab
ImageGrab.grab().save("window-upgraded.png")
subprocess.run(["taskkill", "/T", "/F", "/PID", str(w.pid)])
print("upgrade ok")
