"""模型下載：第一次用到才抓，之後離線可用。"""
import hashlib
import os
import time
import urllib.error
import urllib.request

from .paths import MODEL_DIR, UserError

MIRROR = "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
MODELS = {
    # 名稱: (網址清單，前面的抓不到就換下一個, 約略 MB, sha256 開頭；沒有公布就 None)
    "htdemucs_ft_vocals": (["https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/04573f0d-f3cf25b2.th"], 84,
                           "f3cf25b2"),
    "mel_roformer": (["https://huggingface.co/KimberleyJSN/melbandroformer/resolve/main/MelBandRoformer.ckpt",
                      "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
                      "vocals_mel_band_roformer.ckpt"], 913, "87201f4d"),
    # 只去主唱、留下和聲（anvuew，GPL-3.0）
    "lead": (["https://huggingface.co/anvuew/karaoke_bs_roformer/resolve/main/bs_roformer_karaoke_anvuew.ckpt",
              MIRROR + "bs_roformer_karaoke_anvuew.ckpt"], 205, "206d0475"),
    # 把人聲分成男聲、女聲（aufr33）
    "male_female": ([MIRROR + "bs_roformer_male_female_by_aufr33_sdr_7.2889.ckpt"], 527, "3cf11736"),
    "mms_fa": (["https://dl.fbaipublicfiles.com/mms/torchaudio/ctc_alignment_mling_uroman/model.pt"], 1262, None),
}


# 去人聲模型的結構: (類別, 參數, 一次處理的取樣數)
NETS = {
    "mel_roformer": ("MelBandRoformer", {}, 352800),
    "lead": ("BSRoformer", dict(dim=256, depth=12, hop=512), 640000),
    "male_female": ("BSRoformer", dict(dim=384, depth=8, stems=2), 352800),   # 輸出順序：男、女
}


def path_of(name):
    return os.path.join(MODEL_DIR, name + "-" + MODELS[name][0][0].rsplit("/", 1)[1])


def have(name):
    return os.path.isfile(path_of(name))


def ensure(name, progress=lambda done, total: None):
    """確保模型在硬碟上，回傳路徑。中斷過的下載會接著抓。"""
    urls, size_mb, sha = MODELS[name]
    target = path_of(name)
    if os.path.isfile(target):
        return target
    os.makedirs(MODEL_DIR, exist_ok=True)
    part = target + ".part"
    last = None
    for attempt in range(5):
        try:
            _fetch(urls[attempt // 3 % len(urls)], part, size_mb * 1000000, progress)
            break
        except OSError as e:
            last = e
            time.sleep(2 * (attempt + 1))
    else:
        raise UserError("模型下載失敗，請確認網路後再按一次開始（會接著抓，不用重來）。\n%s" % last)
    if sha:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        if not h.hexdigest().startswith(sha):
            os.remove(part)
            raise UserError("下載的模型檔不完整，請再按一次開始。")
    os.replace(part, target)
    return target


def _fetch(url, part, guess, progress):
    have_bytes = os.path.getsize(part) if os.path.exists(part) else 0
    headers = {"User-Agent": "KTVGenerator"}
    if have_bytes:
        headers["Range"] = "bytes=%d-" % have_bytes
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60)
    except urllib.error.HTTPError as e:
        if e.code == 416 and have_bytes:  # 已經抓完
            return
        raise
    with r:
        resumed = r.status == 206
        if not resumed:
            have_bytes = 0
        length = r.headers.get("Content-Length")
        total = have_bytes + int(length) if length else None
        done = have_bytes
        with open(part, "ab" if resumed else "wb") as f:
            while True:
                block = r.read(1 << 18)
                if not block:
                    break
                f.write(block)
                done += len(block)
                progress(done, total or guess)
    if total and done < total:
        raise OSError("連線中斷")
