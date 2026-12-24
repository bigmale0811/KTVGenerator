# PyInstaller: pyinstaller packaging/KTVGenerator.spec
import os
import re
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = os.path.dirname(SPECPATH)
datas = [(os.path.join(root, "assets", "icon.ico"), "assets")]
for pkg in ("customtkinter", "pypinyin", "opencc", "taibun", "ToJyutping", "anyascii", "demucs"):
    datas += collect_data_files(pkg)
# janome 的詞條以原始 .py 檔直接讀取，不經過 import；其餘照一般模組打包，兩邊不重複
BIG = r"entries_(compact|extra)\d$"
datas += [d for d in collect_data_files("janome", include_py_files=True) if re.search(BIG, os.path.basename(d[0])[:-3])]
janome = [m for m in collect_submodules("janome") if not re.search(BIG, m)]
# 自己的程式放在外面的 app 資料夾，更新時只要換這幾個小檔
datas += [(os.path.join(root, "ktv", f), "app/ktv") for f in sorted(os.listdir(os.path.join(root, "ktv"))) if f.endswith(".py")]
hidden = (["demucs.htdemucs", "demucs.hdemucs", "demucs.states"] + collect_submodules("numpy.core")
          + collect_submodules("omegaconf") + collect_submodules("ktv") + janome)
# 用不到的大套件（torch 自己的模組不要挑，少一個就可能在執行中途才出錯）
unused = ["matplotlib", "IPython", "pytest", "yt_dlp", "tensorboard", "pandas", "sklearn", "PyQt5", "scipy", "numba",
          "librosa", "PIL.AvifImagePlugin", "PIL._avif"]
a = Analysis([os.path.join(root, "KTVGenerator.py")], pathex=[root], datas=datas, hiddenimports=hidden, excludes=unused)
a.pure = [x for x in a.pure if x[0] != "ktv" and not x[0].startswith("ktv.") and not re.match(r"janome\.sysdic\." + BIG, x[0])]
# torch/bin 是編譯用的工具，執行時只用 torch/lib
a.binaries = [x for x in a.binaries if not x[0].replace("\\", "/").startswith("torch/bin/")]
a.datas = [x for x in a.datas if not x[0].replace("\\", "/").startswith("torch/bin/")]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="KTVGenerator", console=False,
          icon=os.path.join(root, "assets", "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="KTVGenerator")
