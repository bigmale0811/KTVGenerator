# PyInstaller: pyinstaller packaging/KTVGenerator.spec
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

root = os.path.dirname(SPECPATH)
datas = [(os.path.join(root, "assets", "icon.ico"), "assets")]
for pkg in ("customtkinter", "pypinyin", "opencc", "taibun", "ToJyutping", "anyascii", "demucs"):
    datas += collect_data_files(pkg)
datas += collect_data_files("janome", include_py_files=True)  # 字典以原始 .py 檔直接讀取
hidden = ["demucs.htdemucs", "demucs.hdemucs", "demucs.states"] + collect_submodules("numpy.core") + collect_submodules("omegaconf") + collect_submodules("ktv") + collect_submodules("janome")
a = Analysis([os.path.join(root, "KTVGenerator.py")], pathex=[root], datas=datas, hiddenimports=hidden,
             excludes=["matplotlib", "IPython", "pytest", "yt_dlp", "tensorboard", "pandas", "sklearn", "PyQt5"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="KTVGenerator", console=False,
          icon=os.path.join(root, "assets", "icon.ico"))
coll = COLLECT(exe, a.binaries, a.datas, name="KTVGenerator")
