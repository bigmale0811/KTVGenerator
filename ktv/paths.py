"""檔案位置、設定、以及不會跳出黑視窗的子程序。"""
import json
import os
import re
import shutil
import subprocess
import sys

FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = os.path.dirname(sys.executable) if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("KTV_DATA") or os.path.join(
    os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share"), "KTVGenerator")
MODEL_DIR = os.path.join(DATA_DIR, "models")
TOOL_DIR = os.path.join(DATA_DIR, "tools")
JOB_DIR = os.path.join(DATA_DIR, "jobs")
SETTINGS = os.path.join(DATA_DIR, "settings.json")
EXE = ".exe" if os.name == "nt" else ""
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}


def default_output():
    return os.environ.get("KARAOKE_OUT") or os.path.join(os.path.expanduser("~"), "Music", "KTV伴奏")


def load_settings():
    try:
        with open(SETTINGS, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    data = load_settings()
    data.update(changes)
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = SETTINGS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SETTINGS)


def bundled(name):
    """隨程式附的工具（ffmpeg、yt-dlp、deno）；沒有附就回傳 None。"""
    for base in (os.path.join(APP_DIR, "tools"), os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "tools")):
        p = os.path.join(base, name + EXE)
        if os.path.isfile(p):
            return p
    return None


def tool(name):
    p = bundled(name) or shutil.which(name)
    if not p:
        raise UserError("找不到 %s，請重新下載完整的程式資料夾。" % name)
    return p


class UserError(Exception):
    """訊息可以直接給使用者看的錯誤。"""


def run(cmd, **kw):
    """執行外部程式，失敗時帶出最後幾行訊息。"""
    kw.setdefault("stdin", subprocess.DEVNULL)
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **NO_WINDOW, **kw)
    if p.returncode:
        tail = p.stderr.decode("utf-8", "replace").strip().splitlines()[-4:]
        raise RuntimeError("%s 失敗：%s" % (os.path.basename(cmd[0]), " / ".join(tail)))
    return p.stdout.decode("utf-8", "replace")


def safe_name(title):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")[:80].strip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or "song"
