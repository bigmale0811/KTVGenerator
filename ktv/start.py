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
    return out


def update():
    """不開介面直接更新，自動測試用。"""
    from . import update as u
    plan = u.check()
    if not plan:
        return {"version": u.local()["version"], "updated": False}
    u.download(plan)
    u.install(plan)
    return {"version": plan.version, "updated": True, "bytes": plan.size, "parts": [p["name"] for p in plan.parts]}
