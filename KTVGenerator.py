"""KTV 伴奏產生器。點兩下開啟介面；--worker 是介面自己呼叫的背景工作。"""
import multiprocessing
import os
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    if len(sys.argv) >= 3 and sys.argv[1] == "--worker":
        from ktv.worker import main
        code = main(sys.argv[2])
        sys.stdout.flush() if sys.stdout else None
        os._exit(code)
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":  # 打包後檢查字典檔都有帶到
        import json
        from ktv import lyrics, romanize
        out = {"cc": lyrics.convert("听见", "s2tw")}
        for k, t in (("zh", "你好"), ("nan", "你好"), ("yue", "你好"), ("ja", "今日はいい天気"), ("other", "Café мир 사랑")):
            try:
                out[k] = romanize.romanize(t, k)
            except Exception as e:
                out[k] = repr(e)
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        os._exit(0)
    from ktv.gui import main
    main()
