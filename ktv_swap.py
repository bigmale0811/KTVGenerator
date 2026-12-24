"""換上新版檔案，換到一半出錯就整批換回來。執行檔和 ktv/update.py 都會用到，所以不依賴其他檔案。

執行中的 .exe、.dll 在 Windows 不能刪除或覆蓋，但可以改名，所以做法是：舊檔改名搬走 → 新檔改名搬進來。
全部都在程式資料夾裡的 _update 進行；下次開程式再清掉舊檔。
"""
import json
import os
import time

WORK = "_update"


def _journal(top):
    return os.path.join(top, WORK, "journal.json")


def _move(a, b):
    os.makedirs(os.path.dirname(b), exist_ok=True)
    for i in range(20):                     # 防毒軟體可能剛好在掃這個檔，等一下再試
        try:
            return os.rename(a, b)
        except PermissionError:
            if i == 19:
                raise
            time.sleep(0.15)


def apply(top, put, gone, last=()):
    """put：已經放在 _update/new 的新檔；gone：新版不再需要的檔；last：最後才換的檔。"""
    plan = {"old": "old-%d" % (time.time() * 1000), "put": [p for p in put if p not in last] + list(last),
            "gone": list(gone)}
    new, old = os.path.join(top, WORK, "new"), os.path.join(top, WORK, plan["old"])
    with open(_journal(top), "w", encoding="utf-8") as f:
        json.dump(plan, f)
        f.flush()
        os.fsync(f.fileno())
    try:
        for rel in plan["gone"] + plan["put"]:
            here = os.path.join(top, rel)
            if os.path.exists(here):
                _move(here, os.path.join(old, rel))
            if rel in plan["put"]:
                _move(os.path.join(new, rel), here)
    except BaseException:
        undo(top)
        raise
    os.remove(_journal(top))


def undo(top):
    """上次換檔沒有做完就全部還原。回傳有沒有做還原。"""
    try:
        with open(_journal(top), encoding="utf-8") as f:
            plan = json.load(f)
    except FileNotFoundError:
        return False
    except ValueError:                      # 紀錄還沒寫完就中斷，表示一個檔都還沒動
        os.remove(_journal(top))
        return False
    new, old = os.path.join(top, WORK, "new"), os.path.join(top, WORK, plan["old"])
    for rel in reversed(plan["gone"] + plan["put"]):
        here, before, after = (os.path.join(p, rel) for p in (top, old, new))
        if rel in plan["put"] and os.path.exists(here) and not os.path.exists(after):
            _move(here, after)
        if os.path.exists(before):
            _move(before, here)
    os.remove(_journal(top))
    return True
