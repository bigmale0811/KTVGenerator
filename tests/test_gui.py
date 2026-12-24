"""介面流程檢查：用假的背景工作代替真正的去人聲。沒有螢幕時自動略過。"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ["KTV_DATA"] = tempfile.mkdtemp(prefix="ktvgui")

FAKE = r'''
import json, os, sys, time
d = sys.argv[2]
j = json.load(open(d + "/job.json", encoding="utf-8"))
f = open(d + "/events.jsonl", "a", encoding="utf-8")
def e(x):
    f.write(json.dumps(x) + "\n"); f.flush()
s = j["source"]
if s.endswith("bad"):
    e({"error": "下載失敗"}); sys.exit()
if s.endswith("crash"):
    os._exit(3)
if s.endswith("slow"):
    e({"stage": "separate", "p": 0.1, "msg": ""}); time.sleep(60)
for st in ("download", "lyrics", "separate", "export", "align"):
    for k in range(3):
        e({"stage": st, "p": k / 2, "msg": ""})
rows = [[1.5, "第一句", True], [None, "第二句", False], [70.25, "第三句", False]]
e({"done": dict(title="歌", artist="人", name="人 - 歌", speed=1.5, files=dict(vocal="a.mp3", inst="b.mp3"),
                candidates=[dict(label="甲"), dict(label="乙")],
                lyrics=dict(status="ok", rows=rows, source="甲", index=j.get("choice") or 0))})
'''


class Window(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as e:
            raise unittest.SkipTest("沒有螢幕：%s" % e)
        from ktv import gui
        folder = tempfile.mkdtemp(prefix="ktvfake")
        with open(os.path.join(folder, "KTVGenerator.py"), "w", encoding="utf-8") as f:
            f.write(FAKE)
        gui.APP_DIR = folder
        cls.app = gui.App()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def go(self, source, wait=True):
        a = self.app
        a.set_entry(a.entry, source)
        a.start()
        t = time.time()
        while wait and a.proc and time.time() - t < 30:
            a.update()
            time.sleep(0.02)
        return a.l_msg.cget("text")

    def test_flow(self):
        a = self.app
        self.assertIn("貼上", self.go(""))
        self.assertIn("網址", self.go("hello"))
        a.set_level("fine")
        self.assertIn("完成", self.go("https://x/ok"))
        self.assertEqual(a.cfg["speed"], {"fine": 1.5})
        text = a.box.get("1.0", "end")
        self.assertIn("00:01.50", text)
        self.assertIn("01:10.25", text)
        a.choose(a.names[1])
        while a.proc:
            a.update()
            time.sleep(0.02)
        self.assertEqual(a.pick_lyr.get(), "2. 乙")

    def test_errors(self):
        self.assertEqual(self.go("https://x/bad"), "下載失敗")
        self.assertIn("意外結束", self.go("https://x/crash"))

    def test_cancel(self):
        a = self.app
        self.go("https://x/slow", wait=False)
        p = a.proc
        t = time.time()
        while time.time() - t < 2:
            a.update()
            time.sleep(0.02)
        a.cancel()
        self.assertIsNotNone(p.poll())
        self.assertIn("取消", a.l_msg.cget("text"))


if __name__ == "__main__":
    unittest.main()
