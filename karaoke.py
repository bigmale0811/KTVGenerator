"""命令列版：和介面用同一套流程，方便排程或讓其他程式呼叫。

    python karaoke.py "<YouTube 網址 | 歌名 | 本機音檔>" [--level fast|standard|fine] [--out 資料夾]
"""
import argparse
import json
import os
import shutil
import sys
import tempfile

from ktv import paths
from ktv.separate import LEVELS, REMOVE

STAGE = {"download": "下載", "lyrics": "找歌詞", "separate": "去人聲", "export": "輸出", "align": "對時間"}


def main():
    ap = argparse.ArgumentParser(description="一首歌 → 有人聲／無人聲音檔與對好時間的歌詞")
    ap.add_argument("source", help="YouTube 網址、歌名，或電腦裡的音檔")
    ap.add_argument("--level", choices=list(LEVELS), default="standard", help="精細度")
    ap.add_argument("--remove", choices=list(REMOVE), default="all",
                    help="all 全部人聲、lead 只去主唱、male 只去男聲、female 只去女聲")
    ap.add_argument("--format", choices=["mp3", "m4a"], default="mp3")
    ap.add_argument("--out", default=paths.default_output())
    ap.add_argument("--title", default="", help="歌名（不填就從影片標題判斷）")
    ap.add_argument("--artist", default="", help="歌手")
    ap.add_argument("--lyrics-file", help="自己準備的歌詞，一行一句")
    ap.add_argument("--no-lyrics", action="store_true", help="不做歌詞")
    a = ap.parse_args()
    from ktv.download import is_url
    from ktv.pipeline import Job
    src = a.source if os.path.isfile(a.source) or is_url(a.source) else "ytsearch1:" + a.source
    text = open(a.lyrics_file, encoding="utf-8-sig").read() if a.lyrics_file else ""
    work = tempfile.mkdtemp(prefix="ktv_")
    last = [None]

    def emit(ev):
        if "stage" in ev:
            now = (ev["stage"], int(ev["p"] * 10))
            if now != last[0] or ev.get("msg"):
                last[0] = now
                print("%s %3d%% %s" % (STAGE[ev["stage"]], ev["p"] * 100, ev.get("msg", "")), flush=True)
        elif "log" in ev:
            print(ev["log"], flush=True)
    try:
        with open(os.path.join(work, "job.json"), "w", encoding="utf-8") as f:
            json.dump(dict(mode="full", source=src, level=a.level, remove=a.remove, out=os.path.abspath(a.out), title=a.title,
                           artist=a.artist, format=a.format, lyrics_text=text, no_lyrics=a.no_lyrics), f)
        s = Job(work, emit).run()
        for p in s["files"].values():
            print("OUTPUT: " + p)
        if s["lyrics"].get("reason"):
            print("LYRICS: " + s["lyrics"]["reason"])
        elif s["lyrics"]["source"]:
            print("LYRICS: %s（%s）" % (s["lyrics"]["source"], s["lyrics"]["status"]))
    except paths.UserError as e:
        sys.exit("FAILED: %s" % e)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
