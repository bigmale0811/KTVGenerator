# KTVGenerator

把一首歌做成可以跟著唱的伴奏檔：下載音訊、去掉人聲、輸出 mp3 或 m4a，並可選擇產生帶時間的歌詞檔（.lrc）。

僅供個人練唱使用，請勿散布產出的檔案。

## 目前狀態

- 下載、去人聲、轉 mp3 / m4a：實測可用（CPU 約 3–5 分鐘一首）。
- 帶時間的歌詞（.lrc）：程式已寫，尚未完整驗證，預設請加 `--no-lyrics`。

## 需求

- Windows 10 以上，Python 3.12
- ffmpeg（需在 PATH）
- Node.js（yt-dlp 解析 YouTube 需要）
- 記憶體建議 8 GB 以上；沒有顯示卡也能跑

## 安裝

```
pip install -r requirements.txt
```

## 用法

點兩下 `karaoke.bat`，依提示貼上網址或歌名即可。

或用命令列：

```
python karaoke.py "<YouTube 網址 | 歌名 | 本機音檔>" --format mp3 --no-lyrics
```

常用參數：

- `--format mp3|m4a`：輸出格式（預設 mp3，320 kbps；m4a 為 AAC 256 kbps）
- `--out DIR`：輸出資料夾（預設為程式旁的 `output/`，也可用環境變數 `KARAOKE_OUT` 指定）
- `--keep-vocals`：另存只有人聲的音軌
- `--no-lyrics`：不產生歌詞檔
- `--lyrics-file FILE`：提供官方歌詞文字檔（一行一句），只由程式對時間
- `--lang zh`：指定歌詞語言
- `--whisper medium`：聽寫模型大小

## 流程

1. yt-dlp 下載最佳音軌
2. ffmpeg 轉成 44.1 kHz 立體聲 wav
3. Demucs（htdemucs）分離人聲與伴奏
4. 伴奏輸出成 mp3 / m4a
5. （選用）歌詞：先查 LRCLIB 現成的同步歌詞，沒有再用 faster-whisper 聽寫或對齊官方歌詞
