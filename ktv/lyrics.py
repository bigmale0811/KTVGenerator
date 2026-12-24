"""到網路上找現成歌詞（LRCLIB、酷狗音樂），並整理成乾淨的一行一句。"""
import base64
import concurrent.futures
import difflib
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

TIME_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
WORD_TAG = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")
KANA = re.compile(r"[\u3040-\u30ff]")
HAN = re.compile(r"[\u3400-\u9fff]")

_ROLES = (r"作?[词詞]曲?|作?曲|编曲|編曲|填[词詞]|[词詞]曲|原唱|翻唱|演唱|歌手|主唱|和[声聲]|合[声聲]|配唱|[监監]制?|[监監]製|"
          r"制作.{0,4}|製作.{0,4}|出品.{0,4}|[发發]行.{0,4}|混音.{0,4}|母[带帶].{0,6}|[录錄]音.{0,6}|吉他.{0,3}|貝斯.{0,3}|贝斯.{0,3}|"
          r"鼓.{0,3}|[键鍵][盘盤].{0,3}|弦[乐樂].{0,4}|[钢鋼]琴.{0,3}|小提琴.{0,3}|大提琴.{0,3}|中提琴.{0,3}|二胡|笛子|琵琶|古[筝箏]|"
          r"[统統][筹籌].{0,3}|策[划劃].{0,3}|企[划劃].{0,3}|封面.{0,3}|[营營][销銷].{0,3}|推[广廣].{0,3}|版[权權].{0,4}|OP|SP|ISRC|"
          r"(?:vocal|lyric|compos|arrang|produc|mix|master|record|engineer|guitar|bass|drum|piano|keyboard|string|written|"
          r"publish|label|backing|program)[a-z .&/]*(?: by)?")
CREDIT = re.compile(r"^\s*(?:%s)(?:\s*[/&、+ ]\s*(?:%s))*\s*[:：]" % (_ROLES, _ROLES), re.I)
JUNK = re.compile(r"(纯音乐|純音樂|没有填词|沒有填詞|未经.{0,8}许可|未經.{0,8}許可|著作[权權]|歌[词詞]贡献者|翻[译譯]贡献者)")

NOISE = re.compile(
    r"official|music\s*video|(?<![a-z])m/?v(?![a-z])|\blyrics?\b|lyric\s*video|\baudio\b|\bvisuali[sz]er\b|\bhd\b|\bhq\b|\b4k\b|1080p|"
    r"\bfull\b|\bver(?:sion)?\b|\bremaster(?:ed)?\b|官方|完整版|高[画畫]質|高清|正式版|首播|歌[词詞]版?|字幕|動態|动态|"
    r"[伴原]奏|ktv|karaoke|卡拉\s*ok|伴唱帶?|導唱|导唱|純享|纯享|主題曲|主题曲|片尾曲|片[头頭]曲|插曲|電影|电影|電視劇|电视剧|偶像劇|無損|无损|音[质質]", re.I)


VERSION = re.compile(r"(?i)\blive\b|\bdj\b|remix|[现現][场場]|演唱[会會]|改[编編]|翻唱|[伴原]奏|instrumental|cover|"
                     r"[男女][声聲]版|片段|加速|降调|降調")


@dataclass
class Lyrics:
    source: str
    title: str
    artist: str
    lines: list                      # [(秒數或 None, 文字)]
    duration: float = 0.0
    synced: bool = False
    rank: float = 0.0
    same: bool = False               # 歌名和歌手都相符
    extra: dict = field(default_factory=dict)

    def text(self):
        return "\n".join(t for _, t in self.lines)

    def label(self):
        d = " %d:%02d" % divmod(int(self.duration), 60) if self.duration else ""
        return "%s－%s（%s%s）" % (self.title or "？", self.artist or "？", self.source, d)


# ---------- 文字整理 ----------

_cc = {}


def convert(text, mode):
    """opencc 轉換；沒有安裝就原樣回傳。"""
    if mode not in _cc:
        try:
            from opencc import OpenCC
            _cc[mode] = OpenCC(mode).convert
        except Exception:
            _cc[mode] = lambda s: s
    return _cc[mode](text)


def to_traditional(lines):
    """整首沒有日文假名才轉，只換字形、不換用詞，避免改到歌詞。"""
    body = "".join(t for _, t in lines)
    if KANA.search(body) or not HAN.search(body):
        return lines
    return [(s, convert(t, "s2tw")) for s, t in lines]


def norm(text):
    """比對用：全形轉半形、繁轉簡、只留文字。"""
    text = convert(unicodedata.normalize("NFKC", text or "").lower(), "t2s")
    return re.sub(r"[\W_]+", "", text)


def parse_lrc(text):
    """解析 LRC 或純文字。回傳 [(秒數或 None, 文字)]，依時間排序。"""
    rows, plain, offset = [], [], 0.0
    for raw in (text or "").replace("\r", "\n").split("\n"):
        line = WORD_TAG.sub("", raw.strip().lstrip("\ufeff"))
        m = re.match(r"\[offset:\s*([+-]?\d+)\s*\]", line, re.I)
        if m:
            offset = int(m.group(1)) / 1000.0
            continue
        times = []
        while True:
            m = TIME_TAG.match(line)
            if not m:
                break
            frac = m.group(3) or "0"
            times.append(int(m.group(1)) * 60 + int(m.group(2)) + int(frac) / 10.0 ** len(frac))
            line = line[m.end():].lstrip()
        if not times and re.match(r"\[[a-z#]+:.*\]$", line, re.I):
            continue
        body = re.sub(r"\s+", " ", line).strip()
        if times:
            rows += [(t - offset, body) for t in times]
        elif body:
            plain.append((None, body))
    if rows:
        rows.sort(key=lambda r: r[0])
        return [(max(t, 0.0), b) for t, b in rows if b]
    return plain


def clean(lines, title="", artist=""):
    """拿掉作詞作曲、製作人名單、「歌手 - 歌名」標頭這類不會唱出來的行。"""
    nt = norm(re.sub(r"[(（\[].*", "", title)) or norm(title)
    singers = [norm(a) for a in re.split(r"[、,/&;]| - ", artist) if norm(a)]
    out = []
    for i, (t, body) in enumerate(lines):
        if CREDIT.match(body) or JUNK.search(body) or not re.search(r"\w", body):
            continue
        n = norm(body)
        if i < 4 and nt and nt in n and (any(a in n for a in singers) or n == nt and i == 0 and len(lines) > 8):
            continue
        out.append((t, body))
    return out


def guess_song(video_title, uploader="", track="", artist=""):
    """從影片標題猜歌名與歌手。猜錯沒關係，後面會用實際歌聲再驗一次。"""
    if track:
        return track, (artist or uploader or "").split(",")[0].strip()
    t = unicodedata.normalize("NFKC", video_title)
    t = re.sub(r"(?i)\b(feat|ft)\.?\s.*?(?=[\[\](){}【】《》「」『』|-]|$)", " ", t)
    singer = ""
    m = re.search(r"[《「『【\[]([^》」』】\]]{1,60})[》」』】\]]", t)
    while m and not strip_noise(m.group(1)):  # [Official MV] 這種括號不是歌名
        t = t[:m.start()] + " " + t[m.end():]
        m = re.search(r"[《「『【\[]([^》」』】\]]{1,60})[》」』】\]]", t)
    if m:
        name, before = strip_noise(m.group(1)), strip_noise(t[:m.start()])
        if before:
            return name, before.strip(" -")
        after = strip_noise(re.sub(r"\(.*?\)", " ", t[m.end():]))
        parts = [p for p in re.split(r"\s+-\s+|\s*[|/]\s*", after) if p.strip(" -")]
        if " - " in name:
            a, b = name.split(" - ", 1)
            return b, a
        return (name, parts[0].strip(" -")) if parts else (name, singer)
    t = re.sub(r"\(([^)]*)\)", lambda k: " " if not strip_noise(k.group(1)) else k.group(0), t)
    parts = [strip_noise(p) for p in re.split(r"\s+[-–—]\s+|\s*[|]\s*|-(?=[\u3400-\u9fff])|(?<=[\u3400-\u9fff])-", t)]
    parts = [p for p in parts if p]
    if len(parts) >= 2:
        return parts[1], parts[0]
    return (parts[0] if parts else video_title), singer


def strip_noise(s):
    s = NOISE.sub(" ", s)
    s = re.sub(r"\(\s*\)|\[\s*\]|#\S+", " ", s)
    return re.sub(r"\s+", " ", s).strip(" -–—|/·,.~!:")


def _variants(s):
    """「晴天 Sunny Day」→ 整串、只有中文、只有英文。"""
    s = strip_noise(re.sub(r"\(.*?\)", " ", s)) or s
    out = [s]
    han = " ".join(re.findall(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3][\w\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]*", s))
    han = re.sub(r"(?<=[\u3400-\u9fff])[A-Za-z].*$", "", han).strip()
    if han and han != s:
        out.append(han)
        lat = " ".join(re.findall(r"[A-Za-z0-9'.&]+", s))
        if len(lat) > 2:
            out.append(lat)
    return out


# ---------- 來源 ----------

def _get(url, data=None, headers=None, timeout=15):
    h = {"User-Agent": "KTVGenerator/1.0 (personal karaoke tool)"}
    h.update(headers or {})
    body = urllib.parse.urlencode(data).encode() if data else None
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _patient(url, data=None, headers=None):
    """對方說太快（429）就等一下再試。"""
    for wait in (1.5, 4, None):
        try:
            return _get(url, data, headers)
        except urllib.error.HTTPError as e:
            if e.code != 429 or wait is None:
                raise
            time.sleep(wait)


def search_lrclib(title, artist):
    q = {"track_name": title, "artist_name": artist} if artist else {"q": title}
    out = []
    for row in _patient("https://lrclib.net/api/search?" + urllib.parse.urlencode(q))[:20]:
        body = row.get("syncedLyrics") or row.get("plainLyrics")
        if not body or row.get("instrumental"):
            continue
        out.append(Lyrics("LRCLIB", row.get("trackName") or "", row.get("artistName") or "", parse_lrc(body),
                          float(row.get("duration") or 0), bool(row.get("syncedLyrics"))))
    return out


def search_kugou(title, artist, limit=4):
    data = _patient("https://mobileservice.kugou.com/api/v3/search/song?" + urllib.parse.urlencode(
        {"format": "json", "keyword": (artist + " " + title).strip(), "page": 1, "pagesize": 10}))
    songs = ((data.get("data") or {}).get("info") or [])
    want = norm(title)
    songs.sort(key=lambda s: norm(s.get("songname")) != want)
    out = []
    for s in songs[:limit]:
        ms = int(s.get("duration") or 0) * 1000
        found = _patient("https://krcs.kugou.com/search?" + urllib.parse.urlencode(
            {"ver": 1, "man": "yes", "client": "mobi", "keyword": "", "duration": ms, "hash": s.get("hash") or ""}))
        for c in (found.get("candidates") or [])[:1]:
            d = _patient("https://lyrics.kugou.com/download?" + urllib.parse.urlencode(
                {"ver": 1, "client": "pc", "id": c["id"], "accesskey": c["accesskey"], "fmt": "lrc", "charset": "utf8"}))
            rows = parse_lrc(base64.b64decode(d.get("content") or "").decode("utf-8", "replace"))
            out.append(Lyrics("酷狗音樂", s.get("songname") or "", s.get("singername") or "", rows, ms / 1000.0,
                              bool(rows and rows[0][0] is not None)))
    return out


SOURCES = {"LRCLIB": search_lrclib, "酷狗音樂": search_kugou}


def queries(title, artist):
    """由最可能到最不可能的查詢組合。"""
    t, a = _variants(title), _variants(artist) if artist else [""]
    han_first = lambda v: sorted(v, key=lambda s: (not HAN.search(s) or bool(re.search("[A-Za-z]", s)), len(s)))
    t, a = han_first(t), han_first(a)
    q = [(t[0], a[0]), (t[0], "")] + [(x, y) for x in t for y in a]
    if artist:  # 標題常見「歌名 - 歌手」與「歌手 - 歌名」兩種寫法，反過來也查
        q += [(a[0], t[0])]
    elif " " in t[0]:  # 「江蕙 家後」
        x, y = t[0].split(" ", 1)
        q += [(y, x), (x, y)]
    return list(dict.fromkeys(q))


def search(title, artist="", duration=0.0, context="", log=lambda s: None):
    """查所有來源，依「像不像這首歌」排序。context 是影片標題等可佐證的文字。"""
    qs = queries(title, artist)

    def one(fn):
        got, err, answered = [], None, False
        for t, a in qs[:7]:
            try:
                got += fn(t, a)
                answered = True
            except Exception as e:
                err = e
                if not answered and got == []:
                    break
            good = [c for c in rank(list(got), title, artist, duration, context) if c.synced and c.rank >= 6.5]
            if len(good) >= 3:
                break
        return got, err, answered
    found, ok = [], False
    with concurrent.futures.ThreadPoolExecutor(len(SOURCES)) as ex:
        for name, f in [(n, ex.submit(one, fn)) for n, fn in SOURCES.items()]:
            got, err, answered = f.result()
            found += got
            ok = ok or answered
            if err:
                log("歌詞來源「%s」沒有回應：%s" % (name, err))
    if not ok:
        raise OSError("歌詞網站都連不上")
    return rank(found, title, artist, duration, context)


def rank(found, title, artist, duration, context):
    ctx = norm(" ".join([title, artist, context]))
    wants = [norm(v) for v in _variants(title) + (_variants(artist) if artist else [])]
    seen, out = set(), []
    for c in found:
        c.lines = to_traditional(clean(c.lines, c.title, c.artist))
        if len(c.lines) < 4:
            continue
        key = norm(c.text())
        if key in seen:
            continue
        seen.add(key)
        name = norm(re.sub(r"[(（\[].*", "", c.title)) or norm(c.title)
        like = max([difflib.SequenceMatcher(None, name, w).ratio() for w in wants if w] or [0])
        r = 3.0 * like
        if name and name in ctx:
            r += 1.0
        singers = [norm(x) for x in re.split(r"[、,/&;]|\bfeat\.?", c.artist) if norm(x)]
        singer_ok = any(s in ctx for s in singers)
        if singer_ok:
            r += 2.0
        if duration and c.duration:
            r += max(0.0, 1.5 - abs(c.duration - duration) / 10.0)
        if c.synced:
            r += 0.7
        for word in VERSION.findall(c.title):   # 現場版、混音版通常不是使用者要的那一版
            if norm(word) not in ctx:
                r -= 1.0
                break
        c.rank, c.same = r, singer_ok and (like > 0.8 or bool(name) and name in ctx)
        out.append(c)
    out.sort(key=lambda c: -c.rank)
    return out
