"""Karaoke maker: fetch a song from YouTube, remove the vocals, export mp3 or m4a.

Usage:
    python karaoke.py "<YouTube URL | search words | local audio file>" [--format mp3|m4a] [--out DIR] [--keep-vocals]

Output is the instrumental (vocals removed) audio track, plus a timed lyrics file (.lrc)
transcribed from the isolated vocals (machine transcription: expect some wrong words).
For personal use only; do not redistribute the output.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

DEFAULT_OUT = os.environ.get("KARAOKE_OUT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")


def run(cmd):
    print("> " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def safe_name(title):
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:80] or "song"


def units(text):
    """Split text into singable units: one per CJK character, one per latin/digit word."""
    return [u.lower() for u in re.findall(r"[぀-ヿ㐀-鿿가-힯]|[A-Za-z0-9']+", text)]


def stamp(seconds):
    m, sec = divmod(max(seconds, 0.0), 60)
    return "[%02d:%05.2f]" % (int(m), sec)


def align_lines(lyric_lines, heard):
    """Give each official lyric line a start time, using the timed units heard by the recogniser.

    heard: list of (unit, time). Matching runs of units become anchors; lines between anchors are
    placed by position, so wrong words from the recogniser still carry usable timing.
    """
    import difflib
    lunits, starts = [], []
    for line in lyric_lines:
        starts.append(len(lunits))
        lunits.extend(units(line))
    hunits = [u for u, _ in heard]
    points = [(0, 0)]
    sm = difflib.SequenceMatcher(None, lunits, hunits, autojunk=False)
    for blk in sm.get_matching_blocks():
        if blk.size >= 2:
            points.append((blk.a, blk.b))
            points.append((blk.a + blk.size - 1, blk.b + blk.size - 1))
    points.append((max(len(lunits) - 1, 0), max(len(hunits) - 1, 0)))
    points = sorted(set(points))
    out = []
    for line, li in zip(lyric_lines, starts):
        prev = max((p for p in points if p[0] <= li), default=points[0])
        nxt = min((p for p in points if p[0] >= li), default=points[-1])
        if nxt[0] == prev[0]:
            hi = prev[1]
        else:
            hi = prev[1] + (nxt[1] - prev[1]) * (li - prev[0]) / float(nxt[0] - prev[0])
        hi = int(round(min(max(hi, 0), len(heard) - 1)))
        out.append((heard[hi][1], line))
    matched = sum(blk.size for blk in sm.get_matching_blocks() if blk.size >= 2)
    return out, (matched / float(len(lunits)) if lunits else 0.0)


def fetch_synced(title, duration):
    """Look for ready-made synced lyrics in the public LRCLIB database. Returns LRC text or None."""
    import json
    import urllib.parse
    import urllib.request
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode({"q": title})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "karaoke-tool/0.2"})
        rows = json.load(urllib.request.urlopen(req, timeout=30))
    except Exception:
        return None
    for row in rows:
        if row.get("syncedLyrics") and duration and abs((row.get("duration") or 0) - duration) <= 3:
            return row["syncedLyrics"]
    return None


def write_lrc(vocals, target, lang, model_size, lyric_lines=None):
    """Write a timed .lrc. With lyric_lines the official text is used and only the timing is machine-made."""
    from faster_whisper import WhisperModel
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, info = model.transcribe(vocals, language=lang, beam_size=5, vad_filter=True,
                                      condition_on_previous_text=False, word_timestamps=True)
    convert = None
    if info.language == "zh":
        try:
            from opencc import OpenCC
            convert = OpenCC("s2twp").convert
        except Exception:
            convert = None
    heard, rows = [], []
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        if convert:
            text = convert(text)
        rows.append((seg.start, text))
        for w in (seg.words or []):
            wt = convert(w.word) if convert else w.word
            us = units(wt)
            for i, u in enumerate(us):
                heard.append((u, w.start + (w.end - w.start) * i / float(len(us))))
    ratio = None
    if lyric_lines and heard:
        rows, ratio = align_lines(lyric_lines, heard)
    with open(target, "w", encoding="utf-8") as f:
        f.write("\n".join(stamp(t) + text for t, text in rows) + "\n")
    return len(rows), ratio


def main():
    ap = argparse.ArgumentParser(description="YouTube song -> karaoke (vocals removed)")
    ap.add_argument("source", help="YouTube URL, or search words")
    ap.add_argument("--format", choices=["mp3", "m4a"], default="mp3")
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--keep-vocals", action="store_true", help="also save the vocal-only track as mp3")
    ap.add_argument("--no-lyrics", action="store_true", help="skip the timed lyrics (.lrc) file")
    ap.add_argument("--lyrics-file", default=None,
                    help="text file with the official lyrics, one line per sung line; only timing is machine-made")
    ap.add_argument("--lang", default=None, help="lyrics language code, e.g. zh, en, ja (default: auto-detect)")
    ap.add_argument("--whisper", default="medium", help="faster-whisper model size")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    work = tempfile.mkdtemp(prefix="karaoke_")
    try:
        duration = None
        if os.path.isfile(args.source):
            media = args.source
            name = safe_name(os.path.splitext(os.path.basename(media))[0])
        else:
            src = args.source if re.match(r"^https?://", args.source) else "ytsearch1:" + args.source
            ytdlp = [sys.executable, "-m", "yt_dlp", "--no-playlist", "--js-runtimes", "node"]
            meta = subprocess.run(
                ytdlp + ["--print", "%(title)s\n%(duration)s", "--skip-download", src],
                check=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
            ).stdout.strip().splitlines()
            title = meta[0]
            duration = float(meta[1]) if len(meta) > 1 and meta[1].replace(".", "").isdigit() else None
            name = safe_name(title)
            print("Title: " + title, flush=True)
            run(ytdlp + ["-f", "ba/b", "-o", os.path.join(work, "src.%(ext)s"), src])
            found = glob.glob(os.path.join(work, "src.*"))
            if not found:
                raise RuntimeError("download produced no file")
            media = found[0]

        wav = os.path.join(work, "song.wav")
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", media, "-vn", "-ac", "2", "-ar", "44100", wav])

        run([sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", "htdemucs", "-j", "1",
             "-o", os.path.join(work, "sep"), wav])
        stem_dir = os.path.join(work, "sep", "htdemucs", "song")
        inst = os.path.join(stem_dir, "no_vocals.wav")
        vocals = os.path.join(stem_dir, "vocals.wav")
        if not os.path.exists(inst):
            raise RuntimeError("separation produced no instrumental track")

        target = os.path.join(args.out, name + " (karaoke)." + args.format)
        codec = ["-c:a", "libmp3lame", "-b:a", "320k"] if args.format == "mp3" else ["-c:a", "aac", "-b:a", "256k"]
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", inst] + codec + [target])
        print("OUTPUT: " + target, flush=True)

        if not args.no_lyrics:
            lrc = os.path.join(args.out, name + " (karaoke).lrc")
            lyric_lines = None
            if args.lyrics_file:
                with open(args.lyrics_file, encoding="utf-8") as f:
                    lyric_lines = [x.strip() for x in f if x.strip()]
            synced = None if lyric_lines else fetch_synced(name, duration)
            if synced:
                with open(lrc, "w", encoding="utf-8") as f:
                    f.write(synced.strip() + "\n")
                print("LYRICS: %s (ready-made synced lyrics from LRCLIB)" % lrc, flush=True)
            else:
                count, ratio = write_lrc(vocals, lrc, args.lang, args.whisper, lyric_lines)
                note = "machine transcription" if ratio is None else "official text, %d%% of words matched by ear" % round(ratio * 100)
                print("LYRICS: %s (%d lines, %s)" % (lrc, count, note), flush=True)

        if args.keep_vocals:
            vt = os.path.join(args.out, name + " (vocals).mp3")
            run(["ffmpeg", "-y", "-loglevel", "error", "-i", vocals, "-c:a", "libmp3lame", "-b:a", "192k", vt])
            print("VOCALS: " + vt, flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
