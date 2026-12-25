"""播放器與 .lrc 讀寫。"""
import os
import sys
import tempfile
import time
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ktv import lrcfile, lyrics, paths, player  # noqa: E402


class Play(unittest.TestCase):
    def setUp(self):
        self.p = player.Player(player.Silent)
        n = np.arange(2 * player.SR) % 20000 + 1
        self.p.load({"vocal": np.stack([n, n], 1).astype("<i2"), "inst": np.stack([-n, -n], 1).astype("<i2")[:-7]}, "vocal")

    def tearDown(self):
        self.p.unload()

    def heard(self):
        return np.frombuffer(b"".join(self.p.out.log), "<i2").reshape(-1, 2)[:, 0].astype(int)

    def test_position(self):
        self.p.play(0.5)
        t = time.perf_counter()
        time.sleep(0.3)
        self.assertAlmostEqual(self.p.pos(), 0.5 + time.perf_counter() - t, delta=0.08)
        x = self.heard()
        k = np.arange(300, len(x))
        self.assertTrue((x[300:] == (k + player.SR // 2) % 20000 + 1).all())     # 送出去的聲音沒有漏也沒有重複
        self.p.switch("inst")
        self.assertAlmostEqual(self.p.pos(), 0.5 + time.perf_counter() - t, delta=0.08)
        self.assertLess(self.heard()[300], 0)
        self.p.pause()
        at = self.p.pos()
        time.sleep(0.05)
        self.assertEqual(self.p.pos(), at)
        self.p.seek(1.8)
        self.assertFalse(self.p.playing)
        self.p.play()
        time.sleep(0.5)
        self.assertFalse(self.p.playing)            # 播到底自己停
        self.assertAlmostEqual(self.p.pos(), 2.0, delta=0.01)
        self.p.play()                               # 到底了再按就從頭
        self.assertLess(self.p.pos(), 0.1)

    def test_device_lost(self):
        def broken(data):
            raise paths.UserError("被拔掉了")
        self.p.play()
        with self.p.lock:
            self.p.out.write = broken
        time.sleep(0.3)
        self.assertFalse(self.p.playing)
        self.assertIn("被拔掉", self.p.error)
        self.p.play()
        self.assertEqual(self.p.error, "")


class Lrc(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="ktvlrc")

    def put(self, name, text="", enc="utf-8"):
        p = os.path.join(self.d, name)
        with open(p, "w", encoding=enc) as f:
            f.write(text)
        return p

    def read(self, p):
        with open(p, encoding="utf-8") as f:
            return f.read()

    def test_find(self):
        for n in ("甲 (有人聲).mp3", "甲 (無人聲).mp3", "甲 (留和聲).m4a", "乙.mp3"):
            self.put(n)
        for n in ("甲 (有人聲).lrc", "甲 (留和聲).lrc"):
            self.put(n, "[ti:甲]\n[ar:人]\n[00:01.00]啊\n")
        self.put("甲 (無人聲).lrc", "[00:01.00]不一樣\n")
        self.put("乙.lrc", "[00:02.00]舊檔\n", "cp950")
        f = lrcfile.find_song(os.path.join(self.d, "甲 (留和聲).m4a"))
        self.assertEqual({k: os.path.basename(v) for k, v in f["files"].items()},
                         dict(vocal="甲 (有人聲).mp3", inst="甲 (留和聲).m4a", lrc_vocal="甲 (有人聲).lrc", lrc_inst="甲 (留和聲).lrc"))
        self.assertEqual((f["name"], f["title"], f["artist"], f["rows"]), ("甲", "甲", "人", [[1.0, "啊", True]]))
        f = lrcfile.find_song(os.path.join(self.d, "甲 (無人聲).lrc"))
        self.assertNotIn("lrc_vocal", f["files"])       # 歌詞不同的那份不會被一起改到
        f = lrcfile.find_song(os.path.join(self.d, "乙.lrc"))
        self.assertEqual((sorted(f["files"]), f["rows"][0][1]), (["lrc_vocal", "vocal"], "舊檔"))

    def test_redo_keeps_my_times(self):
        auto = "[ti:甲]\n[00:01.00]啊\n[00:02.00]喔\n"
        p = self.put("甲 (有人聲).lrc", auto)
        self.assertFalse(lrcfile.replace(p, auto))      # 沒調過就直接換新的
        lrcfile.save([p], [[1.0, "啊", True], [2.4, "喔", "mine"]])
        self.assertTrue(lrcfile.replace(p, auto.replace("01.00", "01.10")))
        self.assertIn("[00:02.40]喔", self.read(p))
        self.assertEqual(lrcfile.original([p])[0][0], 1.1)
        self.assertFalse(lrcfile.replace(p, "[00:01.00]別首\n"))
        self.assertEqual(self.read(p), "[00:01.00]別首\n")
        self.assertIn("[00:02.40]喔", self.read(os.path.join(self.d, "甲 (有人聲) 我調過的.lrc")))
        self.assertIsNone(lrcfile.original([p]))

    def test_redo_in_pipeline(self):
        import json
        from unittest import mock

        from ktv import pipeline
        for n, o in (("job.json", dict(mode="full", out=self.d, source="x")),
                     ("state.json", dict(name="甲", title="甲", artist="", duration=9, files={}))):
            self.put(n, json.dumps(o))
        cand = dict(label="網路", lines=[(1, "啊"), (2, "沒唱"), (3, "喔")], rank=1, duration=9, synced=True)
        out = (cand, [(1.0, 2.0, True), None, (3.0, 4.0, False)], "ok")

        def do():
            job = pipeline.Job(self.d, lambda e: None)
            job.state["candidates"] = [cand]
            with mock.patch.multiple(pipeline, mono16k=lambda p: None, pick=lambda *a, **k: out), \
                    mock.patch.object(pipeline.np, "load", lambda p: None):
                self.put("emissions.npy")
                job.time_lyrics()
            return job.state
        f = do()["files"]
        paths_ = [f["lrc_vocal"], f["lrc_inst"]]
        lrcfile.save(paths_, [[1.0, "啊", True], [3.3, "喔", "mine"]])
        os.remove(paths_[1])                            # 例如這次改做另一種伴奏，那份還沒有歌詞
        os.remove(paths_[1] + lrcfile.BACKUP)
        s = do()
        self.assertEqual([r[0] for r in s["lyrics"]["rows"]], [1.0, None, 3.3])
        for p in paths_:
            self.assertIn("[00:03.30]喔", self.read(p))
            self.assertEqual(lrcfile.original([p])[1][0], 3.0)

    def test_stamp(self):
        for t in (0, 59.996, 61.005, 3599.99, 6000.5):
            self.assertAlmostEqual(lyrics.parse_lrc(lrcfile.stamp(t) + "x")[0][0], t, delta=0.006)


if __name__ == "__main__":
    unittest.main()
