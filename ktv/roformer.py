"""Mel-Band RoFormer 與 BS-RoFormer 推論用的精簡版。

改寫自 lucidrains/BS-RoFormer 與 nomadkaraoke/python-audio-separator（皆為 MIT 授權），
只保留這個程式用到的權重需要的部分；參數名稱與權重檔一致。
"""
import numpy as np
import torch
import torch.nn.functional as F
from torch import nn


def mel_bands(sr=44100, n_fft=2048, n_mels=60):
    """每個梅爾頻帶涵蓋哪些頻率（布林矩陣），算法與 librosa.filters.mel 預設相同。"""
    lin, brk, step = 200.0 / 3, 1000.0, np.log(6.4) / 27

    def hz2mel(f):
        return np.where(f >= brk, brk / lin + np.log(np.maximum(f, 1e-9) / brk) / step, f / lin)

    def mel2hz(m):
        return np.where(m >= brk / lin, brk * np.exp(step * (m - brk / lin)), lin * m)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    pts = mel2hz(np.linspace(hz2mel(np.array(0.0)), hz2mel(np.array(sr / 2.0)), n_mels + 2))
    d, ramps = np.diff(pts), pts[:, None] - freqs[None]
    on = np.minimum(-ramps[:-2] / d[:-1, None], ramps[2:] / d[1:, None]).astype(np.float32) > 0
    on[0, 0] = on[-1, -1] = True
    return on


class RMSNorm(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.scale = dim ** 0.5
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        return F.normalize(x, dim=-1) * self.scale * self.gamma


class Rotary(nn.Module):
    def __init__(self, dim):
        super().__init__()
        self.freqs = nn.Parameter(1.0 / (10000 ** (torch.arange(0, dim, 2).float() / dim)), requires_grad=False)

    def forward(self, x):
        pos = torch.arange(x.shape[-2], device=x.device, dtype=torch.float32)
        ang = (pos[:, None] * self.freqs.float()[None]).repeat_interleave(2, dim=-1).to(x.dtype)
        a, b = x[..., 0::2], x[..., 1::2]
        return x * ang.cos() + torch.stack((-b, a), dim=-1).flatten(-2) * ang.sin()


class Attention(nn.Module):
    def __init__(self, dim, heads, dim_head, rotary):
        super().__init__()
        self.heads = heads
        self.rotary_embed = rotary
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, heads * dim_head * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(nn.Linear(heads * dim_head, dim, bias=False), nn.Dropout(0.0))

    def forward(self, x):
        x = self.norm(x)
        b, n, _ = x.shape
        q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, -1).permute(2, 0, 3, 1, 4)
        out = F.scaled_dot_product_attention(self.rotary_embed(q), self.rotary_embed(k), v)
        out = out * self.to_gates(x).sigmoid().transpose(1, 2).unsqueeze(-1)
        return self.to_out(out.transpose(1, 2).reshape(b, n, -1))


class FeedForward(nn.Module):
    def __init__(self, dim, mult=4):
        super().__init__()
        self.net = nn.Sequential(RMSNorm(dim), nn.Linear(dim, dim * mult), nn.GELU(), nn.Dropout(0.0),
                                 nn.Linear(dim * mult, dim), nn.Dropout(0.0))

    def forward(self, x):
        return self.net(x)


class Transformer(nn.Module):
    def __init__(self, dim, depth, heads, dim_head, rotary, norm=True):
        super().__init__()
        self.layers = nn.ModuleList(nn.ModuleList([Attention(dim, heads, dim_head, rotary), FeedForward(dim)])
                                    for _ in range(depth))
        self.norm = RMSNorm(dim) if norm else nn.Identity()

    def forward(self, x):
        for attn, ff in self.layers:
            x = attn(x) + x
            x = ff(x) + x
        return self.norm(x)


class BandSplit(nn.Module):
    def __init__(self, dim, sizes):
        super().__init__()
        self.sizes = sizes
        self.to_features = nn.ModuleList(nn.Sequential(RMSNorm(s), nn.Linear(s, dim)) for s in sizes)

    def forward(self, x):
        return torch.stack([f(p) for p, f in zip(x.split(self.sizes, dim=-1), self.to_features)], dim=-2)


class MaskEstimator(nn.Module):
    def __init__(self, dim, sizes, hidden, mult=4):
        super().__init__()
        h = dim * mult

        def mlp(out):
            layers = [nn.Linear(dim, h), nn.Tanh()]
            for _ in range(hidden - 1):
                layers += [nn.Linear(h, h), nn.Tanh()]
            return nn.Sequential(*layers, nn.Linear(h, out))
        self.to_freqs = nn.ModuleList(nn.Sequential(mlp(s * 2), nn.GLU(dim=-1)) for s in sizes)

    def forward(self, x):
        return torch.cat([f(p) for p, f in zip(x.unbind(dim=-2), self.to_freqs)], dim=-1)


class _Roformer(nn.Module):
    """輸入 (批次, 2, 取樣數) 的 44.1 kHz 立體聲，輸出 (批次, 聲部, 2, 取樣數)。"""

    def _build(self, dim, depth, stems, sizes, hidden, norm, heads, dim_head):
        t_rot, f_rot = Rotary(dim_head), Rotary(dim_head)
        self.layers = nn.ModuleList(
            nn.ModuleList([Transformer(dim, 1, heads, dim_head, t_rot, norm),
                           Transformer(dim, 1, heads, dim_head, f_rot, norm)]) for _ in range(depth))
        self.final_norm = nn.Identity() if norm else RMSNorm(dim)
        self.band_split = BandSplit(dim, sizes)
        self.mask_estimators = nn.ModuleList(MaskEstimator(dim, sizes, hidden) for _ in range(stems))

    def forward(self, audio):
        b, s, n = audio.shape
        win = torch.hann_window(self.n_fft, device=audio.device)
        spec = torch.stft(audio.reshape(b * s, n), self.n_fft, self.hop, window=win, return_complex=True)
        f, t = spec.shape[-2:]
        # (b, f*s, t)：左右聲道在頻率軸上交錯
        spec = spec.view(b, s, f, t).transpose(1, 2).reshape(b, f * s, t)
        x = torch.view_as_real(self.pick(spec)).transpose(1, 2).reshape(b, t, -1)
        x = self.band_split(x)
        bands = x.shape[2]
        for time_tf, freq_tf in self.layers:
            x = x.transpose(1, 2).reshape(b * bands, t, -1)
            x = time_tf(x).view(b, bands, t, -1).transpose(1, 2).reshape(b * t, bands, -1)
            x = freq_tf(x).view(b, t, bands, -1)
        x = self.final_norm(x)
        outs = []
        for est in self.mask_estimators:
            mask = est(x).view(b, t, -1, 2).transpose(1, 2).float().contiguous()
            out = spec * self.merge(torch.view_as_complex(mask), spec)
            out = out.view(b, f, s, t).transpose(1, 2).reshape(b * s, f, t)
            outs.append(torch.istft(out, self.n_fft, self.hop, window=win, length=n).view(b, s, n))
        return torch.stack(outs, dim=1)


class MelBandRoformer(_Roformer):
    def __init__(self, dim=384, depth=6, stems=1, hop=441, n_fft=2048, bands=60, heads=8, dim_head=64):
        super().__init__()
        self.n_fft, self.hop = n_fft, hop
        on = mel_bands(44100, n_fft, bands)
        idx = np.nonzero(on)[1]                         # 依頻帶順序排好的頻率編號，頻帶之間會重疊
        self.idx = torch.from_numpy(np.stack([idx * 2, idx * 2 + 1], 1).reshape(-1))
        self.share = torch.from_numpy(np.repeat(on.sum(0), 2).astype(np.float32))[:, None]
        sizes = tuple(int(n) * 4 for n in on.sum(1))    # 左右聲道 × 實部虛部
        self._build(dim, depth, stems, sizes, 2, True, heads, dim_head)

    def pick(self, spec):
        return spec[:, self.idx.to(spec.device)]

    def merge(self, mask, spec):
        total = torch.zeros_like(spec).index_add_(1, self.idx.to(spec.device), mask)
        return total / self.share.to(spec.device)


class BSRoformer(_Roformer):
    BANDS = (2,) * 24 + (4,) * 12 + (12,) * 8 + (24,) * 8 + (48,) * 8 + (128, 129)

    def __init__(self, dim, depth, stems=1, hop=441, n_fft=2048, heads=8, dim_head=64):
        super().__init__()
        self.n_fft, self.hop = n_fft, hop
        self._build(dim, depth, stems, tuple(f * 4 for f in self.BANDS), 1, False, heads, dim_head)

    def pick(self, spec):
        return spec

    def merge(self, mask, spec):
        return mask
