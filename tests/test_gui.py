"""介面流程檢查：用假的背景工作代替真正的去人聲。沒有螢幕時自動略過。"""
import gc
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
        cls.app.player.make = gui.player.Silent

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()
        cls.app = None
        gc.collect()                        # 介面物件要在主執行緒回收，不然會卡住後面測試的執行緒

    def setUp(self):
        a = self.app
        a.kill()
        a.items, a.sel, a.cur = [], None, None
        a.cfg.pop("speeds", None)
        a.refresh()

    def settle(self, limit=40):
        t = time.time()
        while self.app.proc and time.time() - t < limit:
            self.app.update()
            time.sleep(0.02)

    def go(self, source, wait=True):
        a = self.app
        a.set_entry(a.entry, source)
        a.start()
        if wait:
            self.settle()
        return a.l_msg.cget("text")

    def test_sources(self):
        from ktv.gui import find_sources
        two = "看 https://youtu.be/aaa，還有https://www.youtube.com/watch?v=b&list=PL1\nhttps://youtu.be/aaa"
        self.assertEqual(find_sources(two)[0], ["https://youtu.be/aaa", "https://www.youtube.com/watch?v=b&list=PL1"])
        self.assertIn("播放清單", find_sources("https://www.youtube.com/playlist?list=PL1")[1])
        self.assertIn("網址", find_sources("hello")[1])

    def test_one(self):
        a = self.app
        self.assertIn("貼上", self.go(""))
        self.assertIn("網址", self.go("hello"))
        a.set_level("fine")
        a.set_remove("lead")
        self.assertIn("1 首完成", self.go("https://x/ok"))
        self.assertEqual(a.cfg["speeds"], {"fine/lead": 1.5})
        text = a.box.get("1.0", "end")
        self.assertIn("00:01.50", text)
        self.assertIn("01:10.25", text)
        a.choose(a.names[1])
        self.settle()
        self.assertEqual(a.pick_lyr.get(), "2. 乙")
        self.assertEqual(a.items[0].status, "done")

    def test_queue(self):
        a = self.app
        a.set_remove("all")
        self.go("https://x/1ok https://x/2bad https://x/3crash", wait=False)
        a.set_remove("female")
        self.go("https://x/4ok", wait=False)
        self.settle()
        self.assertEqual([i.status for i in a.items], ["done", "fail", "fail", "done"])
        self.assertEqual([i.remove for i in a.items], ["all"] * 3 + ["female"])
        self.assertIn("2 首完成，2 首沒做成", a.l_msg.cget("text"))
        a.select(a.items[1])
        self.assertEqual(a.l_lyr.cget("text"), "下載失敗")
        a.select(a.items[2])
        self.assertIn("意外結束", a.l_lyr.cget("text"))
        a.clear_done()
        self.assertEqual(len(a.items), 2)

    def test_stop_and_resume(self):
        a = self.app
        self.go("https://x/slow https://x/ok", wait=False)
        p = a.proc
        t = time.time()
        while time.time() - t < 2:
            a.update()
            time.sleep(0.02)
        a.cancel()
        self.assertIsNotNone(p.poll())
        self.assertEqual([i.status for i in a.items], ["stop", "wait"])
        self.go("")                         # 接著做剩下的
        self.assertEqual([i.status for i in a.items], ["stop", "done"])

    # ---- 播放與微調 ----

    def song(self, name="歌 - 甲", lines="[ti:甲]\n[00:01.00]一\n[00:03.00]二\n[00:05.00]三\n"):
        d = tempfile.mkdtemp(prefix="ktvsong")
        for tag in ("(有人聲)", "(無人聲)"):
            for ext, text in ((".mp3", "x"), (".lrc", lines)):
                with open(os.path.join(d, "%s %s%s" % (name, tag, ext)), "w", encoding="utf-8") as f:
                    f.write(text)
        return os.path.join(d, name + " (有人聲).mp3")

    def pump(self, sec=0.0, until=None):
        t = time.time()
        while time.time() - t < (sec or 8):
            self.app.update()
            if until and until():
                return
            time.sleep(0.01)
        self.assertFalse(until, "等太久")

    def test_play_and_adjust(self):
        from unittest import mock

        import numpy as np
        from ktv import gui
        a = self.app
        path = self.song()
        lrc = [path[:-3] + "lrc", path.replace("有人聲", "無人聲")[:-3] + "lrc"]
        read = lambda p: open(p, encoding="utf-8").read()  # noqa: E731
        before = read(lrc[0])
        with mock.patch.object(gui.player, "decode", lambda p: np.zeros((8 * 44100, 2), "<i2")):
            a.add_old([path])
            self.assertEqual([i.status for i in a.items], ["done"])
            a.add_old([lrc[1]])                             # 同一首不會重複加
            self.assertEqual(len(a.items), 1)
            a.toggle()
            self.pump(until=lambda: a.now == 0)             # 播到第一句就標出來
            self.assertGreaterEqual(a.player.pos(), 0.97)
            self.assertIn("now", a.inner.tag_names("1.0"))
            a.pick_track("伴奏")
            self.assertEqual(a.player.track, "inst")
            self.assertGreater(a.player.pos(), 0.9)         # 換版本時位置不變
            a.choose_line(1)
            self.assertAlmostEqual(a.player.pos(), 2.0, delta=0.6)
            a.nudge(-0.5)
            for p in lrc:
                self.assertEqual(read(p), before.replace("00:03.00", "00:02.50"))
                self.assertEqual(read(p + gui.lrcfile.BACKUP), before)
            a.player.pause()
            self.pump(until=lambda: a.player.playing)       # 改完自動再唱一次
            self.assertAlmostEqual(a.player.pos(), 1.5, delta=0.6)
            a.nudge(-9)                                     # 不能超過前一句
            self.assertIn("[00:01.01]二", read(lrc[1]))
            a.undo_edit()
            a.follow.select()
            a.nudge(0.5)
            a.follow.deselect()
            self.assertIn("[00:03.00]二\n[00:05.50]三", read(lrc[0]))
            a.player.seek(4.0)
            a.set_now()
            self.assertIn("[00:04.", read(lrc[0]))
            with mock.patch.object(gui.messagebox, "askyesno", lambda *x: True):
                a.restore()
            self.assertEqual([read(p) for p in lrc], [before] * 2)
            self.assertFalse(os.path.exists(lrc[0] + gui.lrcfile.BACKUP))
            self.assertEqual(a.l_time.cget("text"), "00:03.00")
            a.drop(a.items[0])
            self.assertFalse(a.player.playing)

    def test_cannot_save(self):
        from unittest import mock
        a = self.app
        path = self.song()
        a.add_old([path])
        a.sel.line = 1
        with mock.patch("os.replace", side_effect=PermissionError("使用中")):
            a.nudge(0.1)
        self.assertIn("存不進", a.l_edit.cget("text"))
        self.assertEqual(a.rows_now()[1][0], 3.0)

    def test_unsung_line_and_sound_error(self):
        from unittest import mock

        import numpy as np
        from ktv import gui
        a = self.app
        path = self.song()
        a.add_old([path])
        a.sel.state["lyrics"]["rows"].insert(2, [None, "沒唱到的", False])
        a.sel.rev += 1
        a.refresh()
        bad = mock.Mock(side_effect=gui.paths.UserError("找不到可以播放聲音的裝置"))
        with mock.patch.object(gui.player, "decode", lambda p: np.zeros((8 * 44100, 2), "<i2")):
            with mock.patch.object(gui.player.Silent, "open", bad):
                a.toggle()
                self.pump(until=lambda: "找不到" in a.l_edit.cget("text"))
            self.assertFalse(a.player.playing)
            a.choose_line(2)
            self.assertIn("沒聽到", a.l_edit.cget("text"))
            a.play_at(4.0)
            a.set_now()
            with open(path[:-3] + "lrc", encoding="utf-8") as f:
                self.assertRegex(f.read(), r"二\n\[00:04\.\d\d\]沒唱到的\n\[00:05")

    def test_update_banner(self):
        from unittest import mock
        from ktv import gui
        from ktv.paths import UserError
        a = self.app
        plan = mock.Mock(version="9.9.9", size=12e6, notes="多了某功能。\n細節")

        def pump(state):
            t = time.time()
            while time.time() - t < 5 and a.up_state != state:
                a.update()
                time.sleep(0.02)
            self.assertEqual(a.up_state, state)
        with mock.patch.multiple(gui.update, available=lambda: True, check=lambda: plan, install=mock.Mock(),
                                 restart=mock.Mock(), download=mock.Mock(side_effect=UserError("沒有下載完整"))) as _:
            a.check_update(True)
            pump("idle")
            self.assertIn("有新版 9.9.9，只要下載 12 MB。多了某功能。", a.l_new.cget("text"))
            a.load_update()
            pump("idle")
            self.assertIn("沒有下載完整", a.l_new.cget("text"))
            gui.update.download.side_effect = lambda p, f: f(0.5)
            a.load_update()
            pump("ready")
            a.proc = mock.Mock()
            a.finish_update()               # 還在做歌時不換檔
            self.assertFalse(gui.update.install.called)
            a.proc = None
            with mock.patch.object(a, "destroy"):
                a.finish_update()
            self.assertTrue(gui.update.install.called and gui.update.restart.called)
        a.bar_new.grid_forget()
        a.up_state = "idle"

    def test_remove_running(self):
        a = self.app
        self.go("https://x/slow https://x/ok", wait=False)
        a.drop(a.items[0])
        t = time.time()
        while time.time() - t < 10 and a.items[0].status != "done":
            a.update()
            time.sleep(0.02)
        self.assertEqual([i.status for i in a.items], ["done"])


if __name__ == "__main__":
    unittest.main()
