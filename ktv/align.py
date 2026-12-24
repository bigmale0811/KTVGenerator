"""找出每一句歌詞是在第幾秒唱的。

歌詞文字是已知的，這裡不做語音辨識：聲學模型只回答「這一刻的聲音像不像某個拼音字母」，
再用動態規劃把整份歌詞依序貼到歌聲上。網路歌詞自帶的時間只當參考，用來抓出並修正貼錯的句子。
"""
import gc

import numpy as np

from . import models, romanize

RATE = 16000
STRIDE = 320
FRAME = STRIDE / RATE                       # 0.02 秒
LABELS = ("-", "a", "i", "e", "n", "o", "u", "t", "s", "r", "m", "k", "l", "d", "g", "h", "y", "b", "p", "w", "c",
          "v", "j", "z", "f", "'", "q", "x")
INDEX = {c: i for i, c in enumerate(LABELS)}
# 每個字母的平均對數機率。實測 19 首歌：貼對歌詞多半是 -0.5 到 -2.4，貼別首的歌詞最好也只到 -2.73
WRONG, WRONG_SAME_SONG = -2.55, -2.8        # 歌名歌手都相符時，才放寬到後者
LINE_OK = -2.6                              # 單獨一句低於這個分數，就當作沒把握（實測高於它的 95% 差在半秒內）


# ---------- 聲學模型 ----------

def emissions(vocals16k, progress=lambda x: None, on_download=lambda d, t: None):
    """16 kHz 單聲道人聲 → (影格, 28) 的對數機率。"""
    import torch
    from torchaudio.models import wav2vec2_model
    from torchaudio.pipelines import MMS_FA
    from .separate import pick_device
    path = models.ensure("mms_fa", on_download)
    with torch.device("meta"):
        net = wav2vec2_model(**MMS_FA._params)
    state = torch.load(path, map_location="cpu", weights_only=True, mmap=True)
    for k in ("aux.weight", "aux.bias"):    # 第 1-3 列是訓練工具留下的空位，torchaudio 也是這樣拿掉
        state[k] = torch.cat([state[k][:1], state[k][4:]])
    net.load_state_dict(state, assign=True)
    net = net.eval().requires_grad_(False)
    device = pick_device()
    if device == "cpu":  # 線性層改 8 位元：快約一倍、記憶體少一半
        net = torch.ao.quantization.quantize_dynamic(net, {torch.nn.Linear}, dtype=torch.qint8)
    net.to(device)

    x = torch.from_numpy(np.asarray(vocals16k, dtype=np.float32))
    x = (x - x.mean()) / (x.std() + 1e-6)
    core, ctx = 20 * RATE, 2 * RATE
    n = x.shape[0]
    frames = max(1, n // STRIDE)
    out = np.zeros((frames, len(LABELS)), dtype=np.float32)
    out[:, 1:] = -20.0
    steps = list(range(0, n, core))
    with torch.inference_mode():
        for i, s in enumerate(steps):
            a, b = max(0, s - ctx), min(n, s + core + ctx)
            chunk = x[a:b]
            if chunk.shape[0] < 2 * STRIDE + 400:
                continue
            logits, _ = net(torch.nn.functional.pad(chunk, (40, 40))[None].to(device))
            lp = torch.log_softmax(logits[0].float(), dim=-1).cpu().numpy()
            f0, f1 = s // STRIDE, min(frames, (s + core) // STRIDE)
            off = a // STRIDE
            part = lp[f0 - off:f1 - off]
            out[f0:f0 + len(part)] = part
            progress((i + 1) / len(steps))
    del net
    gc.collect()
    return out


# ---------- 動態規劃 ----------

def viterbi(logp, lines, filler=2.5, skip=3.5):
    """把 lines（每行是字母編號清單）依序貼到 logp。

    行與行之間可以停留在空白，也可以是沒寫在歌詞裡的聲音（每影格扣 filler）；
    沒唱到的行可以整行跳過（每個字母扣 skip）。
    回傳每行 (開始影格, 結束影格, 每字母平均分數)，被跳過的是 None。
    """
    T = logp.shape[0]
    lab, kind, line_of = [], [], []         # kind: 0 字母, 1 行內空白, 2 行間空隙
    gaps = []
    for li, toks in enumerate(lines):
        gaps.append(len(lab))
        lab.append(0), kind.append(2), line_of.append(li)
        for j, t in enumerate(toks):
            if j:
                lab.append(0), kind.append(1), line_of.append(li)
            lab.append(t), kind.append(0), line_of.append(li)
    gaps.append(len(lab))
    lab.append(0), kind.append(2), line_of.append(len(lines))
    lab, kind = np.array(lab), np.array(kind)
    gaps = np.array(gaps)
    K = len(lab)

    gap_score = np.maximum(logp[:, 0], logp.max(axis=1) - filler)
    from2 = np.zeros(K, dtype=bool)         # 可否跨過前一個空白直接接上
    from2[2:] = (kind[2:] == 0) & (kind[1:-1] != 0) & (lab[2:] != lab[:-2])
    skip_cost = np.array([skip * len(t) for t in lines], dtype=np.float32)

    NEG = -1e30
    score = np.full(K, NEG, dtype=np.float64)
    score[0] = gap_score[0]
    if K > 1:
        score[1] = logp[0, lab[1]]
    back = np.zeros((T, K), dtype=np.int8)
    idx = np.arange(K)
    is_gap = kind == 2
    for t in range(1, T):
        emit = logp[t][lab]
        emit[is_gap] = gap_score[t]
        c1 = np.empty(K)
        c1[0] = NEG
        c1[1:] = score[:-1]
        c2 = np.full(K, NEG)
        c2[2:] = np.where(from2[2:], score[:-2], NEG)
        best, arg = score.copy(), np.zeros(K, dtype=np.int8)
        m = c1 > best
        best[m], arg[m] = c1[m], 1
        m = c2 > best
        best[m], arg[m] = c2[m], 2
        jump = score[gaps[:-1]] - skip_cost
        g = gaps[1:]
        m = jump > best[g]
        best[g[m]], arg[g[m]] = jump[m], 3
        score = best + emit
        back[t] = arg
    # 結尾必須在最後一行之後
    k = K - 1 if K < 2 or score[K - 1] >= score[K - 2] else K - 2
    total = score[k]
    path = np.empty(T, dtype=np.int32)
    prev_gap = {int(b): int(a) for a, b in zip(gaps[:-1], gaps[1:])}
    for t in range(T - 1, -1, -1):
        path[t] = k
        a = back[t, k]
        k = prev_gap[int(k)] if a == 3 else k - int(a)
    out = []
    line_arr = np.array(line_of)
    on = kind[path] == 0
    who = line_arr[path]
    for li, toks in enumerate(lines):
        f = np.nonzero(on & (who == li))[0]
        if not len(f):
            out.append(None)
            continue
        # 每個字母取它停留期間的最高分，再平均
        st = path[f]
        val = logp[f, lab[st]]
        cut = np.nonzero(np.diff(st))[0] + 1
        peaks = [seg.max() for seg in np.split(val, cut)]
        out.append((int(f[0]), int(f[-1]), float(np.mean(peaks))))
    return out, float(total)


def encode(line, lang):
    return [INDEX[c] for w in romanize.romanize(line, lang) for c in w if c in INDEX]


class Result:
    """一份歌詞對上這段歌聲的結果。spans 每行是 (開始影格, 結束影格, 分數) 或 None。"""

    def __init__(self, texts, lang, spans, sizes, empty):
        self.texts, self.lang, self.spans, self.empty = texts, lang, spans, empty
        got = [(s[2], n) for s, n in zip(spans, sizes) if s]
        self.score = float(np.average([g[0] for g in got], weights=[g[1] for g in got])) if got else -99.0
        self.coverage = len(got) / max(1, len(spans) - len(empty))
        # 比較不同份歌詞用：唱到的字越多、每個字越像，分數越高；貼錯的歌詞大約是 0
        self.quality = float(sum(n * (v + 2.85) for v, n in got))


def align_text(logp, texts, langs=None):
    """對一份歌詞；漢字歌詞會試國、台、粵語唸法，取最合的。"""
    best = None
    for lang in langs or romanize.readings(texts):
        try:
            toks = [encode(t, lang) for t in texts]
        except Exception:
            continue
        keep = [i for i, t in enumerate(toks) if t]
        if not keep:
            continue
        got, _ = viterbi(logp, [toks[i] for i in keep])
        spans = [None] * len(texts)
        for i, s in zip(keep, got):
            spans[i] = s
        r = Result(texts, lang, spans, [len(t) for t in toks], {i for i, t in enumerate(toks) if not t})
        r.toks = toks
        if best is None or r.quality > best.quality:
            best = r
    return best


def fill_gaps(logp, r):
    """第一輪被跳過的句子，夾在前後已經確定的句子之間再找一次。"""
    n = len(r.spans)
    out = list(r.spans)
    i = 0
    while i < n:
        if out[i] or i in r.empty:
            i += 1
            continue
        j = i
        while j < n and not r.spans[j]:
            j += 1
        a = next((r.spans[k][1] + 1 for k in range(i - 1, -1, -1) if r.spans[k]), 0)
        b = r.spans[j][0] if j < n else len(logp)
        idx = [k for k in range(i, j) if r.toks[k]]
        if idx and b - a > 2 * sum(len(r.toks[k]) for k in idx):
            for k, s in zip(idx, viterbi(logp[a:b], [r.toks[k] for k in idx], skip=8.0)[0]):
                if s and s[2] > -4.8:
                    out[k] = (s[0] + a, s[1] + a, s[2])
        i = j
    return out


# ---------- 與網路時間互相校正 ----------

def fuse(result, online=None, window=5):
    """回傳 [(開始秒數, 結束秒數, 可信與否)]，沒唱到的行是 None。

    online 是網路歌詞自帶的秒數。同一首歌的不同版本，前後會差一段固定的時間；
    某一句若和前後鄰居算出來的差距不合，就改用「網路時間＋鄰居的差距」。
    """
    spans = result.spans
    n = len(spans)
    start = [None if s is None else s[0] * FRAME for s in spans]
    end = [None if s is None else s[1] * FRAME for s in spans]
    conf = [s is not None and s[2] > LINE_OK for s in spans]
    out = [None] * n
    synced = bool(online) and all(t is not None for t in online)
    if synced:
        good = [i for i in range(n) if start[i] is not None]
        diff = {i: start[i] - online[i] for i in good}
        for i in range(n):
            near = sorted(good, key=lambda j: abs(j - i))[:2 * window + 1]
            if len(near) < 3:
                if start[i] is not None:
                    out[i] = (start[i], end[i], False)
                continue
            d = np.array([diff[j] for j in near])
            med = float(np.median(d))
            agree = float(np.median(np.abs(d - med))) < 0.35
            guess = online[i] + med
            if start[i] is not None and (abs(start[i] - guess) < 0.8 or not agree):
                out[i] = (start[i], end[i], agree)
            elif agree:
                nxt = online[i + 1] + med if i + 1 < n else guess + 4
                out[i] = (max(0.0, guess), max(guess + 0.5, nxt - 0.2), True)
    else:
        for i in range(n):
            if start[i] is not None:
                out[i] = (start[i], end[i], conf[i])
        i = 0                               # 還是找不到的句子平均排在前後兩句中間，標成沒把握
        while i < n:
            j = i
            while j < n and not out[j]:
                j += 1
            if j > i and i > 0 and j < n:
                a, b = out[i - 1][1] + 0.2, out[j][0]
                step = (b - a) / (j - i)
                if step > 0.8 or all(k in result.empty for k in range(i, j)):
                    for k in range(i, j):
                        out[k] = (a + step * (k - i), a + step * (k - i + 1), False)
            i = j + 1
    # 時間必須遞增
    last = -1.0
    for i in range(n):
        if out[i]:
            s = max(out[i][0], last + 0.01, 0.0)
            out[i] = (float(s), float(max(out[i][1], s)), bool(out[i][2]))
            last = s
    return out


def agreement(result, online):
    """網路時間與實際唱的時間，前後差距一致的句子占幾成。歌詞或版本不對時會很低。"""
    d = np.array([s[0] * FRAME - t for s, t in zip(result.spans, online) if s and t is not None])
    if len(d) < 4:
        return 0.0
    ok = 0
    for i in range(len(d)):
        near = np.delete(d[max(0, i - 4):i + 5], min(i, 4))
        ok += abs(d[i] - np.median(near)) < 0.5
    return ok / max(1, len(result.spans) - len(result.empty))


def shift_by_energy(vocals16k, online, limit=45.0):
    """歌詞唸不出來時的備案：移動網路時間，找出「一到這句就開始有人聲」最多的位置。"""
    hop = STRIDE
    n = len(vocals16k) // hop
    e = np.sqrt(np.mean(np.reshape(vocals16k[:n * hop], (n, hop)) ** 2, axis=1) + 1e-12)
    e = np.log(e + 0.02 * np.percentile(e, 95) + 1e-9)
    c = np.concatenate([[0.0], np.cumsum(e)])
    w = int(0.4 / FRAME)
    rise = np.zeros(n)
    rise[w:n - w] = (c[2 * w:n] - c[w:n - w]) / w - (c[w:n - w] - c[:n - 2 * w]) / w
    rise = np.clip(rise, 0, None)
    t = np.array(online)
    best, where = -1.0, 0.0
    for d in np.arange(-limit, limit, 0.02):
        k = ((t + d) / FRAME).astype(int)
        ok = (k >= 0) & (k < n)
        s = rise[k[ok]].sum() / len(t)
        if s > best:
            best, where = s, float(d)
    return where, best / (rise.mean() + 1e-9)


def stamp(sec):
    cs = int(round(max(sec, 0.0) * 100))
    return "[%02d:%02d.%02d]" % (cs // 6000, cs // 100 % 60, cs % 100)


def to_lrc(texts, times, title="", artist=""):
    head = []
    if title:
        head.append("[ti:%s]" % title)
    if artist:
        head.append("[ar:%s]" % artist)
    return "\n".join(head + [stamp(t[0]) + s for s, t in zip(texts, times) if t]) + "\n"
