"""獨立的工作程序。介面用檔案看進度，按取消時直接結束這個程序，介面不會卡住。"""
import json
import os
import sys
import time
import traceback

from .paths import UserError


def main(folder):
    path = os.path.join(folder, "events.jsonl")
    log = open(os.path.join(folder, "log.txt"), "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or log  # 沒有主控台視窗時 stdout 是 None
    sys.stderr = sys.stderr or log
    out = open(path, "a", encoding="utf-8", buffering=1)

    def emit(ev):
        out.write(json.dumps(ev, ensure_ascii=False) + "\n")
        if "p" not in ev:
            log.write("%s %s\n" % (time.strftime("%H:%M:%S"), json.dumps(ev, ensure_ascii=False)[:500]))
    try:
        from .pipeline import Job
        emit({"done": Job(folder, emit).run()})
        return 0
    except UserError as e:
        emit({"error": str(e)})
    except MemoryError:
        emit({"error": "記憶體不夠。請關掉其他程式，或把精細度調低一級再試。"})
    except BaseException as e:
        log.write(traceback.format_exc())
        text = str(e)
        if "not enough memory" in text or "out of memory" in text.lower():
            text = "記憶體不夠。請關掉其他程式，或把精細度調低一級再試。"
        elif getattr(e, "errno", None) == 28:
            text = "硬碟空間不夠。"
        else:
            text = "發生沒預料到的錯誤：%s\n詳細紀錄在 %s" % (text[:300], os.path.join(folder, "log.txt"))
        emit({"error": text})
    return 1
