---
name: ace-music-sandbox
description: 调用同级沙盒仓 `ace-music-sandbox` 生成 48kHz 原创歌曲/纯配乐、纯净干声口型分轨 (`dry_vocal_path`)、可编辑 ABC 乐谱与 `vmd_lyric_sem.v1` 歌词意境时间轴。适用于无现成音源的新歌编舞、知识演播免版税 BGM 与老舞换曲翻唱。
---

# ACE Music Sandbox Skill (`bin/ace-music`)

## 1. 职责边界（严禁越界）
- **唯一职责**：文本/歌词/参考音频 → `48kHz 立体声 .wav` + `dry_vocal.wav` + `drums.wav` + `.abc` 乐谱 + `vmd_lyric_sem.v1` JSON。
- **严禁喂入**：`.pmx` / `.vmd` / `.glb`（归 `vmd_studio_repo`）或 `.mp4`（归 `gvhmr-vmd` / `cadence-post`），违者立即触发 `RESPONSIBILITY_REJECTED`。
- **时长单向锁死铁律**：本工具产出的 `actual_duration_sec` 虽为实测秒数，下游进入 3D 编舞前**必须**继续交由 `cadence-cut` 锁定唯一 `[start_sec, duration_sec]` 与 `beats.json`。

## 2. 标准 CLI 命令速查（一律加 `--json`）

```powershell
# 1) 体检显卡显存与后端就绪度
X:\ai_tool\ace-music-sandbox\bin\ace-music.cmd doctor --json

# 2) 零显卡离线 Mock 模式（供本地低算力 Agent 开发联调，0.2 秒出齐全部产物）
X:\ai_tool\ace-music-sandbox\bin\ace-music.cmd generate --genre kpop --lyrics "[Verse]\n霓虹照亮舞台\n[Chorus]\n心跳跟随节拍燃烧" --duration 24 --out-dir ./tmp_song --slug neon_kpop --mock --json

# 3) RTX 3060 Ti 8GB 安全实机生歌（自动启用 mem_saver 并在落盘后释放全部显存）
X:\ai_tool\ace-music-sandbox\bin\ace-music.cmd generate --genre guofeng --description "清越竹笛与古筝泛音" --lyrics-file lyrics.txt --duration 30 --vram-profile 8gb_safe --out-dir ./tmp_song --slug moon_flute --json

# 4) 演播厅/黑板讲解免版税纯音乐 BGM
X:\ai_tool\ace-music-sandbox\bin\ace-music.cmd generate --genre stage_talk_bgm --instrumental --duration 45 --vram-profile 8gb_safe --out-dir ./tmp_bgm --slug cfo_bgm --json
```
