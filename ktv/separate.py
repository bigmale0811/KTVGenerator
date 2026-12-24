"""把一首歌分成人聲與伴奏。"""
import gc

import numpy as np

from . import models

SR = 44100

# 由快到細。sec_per_sec 是還沒跑過時的預估：每秒音樂要算幾秒（一般沒有顯示卡的電腦）。
# 跑過一次以後，介面會改用使用者自己電腦的實測值。
LEVELS = {
    "fast": dict(name="快速", model="htdemucs_ft_vocals", overlap=0.25, sec_per_sec=1.0),
    "standard": dict(name="標準", model="mel_roformer", overlap=0.1, int8=True, sec_per_sec=3.0),
    "fine": dict(name="精細", model="mel_roformer", overlap=0.25, sec_per_sec=7.0),
}


def pick_device():
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def _load(name, device, int8, on_download):
    """回傳 (模型, 一段的取樣數, 輸出的聲部)；聲部是 None 代表輸出已經是我們要的。"""
    import torch
    path = models.ensure(name, on_download)
    if name == "htdemucs_ft_vocals":
        from demucs.states import load_model
        # 權重檔的 sha256 在下載時已核對過，才允許完整載入
        net = load_model(torch.load(path, map_location="cpu", weights_only=False))
        return net.eval().requires_grad_(False).to(device), int(net.segment * net.samplerate), net.sources.index("vocals")
    from . import roformer
    kind, args, seg = models.NETS[name]
    net = getattr(roformer, kind)(**args)
    net.load_state_dict(torch.load(path, map_location="cpu", weights_only=True, mmap=True))
    net = net.eval().requires_grad_(False)
    if device == "cpu" and int8:            # 線性層改 8 位元，沒有顯示卡時快很多
        net = torch.ao.quantization.quantize_dynamic(net, {torch.nn.Linear}, dtype=torch.qint8)
    return net.to(device), seg, None


def run_model(name, mix, int8=False, overlap=0.1, progress=lambda x: None, on_download=lambda d, t: None,
              skip_quiet=False):
    """把 (2, n) 的聲音切段送進模型再接起來，回傳 (聲部, 2, n)。"""
    import torch
    device = pick_device()
    net, seg, part = _load(name, device, int8, on_download)
    x = torch.from_numpy(np.ascontiguousarray(mix, dtype=np.float32))
    mean = std = None
    if part is not None:                    # Demucs 需要先正規化
        ref = x.mean(0)
        mean, std = ref.mean(), ref.std() + 1e-8
        x = (x - mean) / std
    n = x.shape[1]
    # 前後各補一小段，讓開頭結尾也有完整的上下文
    pad = seg // 8
    x = torch.nn.functional.pad(x, (pad, pad))
    total = x.shape[1]
    hop = max(1, int(seg * (1 - overlap)))
    fade = max(1, seg - hop)
    ramp = torch.linspace(0, 1, fade + 2)[1:-1]
    out, weight = None, torch.zeros(total)
    starts = [0]
    while starts[-1] + seg < total:
        starts.append(starts[-1] + hop)
    floor = 0.003 * float(x.abs().max()) if skip_quiet else -1.0
    with torch.inference_mode():
        for i, s in enumerate(starts):
            chunk = x[:, s:s + seg]
            size = chunk.shape[1]
            w = torch.ones(size)
            if s > 0:
                k = min(fade, size)
                w[:k] *= ramp[:k]
            if s + seg < total:
                w[-fade:] *= ramp.flip(0)
            weight[s:s + size] += w
            if float(chunk.square().mean().sqrt()) > floor:     # 整段沒人唱就不必算
                y = net(torch.nn.functional.pad(chunk, (0, seg - size))[None].to(device))[0]
                y = y[part:part + 1] if part is not None else y
                if out is None:
                    out = torch.zeros(y.shape[0], 2, total)
                out[..., s:s + size] += y.float().cpu()[..., :size] * w
            progress((i + 1) / len(starts))
    if out is None:
        out = torch.zeros(1, 2, total)
    out = (out / weight.clamp_min(1e-6))[..., pad:pad + n]
    if std is not None:
        out = out * std
    result = out.contiguous().numpy()
    del net, out, x, weight
    gc.collect()
    if device == "cuda":
        torch.cuda.empty_cache()
    return result


# 要去掉什麼。tag 是輸出檔名的標示
REMOVE = {
    "all": dict(name="全部人聲", tag="(無人聲)"),
    "lead": dict(name="只去主唱", tag="(留和聲)"),
    "male": dict(name="只去男聲", tag="(去男聲)"),
    "female": dict(name="只去女聲", tag="(去女聲)"),
}


LEAD = dict(standard=(True, 2.2), fine=(False, 4.4))     # 只去主唱: 精細度 → (8 位元, 每秒音樂要算幾秒)


def levels(remove):
    """這個選項有哪幾種精細度。只去主唱沒有又快又準的模型，所以沒有「快速」。"""
    return list(LEAD if remove == "lead" else LEVELS)


def needed(level, remove):
    """這個組合會用到哪些模型。"""
    if remove == "lead":
        return ["lead"]
    return [LEVELS[level]["model"]] + (["male_female"] if remove in ("male", "female") else [])


def estimate(level, remove):
    """還沒跑過時，預估每秒音樂要算幾秒。"""
    if remove == "lead":
        return LEAD.get(level, LEAD["standard"])[1]
    return LEVELS[level]["sec_per_sec"] + (3.2 if remove in ("male", "female") else 0.0)


def split(mix, level="standard", remove="all", progress=lambda x: None, on_download=lambda d, t: None):
    """回傳 (要從原曲扣掉的聲音, 用來對歌詞時間的人聲)。"""
    if remove == "lead":
        voc = run_model("lead", mix, LEAD.get(level, LEAD["standard"])[0], 0.1, progress, on_download)[0]
        return voc, voc
    if remove == "all":
        voc = separate(mix, level, progress, on_download)
        return voc, voc
    share = LEVELS[level]["sec_per_sec"] / estimate(level, remove)
    voc = separate(mix, level, lambda x: progress(x * share), on_download)
    parts = run_model("male_female", voc, True, 0.1, lambda x: progress(share + x * (1 - share)), on_download,
                      skip_quiet=True)
    return (parts[0 if remove == "male" else 1] if len(parts) > 1 else voc * 0), voc


def separate(mix, level="standard", progress=lambda x: None, on_download=lambda d, t: None):
    """mix: float32 (2, n) 44.1 kHz。回傳人聲 (2, n)；伴奏就是 mix - 人聲。"""
    cfg = LEVELS[level]
    return run_model(cfg["model"], mix, cfg.get("int8", False), cfg["overlap"], progress, on_download)[0]
