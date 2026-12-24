"""不需要模型和網路的檢查：python -m unittest discover tests"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ktv import align, lyrics, paths, romanize  # noqa: E402


class Lyric(unittest.TestCase):
    def test_parse(self):
        rows = lyrics.parse_lrc("[ti:x]\n[offset:500]\n[00:20.50][00:10]第二\n[00:01.250]<00:01.25>第一\n[00:30.00]\n")
        self.assertEqual(rows, [(0.75, "第一"), (9.5, "第二"), (20.0, "第二")])
        self.assertEqual(lyrics.parse_lrc("甲\n\n乙"), [(None, "甲"), (None, "乙")])

    def test_credits_removed(self):
        rows = [(0, "作词 : 某甲"), (1, "Produced by: X"), (2, "作曲/编曲：某乙"), (3, "Baby: come here"), (4, "作夢也想唱歌")]
        self.assertEqual([t for _, t in lyrics.clean(rows)], ["Baby: come here", "作夢也想唱歌"])

        rows = [(0, "某歌手 - 測試歌"), (1, "詞：某甲"), (9, "測試歌唱起來")] + [(10 + i, "啦啦啦") for i in range(9)]
        self.assertEqual(lyrics.clean(rows, "測試歌 (Live)", "某歌手")[0], (9, "測試歌唱起來"))

    def test_guess(self):
        for video, want in [("某歌手 Some One【測試歌 Test Song】-Official Music Video", ("測試歌 Test Song", "某歌手 Some One")),
                            ("[Official MV] 某歌手 - 測試歌", ("測試歌", "某歌手")),
                            ("《測試歌》某歌手 官方完整版MV", ("測試歌", "某歌手")),
                            ("某歌手 - 測試歌【KTV導唱字幕】", ("測試歌", "某歌手")),
                            ("Some Band - Test Song (Official Audio)", ("Test Song", "Some Band"))]:
            self.assertEqual(lyrics.guess_song(video), want)

    def test_name(self):
        self.assertEqual(paths.safe_name('a/b:c*?"<>| .'), "a b c")
        self.assertEqual(paths.safe_name("CON"), "_CON")
        self.assertEqual(paths.safe_name("..."), "song")


class Timing(unittest.TestCase):
    def setUp(self):
        self.lines = ["hello my darling friend", "the sun goes down again", "walking in the morning rain",
                      "walking in the morning rain", "good night to you"]
        lp = np.full((4000, 28), -9.0, np.float32)
        lp[:, 0] = -0.02
        pos, self.truth = 400, []
        for i, t in enumerate(self.lines):
            self.truth.append(pos * align.FRAME)
            for c in align.encode(t, "other"):
                lp[pos], lp[pos, c] = -6, -0.3
                pos += 6
            pos += 250
        self.lp = lp

    def test_text_only(self):
        got = align.fuse(align.align_text(self.lp, self.lines))
        for g, t in zip(got, self.truth):
            self.assertAlmostEqual(g[0], t, delta=0.03)

    def test_line_not_sung(self):
        lines = self.lines[:2] + ["zzz qqq xxx vvv jjj zzz"] + self.lines[2:]
        online = [t - 8 for t in self.truth[:2]] + [self.truth[1] - 5] + [t - 8 for t in self.truth[2:]]
        got = align.fuse(align.align_text(self.lp, lines), online)
        for g, t in zip(got[:2] + got[3:], self.truth):
            self.assertAlmostEqual(g[0], t, delta=0.05)

    def test_wrong_lyrics(self):
        from ktv import pipeline
        r = align.align_text(self.lp, self.lines)
        self.assertTrue(pipeline.matches(r))
        self.assertGreater(align.agreement(r, [t - 8 for t in self.truth]), 0.9)
        w = align.align_text(self.lp, ["zzz qqq xxx vvv jjj", "vvv xxx qqq zzz jjj", "jjj jjj zzz", "qqq xxx vvv"])
        self.assertFalse(pipeline.matches(w, [1, 5, 9, 13]))

    def test_same_title_other_singer(self):
        c = lyrics.Lyrics("x", "測試歌", "別人", [(i, "第%d句" % i) for i in range(9)], 200, True)
        d = lyrics.Lyrics("x", "测试歌", "某歌手", [(i, "另%d句" % i) for i in range(9)], 200, True)
        got = lyrics.rank([c, d], "測試歌", "某歌手", 200, "")
        self.assertEqual([(g.artist, g.same) for g in got], [("某歌手", True), ("別人", False)])

    def test_lrc(self):
        self.assertEqual(align.stamp(59.996), "[01:00.00]")
        self.assertEqual(align.to_lrc(["a", "b"], [(1.5, 2, True), None], "歌", "人"), "[ti:歌]\n[ar:人]\n[00:01.50]a\n")

    def test_readings(self):
        self.assertEqual(romanize.romanize("你好 520", "zh"), ["ni", "hao", "wu", "er", "ling"])
        self.assertEqual(romanize.readings(["さくら"]), ["ja"])
        self.assertEqual("".join(romanize.romanize("今日はちょっと Hello", "ja")), "kyowachottohello")


if __name__ == "__main__":
    unittest.main()
