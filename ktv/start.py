"""依參數決定要開介面、做背景工作，還是檢查。"""
import json
import os
import sys


def main(args):
    if len(args) >= 2 and args[0] == "--worker":        # 介面自己呼叫的背景工作
        from .worker import main as work
        code = work(args[1])
        if sys.stdout:
            sys.stdout.flush()
        os._exit(code)
    if len(args) >= 2 and args[0] in ("--selftest", "--update"):
        try:
            out = selftest() if args[0] == "--selftest" else update()
        except Exception as e:
            out = {"error": repr(e)}
        with open(args[1], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        os._exit(1 if "error" in out else 0)
    from .gui import main as window
    window()


def selftest():
    """打包後檢查字典檔都有帶到。"""
    from . import __version__, lyrics, romanize
    out = {"version": __version__, "cc": lyrics.convert("听见", "s2tw")}
    for k, t in (("zh", "你好"), ("nan", "你好"), ("yue", "你好"), ("ja", "今日はいい天気"), ("other", "Café мир 사랑")):
        out[k] = romanize.romanize(t, k)
    out["sound"] = sound()
    return out


def sound():
    """用附的 ffmpeg 解一段聲音，再真的送到音效裝置；沒有裝置就回報原因。"""
    import tempfile
    import time
    import wave

    from . import player
    from .paths import UserError
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "a.wav")
        with wave.open(p, "wb") as w:
            w.setnchannels(2), w.setsampwidth(2), w.setframerate(player.SR)
            w.writeframes(bytes(player.SR * 4))
        x = player.decode(p)
    if len(x) != player.SR:
        return "解碼長度不對：%d" % len(x)
    p = player.Player()
    p.load({"vocal": x}, "vocal")
    try:
        p.play()
        time.sleep(0.5)
        at = p.pos()
        p.unload()
        return "ok" if 0.2 < at < 0.7 and not p.error else "位置不對：%.2f %s" % (at, p.error)
    except UserError as e:
        return str(e)


def update():
    """不開介面直接更新，自動測試用。"""
    from . import update as u
    plan = u.check()
    if not plan:
        return {"version": u.local()["version"], "updated": False}
    u.download(plan)
    u.install(plan)
    return {"version": plan.version, "updated": True, "bytes": plan.size, "parts": [p["name"] for p in plan.parts]}
