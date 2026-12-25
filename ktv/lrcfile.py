"""讀寫 .lrc：開以前做好的歌、存微調過的時間、保留程式原本對的時間。"""
import os
import re

from .lyrics import parse_lrc

VOCAL_TAGS = ("(有人聲)",)
INST_TAGS = ("(無人聲)", "(留和聲)", "(去男聲)", "(去女聲)", "(karaoke)")
AUDIO = (".mp3", ".m4a")
BACKUP = ".原本"                            # 歌名 (有人聲).lrc.原本：第一次微調前的時間


def stamp(t):
    cs = int(round(max(t, 0.0) * 100))
    return "[%02d:%02d.%02d]" % (cs // 6000, cs // 100 % 60, cs % 100)


def read_text(path):
    with open(path, "rb") as f:
        data = f.read()
    for enc in ("utf-8-sig", "cp950", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def rows_of(path):
    """[[秒數, 文字, True]]，只有一般的 LRC 才有時間。"""
    try:
        return [[round(t, 2), s, True] for t, s in parse_lrc(read_text(path)) if t is not None]
    except OSError:
        return []


def texts(rows):
    return [r[1] for r in rows if r[0] is not None]


def write(path, body):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    os.replace(tmp, path)


def save(paths, rows):
    """把微調過的時間存回每個 .lrc。第一次存之前先留一份原本的；開頭的歌名、歌手照舊。"""
    lines = [stamp(r[0]) + r[1] for r in rows if r[0] is not None]
    for path in paths:
        head = []
        if os.path.exists(path):
            old = read_text(path)
            head = [x.strip() for x in old.splitlines() if re.match(r"\s*\[(?!offset)[a-z#]+:.*\]\s*$", x, re.I)]
            if not os.path.exists(path + BACKUP):
                write(path + BACKUP, old)
        write(path, "\n".join(head + lines) + "\n")


def original(paths):
    """程式原本對的時間；沒有微調過就回傳 None。"""
    for path in paths:
        if os.path.exists(path + BACKUP):
            return rows_of(path + BACKUP)
    return None


def restore(paths):
    for path in paths:
        if os.path.exists(path + BACKUP):
            os.replace(path + BACKUP, path)


def discard(path):
    """拿掉舊的 .lrc；你調過的就改名留著。"""
    if os.path.exists(path + BACKUP):
        n = 1
        while os.path.exists(path[:-4] + " 我調過的%s.lrc" % ("" if n == 1 else " %d" % n)):
            n += 1
        os.replace(path, path[:-4] + " 我調過的%s.lrc" % ("" if n == 1 else " %d" % n))
        os.remove(path + BACKUP)
    elif os.path.exists(path):
        os.remove(path)


def replace(path, body):
    """重做同一首歌時寫入新的 .lrc。你調過的時間不會不見：

    同一份歌詞、同一個版本的錄音就沿用你調的時間；不一樣就把你的那份改名留著。回傳有沒有沿用。
    """
    bak = path + BACKUP
    kept = False
    if os.path.exists(path) and os.path.exists(bak):
        mine, before = rows_of(path), rows_of(bak)
        now = [[t, s, True] for t, s in parse_lrc(body) if t is not None]
        if now and texts(before) == texts(mine) == texts(now) and \
                sorted(abs(a[0] - b[0]) for a, b in zip(before, now))[len(now) // 2] < 0.3:
            kept = True
        else:
            discard(path)
    if kept:
        write(bak, body)
    else:
        write(path, body)
    return kept


def find_song(path):
    """從選到的任一個檔（mp3、m4a、lrc）找出同一首歌的其他檔。

    回傳 dict(name, files, rows, title, artist)；files 的鍵和剛做好的歌一樣。
    """
    folder, base = os.path.split(os.path.abspath(path))
    stem = os.path.splitext(base)[0]
    tag = next((t for t in VOCAL_TAGS + INST_TAGS if stem.endswith(t)), "")
    name = stem[:len(stem) - len(tag)].strip()

    def find(t, exts):
        for e in exts:
            p = os.path.join(folder, (name + " " + t).strip() + e)
            if os.path.isfile(p):
                return p
        return None
    files = {}
    if not tag:                             # 不是這個程式做的檔名，就只看同名的 mp3 和 lrc
        pairs = (("vocal", "", AUDIO), ("lrc_vocal", "", (".lrc",)))
    else:
        inst = tag if tag in INST_TAGS else next((t for t in INST_TAGS if find(t, AUDIO)), INST_TAGS[0])
        pairs = (("vocal", VOCAL_TAGS[0], AUDIO), ("inst", inst, AUDIO),
                 ("lrc_vocal", VOCAL_TAGS[0], (".lrc",)), ("lrc_inst", inst, (".lrc",)))
    for key, t, exts in pairs:
        p = find(t, exts)
        if p:
            files[key] = p
    order = ("lrc_inst", "lrc_vocal") if tag in INST_TAGS else ("lrc_vocal", "lrc_inst")
    lrc = [k for k in order if k in files]
    rows = rows_of(files[lrc[0]]) if lrc else []
    for k in lrc[1:]:                       # 兩份歌詞不同就只改選到的那份
        if texts(rows_of(files[k])) != texts(rows):
            del files[k]
    text = read_text(files[lrc[0]]) if lrc else ""

    def head(k):
        m = re.search(r"^\s*\[%s:(.*)\]\s*$" % k, text, re.I | re.M)
        return m.group(1).strip() if m else ""
    return dict(name=name or stem, files=files, rows=rows, title=head("ti"), artist=head("ar"))
