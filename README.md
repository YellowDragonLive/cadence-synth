# `cadence-synth`（本地目录：`ace-music-sandbox`）

> 8GB-safe local AI music studio (**48kHz stereo audio + dry vocal stem + editable ABC score + `vmd_lyric_sem.v1` lyric semantics**) powered by [`audio.cpp`](https://github.com/0xShug0/audio.cpp) & [`ACE-Music-V1-Flash`](https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF).

`VMD Studio` 第六颗独立卫星沙盒仓（与 `cadence-cut` / `cadence-cam` / `cadence-speech` / `cadence-post` 同源星型拓扑）：**原创歌曲/免版税配乐、纯净干声分轨（`dry_vocal_path`）、可编辑 ABC 乐谱与 `vmd_lyric_sem.v1` 先验歌词语义生产厂**。

## 核心特性
1. **零主仓依赖污染**：核心调度层与 `--mock` 合成桩 **100% 纯 Python 标准库**，实机推理通过子进程驱动 `audio.cpp v0.9.9` 单文件 GGUF 或官方独立 `acemusic` 环境，绝不往主仓 `.venv` 塞入 PyTorch/CUDA。
2. **8GB 显存安全互斥（RTX 3060 Ti 实测通过）**：`8gb_safe` 档位下自动启用 `--session-option mem_saver_level=2`（离线释放 LM 缓存再解码）+ `perf_mode=cuda_perf`，生成完毕即刻退出进程归还全部显存（实测 **Q8_0 60s 仅需 43–46s、90s 约 70s、120s 约 100s**）。
3. **防截断自动扩时护栏（AI 自然产出优先）**：有人声歌词时，传入的 `--duration` 仅作参考；引擎会按 `BPM + 真实待唱行数` 自动放宽目标时长，避免末尾歌词被硬切。

## 快速上手（Windows PowerShell）

### 1. 零显卡离线联调
```powershell
python -m unittest discover -s tests -v
bin\ace-music.cmd generate --genre kpop --lyrics "[Verse]`n月光落在舞台中央`n[Chorus]`n跟着节拍一起发光" --duration 20 --out-dir .\tmp_out --slug demo_kpop --mock --json
```

### 2. 挂载实机推理后端（二选一）

- **路线 A（推荐 8GB 显卡）：`audio.cpp v0.9.9` + 单文件 GGUF**
  1. 下载 `audio-v0.9.9-bin-windows-x64-cuda13.3.zip` 与 `audio-v0.9.9-cudart-windows-x64-cuda13.3.zip`（来自 [`0xShug0/audio.cpp` Releases](https://github.com/0xShug0/audio.cpp/releases)），解压到 `runtime\audio_cpp\`；
  2. 下载 `ace-music-v1-flash-q8_0.gguf`（6.31 GB，SHA256 `3b4269826d5229b4a7dfa0dabc31fed0a88217a99372372e7e0062f343fba2c6`，来自 Hugging Face [`audio-cpp/ACE-Music-V1-Flash-GGUF`](https://huggingface.co/audio-cpp/ACE-Music-V1-Flash-GGUF)）放到 `models\`；
  3. 设置环境变量并体检：
     ```powershell
     $env:ACE_MUSIC_AUDIO_CPP_BIN = "X:\ai_tool\ace-music-sandbox\runtime\audio_cpp\audiocpp_cli.exe"
     $env:ACE_MUSIC_GGUF_PATH = "X:\ai_tool\ace-music-sandbox\models\ace-music-v1-flash-q8_0.gguf"
     bin\ace-music.cmd doctor --json
     ```

- **路线 B：官方 `ACE-Music-V1-Flash` CLI / 局域网算力机 HTTP**
  - 本机已装 `acemusic` CLI 时自动识别（`8gb_safe` 档会在生歌完毕后自动执行 `acemusic service stop` 释放显存）；
  - 或将模型跑在另一台机器上，设置 `$env:ACE_MUSIC_HTTP_URL = "http://192.168.1.88:23765"` 实现本机零显存生歌。

## 许可证合规提醒
- 本沙盒桥接源码采用 **Apache-2.0**；
- `ACE-Music-V1-Flash` 模型权重受 **ACE Music v1 Flash Community License** 约束：用于自制 3D 唱跳 MV、演播口播配乐或非音乐生成主业产品（年营收 <= 50 万美元）可免费商用，对外软件界面须保留 `ACE Music`（链接 `https://acemusic.ai`）可见署名；禁止在未获书面授权下将其包装为对外生歌网站或生歌 API。
