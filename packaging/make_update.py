"""替打包好的程式產生檔案清單與分批更新檔。
用法: python make_update.py <程式資料夾> <更新檔輸出資料夾> <版本說明檔>"""
import hashlib
import json
import os
import re
import sys
import zipfile

GROUPS = (                                  # 依序比對；一起變動的放同一批
    ("app", r"_internal/(app|assets)/|[^/]+\.(txt|md)$"),
    ("exe", r"KTVGenerator\.exe$"),
    ("torch", r"_internal/torch"),
    ("words", r"_internal/(janome|pypinyin|opencc|taibun|ToJyutping|anyascii)/"),
    ("ffmpeg", r"tools/(av|sw|ff|postproc)|tools/FFMPEG"),
    ("deno", r"tools/deno"),
    ("ytdlp", r"tools/yt-dlp"),
    ("libs", r""),
)


def main(top, out, notes):
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(top, "_internal", "app", "ktv", "__init__.py"), encoding="utf-8") as f:
        version = re.search(r'__version__ = "([\d.]+)"', f.read()).group(1)
    groups = {g: {} for g, _ in GROUPS}
    for folder, dirs, files in os.walk(top):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(folder, name)
            rel = os.path.relpath(path, top).replace(os.sep, "/")
            if rel == "manifest.json" or rel.startswith("_update/"):
                continue
            with open(path, "rb") as f:
                data = f.read()
            group = next(g for g, pat in GROUPS if re.match(pat, rel))
            groups[group][rel] = [len(data), hashlib.sha256(data).hexdigest()]
    parts = []
    for g, files in groups.items():
        files = dict(sorted(files.items()))
        name = "%s-%s.zip" % (g, hashlib.sha256(json.dumps(files).encode()).hexdigest()[:16])
        path = os.path.join(out, name)      # 檔名由內容決定，內容沒變就是同一個檔
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for rel in files:
                with open(os.path.join(top, rel), "rb") as f:
                    z.writestr(zipfile.ZipInfo(rel, (2020, 1, 1, 0, 0, 0)), f.read(), zipfile.ZIP_DEFLATED, 9)
        parts.append(dict(name=name, size=os.path.getsize(path), files=files))
        print("%-46s %7.1f MB %5d files" % (name, parts[-1]["size"] / 1e6, len(files)))
    with open(notes, encoding="utf-8-sig") as f:
        text = f.read().strip()
    with open(os.path.join(top, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(dict(format=1, version=version, notes=text, parts=parts), f, ensure_ascii=False)


if __name__ == "__main__":
    main(*sys.argv[1:4])
