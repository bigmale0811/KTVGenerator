"""用 yt-dlp 抓音訊。yt-dlp.exe 可以自己更新，YouTube 改版時不必重裝整個程式。"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading

from .paths import FROZEN, NO_WINDOW, TOOL_DIR, UserError, bundled, tool


def is_url(s):
    return bool(re.match(r"^(https?://|ytsearch1:)", s.strip(), re.I))


def _ytdlp():
    """回傳 (指令, 能不能自我更新)。附的 yt-dlp.exe 先複製到可寫入的資料夾，更新才不會被權限擋下。"""
    src = bundled("yt-dlp")
    if src:
        os.makedirs(TOOL_DIR, exist_ok=True)
        dst = os.path.join(TOOL_DIR, os.path.basename(src))
        mark = os.path.join(TOOL_DIR, "yt-dlp.from")
        stamp = "%d" % os.path.getsize(src)
        old = open(mark).read() if os.path.exists(mark) else ""
        if not os.path.isfile(dst) or old != stamp:
            shutil.copy2(src, dst)
            with open(mark, "w") as f:
                f.write(stamp)
        return [dst], True
    if not FROZEN:
        try:
            import yt_dlp  # noqa: F401
            return [sys.executable, "-m", "yt_dlp"], False
        except ImportError:
            pass
    return [tool("yt-dlp")], False


def _js_args():
    deno = bundled("deno") or shutil.which("deno")
    args = ["--js-runtimes", "deno:" + deno] if deno else []
    if shutil.which("node"):
        args += ["--js-runtimes", "node"]
    return args


def _call(cmd, progress):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                         env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"), **NO_WINDOW)
    err = []
    th = threading.Thread(target=lambda: err.extend(p.stderr.read().decode("utf-8", "replace").splitlines()))
    th.start()
    for raw in p.stdout:
        m = re.search(r"@@\s*([\d.]+)%", raw.decode("utf-8", "replace"))
        if m:
            progress(float(m.group(1)) / 100)
    p.wait()
    th.join()
    return p.returncode, [e for e in err if e.strip()]


def fetch(url, folder, progress=lambda x: None, note=lambda s: None):
    """下載最佳音軌。回傳 (檔案路徑, 影片資訊 dict)。"""
    base, updatable = _ytdlp()
    cmd = base + ["--ignore-config", "--no-playlist", "--newline", "--progress",
                  "--progress-template", "download:@@%(progress._percent_str)s",
                  "--write-info-json", "--ffmpeg-location", tool("ffmpeg"), "-f", "ba/b",
                  "-o", os.path.join(folder, "src.%(ext)s")] + _js_args() + ["--", url.strip()]
    code, err = _call(cmd, progress)
    if code and updatable:
        note("下載失敗，正在更新下載工具後再試一次…")
        _call(base + ["-U"], lambda x: None)
        code, err = _call(cmd, progress)
    found = [f for f in glob.glob(os.path.join(folder, "src.*")) if not f.endswith((".json", ".part", ".ytdl"))]
    if code or not found:
        raise UserError(_explain("\n".join(err)))
    info = {}
    try:
        with open(os.path.join(folder, "src.info.json"), encoding="utf-8") as f:
            info = json.load(f)
    except (OSError, ValueError):
        pass
    return found[0], info


def _explain(err):
    low = err.lower()
    last = (err.strip().splitlines() or ["沒有更多訊息"])[-1][:300]
    if "private video" in low:
        why = "這是私人影片，沒辦法下載。"
    elif "not a bot" in low or "sign in to confirm" in low:
        why = "YouTube 要求登入驗證，暫時不給下載。過一陣子再試，或改用「選檔案」。"
    elif "unavailable" in low or "removed" in low:
        why = "這部影片看不到或已經下架，請確認網址。"
    elif "is not a valid url" in low or "unsupported url" in low:
        why = "網址看不懂，請貼完整的 YouTube 影片網址。"
    elif "getaddrinfo" in low or "resolve" in low or "timed out" in low or "unreachable" in low:
        why = "連不上網路，請確認網路後再試。"
    else:
        why = "影片下載失敗。"
    return "%s\n（原始訊息：%s）" % (why, last)
