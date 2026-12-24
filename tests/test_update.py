"""程式內更新：真的打包一份舊版和新版，用本機網址走完下載、核對、換檔、還原。"""
import functools
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "packaging")]
import ktv_swap  # noqa: E402
import make_update  # noqa: E402
from ktv import update  # noqa: E402


def make(top, version, files):
    files = dict({"_internal/app/ktv/__init__.py": '__version__ = "%s"\n' % version, "KTVGenerator.exe": "exe",
                  "_internal/lib.dll": "lib", "tools/deno.exe": "deno"}, **files)
    for rel, text in files.items():
        p = os.path.join(top, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)


def tree(top):
    out = {}
    for d, _, files in os.walk(top):
        for n in files:
            rel = os.path.relpath(os.path.join(d, n), top).replace(os.sep, "/")
            if not rel.startswith("_update"):
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    out[rel] = f.read()
    return out


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class Update(unittest.TestCase):
    def setUp(self):
        t = self.t = tempfile.mkdtemp(prefix="ktvup")
        self.app, self.new, self.web = (os.path.join(t, n) for n in ("程式 app", "new", "web"))
        with open(os.path.join(t, "notes"), "w", encoding="utf-8") as f:
            f.write("說明")
        make(self.app, "1.1.0", {"_internal/old.dll": "old", "_internal/app/ktv/a.py": "1"})
        make(self.new, "1.10.0", {"_internal/app/ktv/a.py": "2", "_internal/app/ktv/b/新.py": "3", "KTVGenerator.exe": "exe2"})
        with mock.patch("builtins.print"):
            make_update.main(self.app, os.path.join(t, "x"), os.path.join(t, "notes"))
            make_update.main(self.new, self.web, os.path.join(t, "notes"))
        shutil.copy(os.path.join(self.new, "manifest.json"), self.web)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=self.web))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d/" % self.srv.server_port
        self.p = mock.patch.multiple(update, APP_DIR=self.app, DATA_DIR=os.path.join(t, "data"), PART_URL=base,
                                     LIST_URL=base + "manifest.json", FROZEN=True)
        self.p.start()
        self.sleep = mock.patch("time.sleep")
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.p.stop()
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.t)

    def test_full(self):
        plan = update.check()
        self.assertEqual(sorted(p["name"].split("-")[0] for p in plan.parts), ["app", "exe", "libs"][:2])
        self.assertEqual(plan.gone, ["_internal/old.dll"])
        before = tree(self.app)
        update.download(plan)
        self.assertEqual(tree(self.app), before)            # 下載階段不動使用中的檔案
        update.install(plan)
        self.assertEqual(tree(self.app), tree(self.new))
        update.tidy()
        self.assertFalse(os.path.exists(os.path.join(self.app, "_update")))
        self.assertIsNone(update.check())

    def test_damaged_file_is_repaired(self):
        with open(os.path.join(self.app, "tools", "deno.exe"), "w") as f:
            f.write("dXno")                                 # 大小一樣、內容壞掉
        plan = update.check()
        update.download(plan)
        self.assertIn("deno", [p["name"].split("-")[0] for p in plan.parts])
        update.install(plan)
        self.assertEqual(tree(self.app), tree(self.new))

    def test_bad_download(self):
        plan = update.check()
        name = [p["name"] for p in plan.parts if p["name"].startswith("app")][0]
        for data in (b"not a zip", open(os.path.join(self.web, name), "rb").read()[:-40]):
            with open(os.path.join(self.web, name), "wb") as f:
                f.write(data)
            before = tree(self.app)
            with self.assertRaises(update.UserError):
                update.download(plan)
            self.assertEqual(tree(self.app), before)

    def test_wrong_content(self):
        plan = update.check()
        for p in plan.new["parts"]:
            for v in p["files"].values():
                v[1] = "0" * 64
        with self.assertRaises(update.UserError):
            update.download(plan)

    def test_unsafe_list(self):
        for rel in ("../x", "C:/x", "/x", "a/../../x", "a\\x", "_update/x", ""):
            self.assertFalse(update._safe(rel), rel)
        m = json.load(open(os.path.join(self.web, "manifest.json"), encoding="utf-8"))
        m["parts"][0]["files"]["../evil"] = [1, "0"]
        json.dump(m, open(os.path.join(self.web, "manifest.json"), "w", encoding="utf-8"))
        with self.assertRaises(update.UserError):
            update.check()

    def test_swap_fails_halfway(self):
        plan = update.check()
        update.download(plan)
        before, real = tree(self.app), os.rename
        for stop in range(1, 12):                           # 在每一步都試著中斷
            calls = [0]

            def flaky(a, b):
                calls[0] += 1
                if calls[0] == stop:
                    raise OSError("使用中")
                real(a, b)
            with mock.patch("os.rename", flaky):
                try:
                    update.install(plan)
                    break
                except update.UserError:
                    self.assertEqual(tree(self.app), before)
        self.assertGreater(stop, 5)
        self.assertEqual(tree(self.app), tree(self.new))

    def test_power_cut(self):
        plan = update.check()
        update.download(plan)
        before, real, calls = tree(self.app), os.rename, [0]

        def cut(a, b):
            calls[0] += 1
            if calls[0] == 4:
                raise SystemExit
            real(a, b)
        with mock.patch("os.rename", cut), mock.patch("ktv_swap.undo"):
            with self.assertRaises(SystemExit):
                update.install(plan)
        self.assertNotEqual(tree(self.app), before)
        self.assertTrue(ktv_swap.undo(self.app))            # 下次開程式時還原
        self.assertEqual(tree(self.app), before)
        self.assertFalse(ktv_swap.undo(self.app))
        update.install(plan)
        self.assertEqual(tree(self.app), tree(self.new))


if __name__ == "__main__":
    unittest.main()
