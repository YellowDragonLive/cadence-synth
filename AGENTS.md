# `ace-music-sandbox` — 本地低算力 AI Agent 施工地图 (`AGENTS.md`)

> **目标读者**：`Gemini Helium Medium` 及各类本地快速编码 Agent。
> **设计准则**：零废话、单文件 `< 350` 行、纯标准库零依赖可测、一次只改一处、改完立刻跑单行自检命令。

## 1. 30 秒看懂本仓定位（六仓星型拓扑第 6 极）

- **放置路径**：必须与 `vmd_studio_repo` 同级，即 `X:\ai_tool\ace-music-sandbox`（主仓 `plugin_registry.py` 会自动按 `../ace-music-sandbox/bin/ace-music.cmd` 寻址）。
- **唯一职责**：把「风格描述 + 可选歌词 / 参考音频」转化为：
  1. `audio_path`：48kHz 立体声主音轨（`.wav`）；
  2. `dry_vocal_path`：纯净干声口型参考音轨（供主仓 `ShowSpec.dry_vocal_path` 与 `lipsync_vmd_service` 消费）；
  3. `drums_stem_path`：鼓点瞬态分轨（可选，辅助节拍校验）；
  4. `abc_score_path`：可编辑/可移调的 `.abc` 旋律和弦谱；
  5. `lyric_sem_path`：符合主仓 `lyric_sem_compiler.py` 输入规范的 `vmd_lyric_sem.v1` JSON。
- **三条死命令（严禁违反）**：
  1. **严禁越界收单**：绝不接收 `.pmx/.vmd/.glb/.mp4`，绝不替 `cadence-cut` 锁死最终 `[start_sec, duration_sec]` 时间窗；
  2. **行尾与编码死线**：`bin/ace-music.cmd` 必须保持 **纯 ASCII 无 BOM + Windows CRLF (`\r\n`)**；其余 `.py/.md/.json` 及 `bin/ace-music` 必须保持 **UTF-8 无 BOM + 纯 LF (`\n`)**（单测 `test_launcher_and_line_ending_hygiene` 会自动拦截违规修改！）；
  3. **8GB 显存即用即放**：在 `RTX 3060 Ti 8GB` 上默认走 `vram_profile="8gb_safe"`（`audio.cpp` `mem_saver=true` 或 `acemusic service stop`），出曲后必须释放全部显存，严禁在 Three.js 渲染期间后台霸占显存。

## 2. 全仓文件职责速查表（改哪查哪，勿跨文件乱改）

| 文件路径 | 唯一职责 |
| :--- | :--- |
| `bin/ace-music.cmd` / `bin/ace-music` | Windows (ASCII+CRLF) / POSIX (LF) 双平台 CLI 启动器 |
| `config/ace_music_defaults.json` | 显存档位、30 语种白名单、7 大流派提示词模板唯一配置源 |
| `ace_music_sandbox/contracts.py` | 输入/输出数据结构、职责边界拒单守卫 `RESPONSIBILITY_REJECTED` |
| `ace_music_sandbox/prompt_craft.py` | 流派模板拼装、语种一致性检查、国风重戏腔预警、Q8/Q4 量化路由 |
| `ace_music_sandbox/abc_score.py` | ABC 乐谱解析、半音移调 (`transpose_abc`)、八度升降 (`shift_abc_octave`) |
| `ace_music_sandbox/lyric_sem_bridge.py` | 结构化歌词编译为 `vmd_lyric_sem.v1` JSON + `subtitles` + `breaths` |
| `ace_music_sandbox/gpu_guard.py` | 跨进程 GPU 文件锁、`nvidia-smi` 显存探针、`acemusic service stop` 卸载器 |
| `ace_music_sandbox/stems.py` | WAV 非静音能量体检、`demucs` / `ffmpeg` 干声分轨提取 |
| `ace_music_sandbox/backends/mock_synth.py` | 零显卡 48kHz 双声道和弦+共振峰人声+精准 BPM 鼓点合成桩（0.2s 出齐产物） |
| `ace_music_sandbox/backends/audio_cpp_runner.py` | `audio.cpp` GGUF 原生推理驱动（8GB 卡首选） |
| `ace_music_sandbox/backends/acemusic_runner.py` | 官方 `acemusic` CLI 与局域网 HTTP 23765 驱动 |
| `ace_music_sandbox/cli.py` | `doctor / capabilities / plan / generate / cover / transpose-abc / compile-lyric-sem` |

## 3. 本地 Agent 每次改完代码必跑的 2 条零依赖验收命令

不需要下载任何大模型权重、也不需要显卡，直接用任意 Python 3.10+（甚至主仓的 `backend\.venv\Scripts\python.exe`）即可秒级全绿验收：

```powershell
# 1) 跑满全仓单测（含职责拒单、ABC 移调、行尾/ASCII 门禁与 48kHz Mock 全链路，耗时 < 1 秒）
python -m unittest discover -s tests -v

# 2) 验证 CLI --json 契约输出
bin\ace-music.cmd doctor --json
bin\ace-music.cmd capabilities --json
```
