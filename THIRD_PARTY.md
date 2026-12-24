# 使用到的第三方元件

程式本身附帶或在第一次使用時下載下列元件，各自依原授權使用。模型權重都不包在下載檔裡，由程式在第一次用到時直接向原處下載。

| 元件 | 用途 | 授權 |
|---|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | 下載音訊 | Unlicense |
| [FFmpeg](https://ffmpeg.org/)（[BtbN 建置](https://github.com/BtbN/FFmpeg-Builds)，LGPL 版） | 轉檔 | LGPL 2.1+／3 |
| [Deno](https://deno.com/) | yt-dlp 解析 YouTube 用 | MIT |
| [PyTorch / torchaudio](https://pytorch.org/) | 執行模型 | BSD |
| [Demucs](https://github.com/facebookresearch/demucs)（htdemucs_ft） | 去人聲：快速 | MIT |
| [Mel-Band RoFormer 權重](https://huggingface.co/KimberleyJSN/melbandroformer)（Kimberley Jensen） | 去人聲：標準、精細 | MIT |
| [Karaoke BS-RoFormer 權重](https://huggingface.co/anvuew/karaoke_bs_roformer)（anvuew） | 只去主唱 | GPL-3.0 |
| [男女聲分離 BS-RoFormer 權重](https://github.com/nomadkaraoke/python-audio-separator/releases/tag/model-configs)（aufr33） | 只去男聲、只去女聲 | 作者沒有註明授權，僅供個人使用 |
| [BS-RoFormer](https://github.com/lucidrains/BS-RoFormer)、[python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator) | 標準、精細所用程式改寫自此 | MIT |
| [MMS 對齊模型](https://github.com/facebookresearch/fairseq/tree/main/examples/mms) | 對歌詞時間 | CC BY-NC 4.0（不可商用） |
| [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) | 介面 | MIT |
| pypinyin、Janome、taibun、ToJyutping、opencc、anyascii | 歌詞轉拼音、繁簡轉換 | MIT／BSD／Apache-2.0／ISC |
| [LRCLIB](https://lrclib.net/)、酷狗音樂 | 線上歌詞查詢 | 只送出歌名與歌手 |

## BS-RoFormer / python-audio-separator（MIT）

Copyright (c) 2023 Phil Wang；Copyright (c) 2023 karaokenerds

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
