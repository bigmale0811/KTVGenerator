"""把歌詞轉成對時間用的拼音字母。這一步只看歌詞文字，不聽也不猜歌手唱了什麼。"""
import re
import unicodedata

HAN = re.compile(r"[\u3400-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")
LETTERS = re.compile(r"[^a-z']+")
DIGIT_EN = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
DIGIT_ZH = "零一二三四五六七八九"


def _latin(text):
    try:
        from anyascii import anyascii
        text = anyascii(text)
    except ImportError:
        text = unicodedata.normalize("NFKD", text)
    return LETTERS.sub(" ", text.lower()).split()


def _split(text):
    """拆成連續漢字段與其他段。"""
    return re.findall(r"[\u3400-\u9fff]+|[^\u3400-\u9fff]+", text)


def _mandarin(run):
    from pypinyin import lazy_pinyin
    return [s.replace("ü", "u").replace("v", "u") for s in lazy_pinyin(run, errors="ignore")]


def _cantonese(run):
    import ToJyutping
    return [re.sub(r"\d", "", (j or "").split(" ")[0]) for _, j in ToJyutping.get_jyutping_list(run)]


_tb = []


def _taiwanese(run):
    if not _tb:
        from taibun import Converter
        _tb.append(Converter(system="Tailo", format="strip", punctuation="none", sandhi="none"))
    words = re.split(r"[\s-]+", _tb[0].get(run))
    # 送氣的 h 與鼻音 nn 對聲學模型是雜訊
    return [re.sub(r"nn$|nnh$", "n", w) for w in _latin(" ".join(words))]


_ja = []
_YOUON = dict(zip("キギニヒビピミリシチジ", ("ky", "gy", "ny", "hy", "by", "py", "my", "ry", "sh", "ch", "j")))


def _japanese(text):
    if not _ja:
        from janome.tokenizer import Tokenizer
        _ja.append(Tokenizer())
    out = []
    for tok in _ja[0].tokenize(text):       # phonetic 是實際唸法，例如助詞「は」唸 ワ
        kana = tok.phonetic if tok.phonetic != "*" else "".join(
            chr(ord(c) + 0x60) if "\u3041" <= c <= "\u3096" else c for c in tok.surface)
        kana = re.sub("([%s])([ャュョ])" % "".join(_YOUON),
                      lambda m: _YOUON[m.group(1)] + "auo"["ャュョ".index(m.group(2))], kana)
        out += _latin(kana)
    return out


READERS = {"zh": _mandarin, "yue": _cantonese, "nan": _taiwanese}
NAMES = {"zh": "國語", "yue": "粵語", "nan": "台語", "ja": "日語", "other": "其他"}


def readings(lines):
    """這首歌可能的唸法。漢字歌詞分不出國、台、粵語，所以三種都給，由歌聲決定。"""
    body = "".join(lines)
    if KANA.search(body):
        return ["ja"]
    return ["zh", "nan", "yue"] if HAN.search(body) else ["other"]


def romanize(line, lang):
    """回傳音節（或單字）清單，每個都只含 a-z 與 '。"""
    text = unicodedata.normalize("NFKC", line)
    if lang == "ja":
        return _japanese(text)
    han = lang in READERS
    text = re.sub(r"\d", lambda m: DIGIT_ZH[int(m.group())] if han else " %s " % DIGIT_EN[int(m.group())], text)
    out = []
    for part in _split(text):
        out += READERS[lang](part) if han and HAN.match(part) else _latin(part)
    return [w for w in (LETTERS.sub("", s.lower()).strip("'") for s in out) if w]
