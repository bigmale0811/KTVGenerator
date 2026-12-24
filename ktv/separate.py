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


def _load(level, path, device):
    import torch
    if LEVELS[level]["model"] == "mel_roformer":
        from .roformer import MelBandRoformer
        model = MelBandRoformer()
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True, mmap=True))
        model = model.eval().requires_grad_(False)
        if device == "cpu" and LEVELS[level].get("int8"):        # 線性層改 8 位元，沒有顯示卡時快很多
            model = torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8)
        return model, 352800, None
    from demucs.states import load_model
    # 權重檔的 sha256 在下載時已核對過，才允許完整載入
    model = load_model(torch.load(path, map_location="cpu", weights_only=False))
    return (model.eval().requires_grad_(False), int(model.segment * model.samplerate),
            model.sources.index("vocals"))


def separate(mix, level="standard", progress=lambda x: None, on_download=lambda d, t: None, overlap=None):
    """mix: float32 (2, n) 44.1 kHz。回傳人聲 (2, n)；伴奏就是 mix - 人聲。"""
    import torch
    cfg = LEVELS[level]
    path = models.ensure(cfg["model"], on_download)
    device = pick_device()
    model, seg, vocal_index = _load(level, path, device)
    model.to(device)
    overlap = cfg["overlap"] if overlap is None else overlap

    x = torch.from_numpy(np.ascontiguousarray(mix, dtype=np.float32))
    mean = std = None
    if vocal_index is not None:  # Demucs 需要先正規化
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
    out = torch.zeros_like(x)
    weight = torch.zeros(total)
    starts = [0]
    while starts[-1] + seg < total:
        starts.append(starts[-1] + hop)
    with torch.inference_mode():
        for i, s in enumerate(starts):
            chunk = x[:, s:s + seg]
            size = chunk.shape[1]
            chunk = torch.nn.functional.pad(chunk, (0, seg - size))
            y = model(chunk[None].to(device))[0]
            if vocal_index is not None:
                y = y[vocal_index]
            y = y.float().cpu()[:, :size]
            w = torch.ones(size)
            if s > 0:
                k = min(fade, size)
                w[:k] *= ramp[:k]
            if s + seg < total:
                w[-fade:] *= ramp.flip(0)
            out[:, s:s + size] += y * w
            weight[s:s + size] += w
            progress((i + 1) / len(starts))
    vocals = out / weight.clamp_min(1e-6)
    vocals = vocals[:, pad:pad + n]
    if std is not None:
        vocals = vocals * std
    result = vocals.contiguous().numpy()
    del model, out, x, weight
    gc.collect()
    if device == "cuda":
        torch.cuda.empty_cache()
    return result
