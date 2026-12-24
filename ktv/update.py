"""程式內更新：只下載有變的部分，檔案核對過才換上。歌曲、設定、模型都不在程式資料夾裡，不會動到。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile

import ktv_swap

from . import models
from .paths import APP_DIR, DATA_DIR, FROZEN, UserError

REPO = "https://github.com/bigmale0811/KTVGenerator/releases/"
PAGE = REPO + "latest"
LIST_URL = os.environ.get("KTV_UPDATE_URL") or REPO + "latest/download/manifest.json"  # 環境變數只給自動測試用
PART_URL = os.path.dirname(LIST_URL) + "/" if "KTV_UPDATE_URL" in os.environ else REPO + "download/update-files/"
EXE = "KTVGenerator.exe"
FORMAT = 1


class Plan:
    """這次更新要做的事。size 是要下載的位元組數。"""

    def __init__(self, new, parts, gone):
        self.new, self.version, self.notes = new, new["version"], new.get("notes", "")
        self.parts, self.gone, self.size = parts, gone, sum(p["size"] for p in parts)


def _ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", s))


def _safe(rel):
    return isinstance(rel, str) and not re.search(r'^[/\\]|[:*?"<>|\\]|(^|/)\.\.?(/|$)', rel) and bool(rel) \
        and not rel.startswith(ktv_swap.WORK)


def _here(rel):
    return os.path.join(APP_DIR, *rel.split("/"))


def local():
    """目前這份程式的檔案清單；從原始碼執行時沒有這個檔。"""
    try:
        with open(os.path.join(APP_DIR, "manifest.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def available():
    return FROZEN and local() is not None


def check():
    """上網看有沒有新版；沒有就回傳 None。"""
    old = local()
    req = urllib.request.Request(LIST_URL, headers={"User-Agent": "KTVGenerator", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=15) as r:
        new = json.loads(r.read(20_000_000).decode("utf-8"))
    if _ver(new["version"]) <= _ver(old["version"]):
        return None
    if new["format"] != FORMAT:
        raise UserError("新版 %s 改動比較大，這次要到下載頁重新下載完整的檔案。" % new["version"])
    if not all(re.fullmatch(r"[\w-]+\.zip", p["name"]) and all(map(_safe, p["files"])) for p in new["parts"]):
        raise UserError("更新清單的內容不對，這次先不更新。")
    return _plan(old, new, lambda rel, size, sha: os.path.isfile(_here(rel)) and os.path.getsize(_here(rel)) == size)


def _plan(old, new, intact):
    """比對新舊清單，找出要下載的部分。intact 檢查硬碟上那個沒變的檔還好好的。"""
    was = {rel: v[1] for p in old["parts"] for rel, v in p["files"].items()}
    parts = []
    for p in new["parts"]:
        want = [rel for rel, (size, sha) in p["files"].items() if was.get(rel) != sha or not intact(rel, size, sha)]
        if want:
            parts.append(dict(p, want=want))
    keep = {rel for p in new["parts"] for rel in p["files"]}
    return Plan(new, parts, [rel for rel in was if rel not in keep and _safe(rel) and os.path.exists(_here(rel))])


def _hash(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(plan, progress=lambda x: None):
    """下載並核對，放進 _update/new；這一步完全不動到使用中的檔案。"""
    work = os.path.join(APP_DIR, ktv_swap.WORK)
    new_dir = os.path.join(work, "new")
    try:
        shutil.rmtree(new_dir, ignore_errors=True)
        os.makedirs(new_dir, exist_ok=True)
        with open(os.path.join(new_dir, "test"), "w") as f:
            f.write("x")
        os.remove(os.path.join(new_dir, "test"))
    except OSError:
        raise UserError("程式所在的資料夾不能寫入。請把整個 KTVGenerator 資料夾搬到「文件」或「下載」，再更新一次。")
    # 沒變的檔也核對一次內容，壞掉的一起補
    fresh = _plan(local(), plan.new, lambda rel, size, sha: os.path.isfile(_here(rel)) and _hash(_here(rel)) == sha)
    plan.parts, plan.gone, plan.size = fresh.parts, fresh.gone, fresh.size
    need = sum(p["files"][rel][0] for p in plan.parts for rel in p["want"])
    for folder, size in ((APP_DIR, need), (DATA_DIR, plan.size)):
        os.makedirs(folder, exist_ok=True)
        if shutil.disk_usage(folder).free < size * 1.1 + 50e6:
            raise UserError("硬碟空間不夠，更新需要 %d MB。" % ((need + plan.size) / 1e6 + 50))
    box = os.path.join(DATA_DIR, "update")
    os.makedirs(box, exist_ok=True)
    before = 0
    for p in plan.parts:
        path = os.path.join(box, os.path.basename(p["name"]))
        for attempt in range(4):
            try:
                models._fetch(PART_URL + p["name"], path, p["size"],
                              lambda d, t: progress(min(1.0, (before + d) / max(1, plan.size))))
                _unpack(path, p, new_dir)
                break
            except (OSError, zipfile.BadZipFile, ValueError) as e:
                if not isinstance(e, OSError) and os.path.exists(path):
                    os.remove(path)         # 內容不對，整份重抓；只是斷線就接著抓
                if attempt == 3:
                    raise UserError("更新檔沒有下載完整，原本的程式沒有動到。請確認網路後再按一次更新。")
                time.sleep(2 * (attempt + 1))
        before += p["size"]
        os.remove(path)
    with open(os.path.join(new_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(plan.new, f, ensure_ascii=False)
    progress(1.0)


def _unpack(path, part, folder):
    """解出需要的檔，大小與內容都要和清單一樣。"""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        for rel in part["want"]:
            size, sha = part["files"][rel]
            if rel not in names:
                raise ValueError(rel)
            out = os.path.join(folder, *rel.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            h, n = hashlib.sha256(), 0
            with z.open(rel) as a, open(out, "wb") as b:
                while n <= size:
                    block = a.read(1 << 20)
                    if not block:
                        break
                    n += len(block)
                    h.update(block)
                    b.write(block)
            if n != size or h.hexdigest() != sha:
                raise ValueError(rel)


def install(plan):
    """換上新檔。中途失敗會自動換回舊版。"""
    put = [os.path.join(*rel.split("/")) for p in plan.parts for rel in p["want"]] + ["manifest.json"]
    try:
        ktv_swap.apply(APP_DIR, put, [os.path.join(*r.split("/")) for r in plan.gone], [r for r in put if r == EXE])
    except OSError as e:
        raise UserError("有檔案正在使用中，換不上去，已經還原成原本的版本。請關掉其他正在開的 KTV 視窗再試。\n（%s）" % e)


def restart():
    subprocess.Popen([sys.executable], cwd=APP_DIR, env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))


def tidy():
    """清掉上次更新留下的舊檔。上一個視窗可能還沒完全關掉，清不完就下次再清。"""
    work = os.path.join(APP_DIR, ktv_swap.WORK)
    if FROZEN and os.path.isdir(work) and not os.path.exists(os.path.join(work, "journal.json")):
        for _ in range(5):
            shutil.rmtree(work, ignore_errors=True)
            if not os.path.isdir(work):
                break
            time.sleep(2)
