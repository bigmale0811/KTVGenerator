# KTVGenerator

貼上 YouTube 網址，做出可以跟著唱的檔案：

- `歌名 (有人聲).mp3`：原曲
- `歌名 (無人聲).mp3`：去掉人聲的伴奏
- 兩個同名的 `.lrc`：對好時間的歌詞，播放器會自動配對

全部在自己的電腦上算，不用上傳歌曲。僅供個人練唱使用，請勿散布產出的檔案。

![介面](assets/screenshot.png)

## 下載和開啟

1. 到 [Releases](../../releases/latest) 下載 `KTVGenerator-Windows.zip`，解壓縮。
2. 點兩下 `KTVGenerator.exe`。第一次若跳出「Windows 已保護您的電腦」，按「其他資訊」→「仍要執行」。
3. 貼上網址，選精細度，按「開始」。

不用另外安裝 Python、ffmpeg 或 Node。第一次會下載模型（約 2.2 GB），之後不用再下載。

## 精細度

| 選項 | 去人聲品質 | 4 分鐘的歌，4 核心、沒有顯示卡的電腦 | 記憶體 |
|---|---|---|---|
| 快速 | 13.1 dB | 2～3 分鐘 | 約 2 GB |
| 標準 | 16.2 dB | 5～10 分鐘 | 約 3.5 GB |
| 精細 | 16.5 dB | 15～20 分鐘 | 約 3 GB |

品質是伴奏的 SDR 中位數（越高越乾淨，差 3 dB 聽得出來），用 MUSDB18 的 30 首測試片段在 GitHub 的 Windows 機器上量的；時間也是在那裡量的，舊一點的電腦可能要兩倍。對歌詞時間另外約 1 分鐘。

介面上的時間跑過一次之後，會改用你電腦的實測值。有 NVIDIA 顯示卡、且用原始碼加上 CUDA 版 PyTorch 執行時，會自動改用顯示卡。

## 歌詞怎麼對時間

1. 用歌名、歌手到 LRCLIB 和酷狗音樂找現成歌詞，去掉作詞作曲名單，簡體轉繁體。
2. 把歌詞轉成拼音（國語、台語、粵語三種唸法都試，也支援日文和英文等），比對分離出來的人聲，找出每一句開口的時間。**文字一律用網路歌詞，不聽寫。**
3. 網路歌詞自帶的時間用來互相校正：影片前奏比較長、版本不同時，整段會自動平移。
4. 歌詞和歌聲對不起來就不輸出，避免給錯的。可以在右邊換另一份、改歌名重找，或自己貼上歌詞，不用重做去人聲。

實測（創用授權的真人演唱歌曲，與人工標記的時間比）：19 首歐語歌，歌聲聽得清楚的句子誤差中間值 0.03～0.05 秒；其中 5 首網路上真的找得到歌詞，全部自動選對，約九成的句子差在 0.5 秒內；其餘 14 首都沒有誤用別首的歌詞。中文只用合成歌聲配真實伴奏測過 50 句。介面會把沒把握的句子標成橘色。台語、粵語、日語的時間準確度還沒有量過。

## 用原始碼執行

Python 3.12，另外需要 ffmpeg 與 Node.js（或 Deno）在 PATH。

```
pip install -r requirements.txt
```

點兩下 `KTVGenerator.bat` 開啟介面，或用命令列：

```
python karaoke.py "<YouTube 網址 | 歌名 | 本機音檔>" --level standard
```

常用參數：`--level fast|standard|fine`、`--format mp3|m4a`、`--out 資料夾`、`--title`、`--artist`、`--lyrics-file 歌詞.txt`、`--no-lyrics`。

舊版的 `--whisper`、`--lang`（聽寫歌詞）和 `--keep-vocals` 已移除。

## 程式結構

| 檔案 | 內容 |
|---|---|
| `KTVGenerator.py` | 入口 |
| `ktv/gui.py` | 介面 |
| `ktv/worker.py`、`ktv/pipeline.py` | 背景工作與整條流程 |
| `ktv/download.py` | yt-dlp 下載，失敗時自動更新 yt-dlp 再試一次 |
| `ktv/separate.py`、`ktv/roformer.py` | 去人聲 |
| `ktv/lyrics.py` | 找歌詞、整理歌詞 |
| `ktv/romanize.py`、`ktv/align.py` | 歌詞轉拼音、對時間 |
| `tests/` | `python -m unittest discover tests`；`tests/ci` 是打包後在 GitHub 的 Windows 上實跑一首歌 |

推上 `main` 會自動打包並實跑一首歌；`ktv/__init__.py` 的版本號是新的，就會發佈到 Releases。

第三方元件與授權見 [THIRD_PARTY.md](THIRD_PARTY.md)。設定、模型和暫存檔放在 `%LOCALAPPDATA%\KTVGenerator`。
