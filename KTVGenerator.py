"""KTV 伴奏產生器的進入點。實際的程式都在 ktv 資料夾。"""
import multiprocessing
import os
import sys

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if getattr(sys, "frozen", False):
        import subprocess
        import ktv_swap
        sys.dont_write_bytecode = True
        if ktv_swap.undo(os.path.dirname(sys.executable)):  # 上次更新中斷過，還原後重開
            subprocess.Popen([sys.executable] + sys.argv[1:], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            os._exit(0)
        sys.path.insert(0, os.path.join(sys._MEIPASS, "app"))   # 打包時 ktv 放在外面，更新只要換幾個小檔
    else:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from ktv.start import main
    main(sys.argv[1:])
