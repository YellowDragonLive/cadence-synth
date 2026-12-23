"""原生 C++ `audio.cpp` GGUF 后端驱动器（RTX 3060 Ti 8GB 首选推荐后端）。

优势：
  - 单文件自包含 `.gguf`（无需常驻 Python 推理服务或独立下载 VAE）；
  - `8gb_safe` 模式下自动注入 `--session-option mem_saver=true`（CPU 文本编码 + 64 帧瓦片解码），
    Q8_0 长歌词峰值显存仅 ~6.9 GB，且子进程退出瞬间 100% 归还显存给 Three.js。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from ace_music_sandbox.abc_score import generate_reference_abc
from ace_music_sandbox.contracts import SongGenPlan, SongGenRequest, SongGenResult
from ace_music_sandbox.gpu_guard import acquire_gpu_file_lock
from ace_music_sandbox.lyric_sem_bridge import compile_prior_lyric_sem
from ace_music_sandbox.stems import extract_stems_from_mix, probe_media_duration_sec


def build_audio_cpp_command(
    *,
    exe_path: str,
    gguf_path: str,
    out_wav: Path,
    req: SongGenRequest,
    plan: SongGenPlan,
) -> list[str]:
    """构造符合 upstream `0xShug0/audio.cpp` v0.9.9 规范的命令行参数数组。"""
    cmd = [
        exe_path,
        "--task",
        "gen",
        "--family",
        "ace_music",
        "--model",
        gguf_path,
        "--backend",
        "cuda",
        "--text",
        plan.resolved_prompt,
        "--duration-seconds",
        str(int(round(plan.target_duration_sec))),
        "--seed",
        str(int(req.seed)),
        "--out",
        str(out_wav),
        "--metrics",
    ]
    if not plan.instrumental and (req.lyrics or "").strip():
        cmd.extend(["--lyrics", req.lyrics.strip()])
    if plan.mem_saver:
        cmd.extend(["--session-option", "mem_saver_level=2"])
    cmd.extend(["--session-option", "perf_mode=cuda_perf"])
    return cmd


def run_audio_cpp_backend(
    req: SongGenRequest,
    plan: SongGenPlan,
    lyric_bundle: dict[str, Any],
) -> SongGenResult:
    t_start = time.monotonic()
    exe = os.environ.get("ACE_MUSIC_AUDIO_CPP_BIN", "").strip() or shutil.which("audio-cli")
    gguf = os.environ.get("ACE_MUSIC_GGUF_PATH", "").strip()
    if not exe or not gguf or not Path(gguf).is_file():
        raise FileNotFoundError(
            "audio_cpp 后端需要设置环境变量 ACE_MUSIC_AUDIO_CPP_BIN（或 PATH 中有 audio-cli）"
            "以及指向真实 .gguf 权重文件的 ACE_MUSIC_GGUF_PATH。"
        )

    out_dir = Path(req.out_dir or ".").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = (req.title_slug or "ace_song").strip() or "ace_song"
    out_wav = out_dir / f"{slug}.wav"

    cmd = build_audio_cpp_command(
        exe_path=str(exe),
        gguf_path=gguf,
        out_wav=out_wav,
        req=req,
        plan=plan,
    )

    with acquire_gpu_file_lock():
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=900,
            check=False,
        )

    if proc.returncode != 0 or not out_wav.is_file():
        err_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
        return SongGenResult(
            ok=False,
            backend_used="audio_cpp",
            engine_model=req.engine_model,
            error=f"audio.cpp 进程失败 (code={proc.returncode}): {err_tail}",
            elapsed_ms=int((time.monotonic() - t_start) * 1000),
        )

    actual_dur = probe_media_duration_sec(out_wav) or plan.target_duration_sec
    # 若模型因 EOS 提前自然收尾，按真实落盘秒数重对齐歌词语义时间轴
    if abs(actual_dur - plan.target_duration_sec) >= 0.25:
        lyric_bundle = compile_prior_lyric_sem(
            lyrics="" if plan.instrumental else req.lyrics,
            duration_sec=actual_dur,
            genre=req.genre,
            bpm=plan.tempo_bpm,
        )

    dry_vocal_path = ""
    if req.extract_stems and not plan.instrumental:
        stems_info = extract_stems_from_mix(out_wav, out_dir, stem_prefix=slug)
        dry_vocal_path = stems_info.get("dry_vocal_path", "")

    abc_path = ""
    if req.write_abc:
        ap = out_dir / f"{slug}.abc"
        ap.write_text(
            generate_reference_abc(
                title=slug,
                bpm=plan.tempo_bpm,
                musical_key=plan.musical_key,
                meter=plan.meter,
                duration_sec=actual_dur,
            ),
            encoding="utf-8",
        )
        abc_path = str(ap)

    plan_path = out_dir / f"{slug}_plan.json"
    plan_path.write_text(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    lyric_sem_path = ""
    if req.compile_lyric_sem:
        lp = out_dir / f"{slug}_lyric_sem.json"
        lp.write_text(
            json.dumps(lyric_bundle["lyric_sem"], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        lyric_sem_path = str(lp)

    return SongGenResult(
        ok=True,
        backend_used="audio_cpp",
        engine_model=req.engine_model,
        audio_path=str(out_wav),
        dry_vocal_path=dry_vocal_path,
        abc_score_path=abc_path,
        plan_json_path=str(plan_path),
        lyric_sem_path=lyric_sem_path,
        subtitles=lyric_bundle.get("subtitles") or [],
        requested_duration_sec=plan.target_duration_sec,
        actual_duration_sec=actual_dur,
        tempo_bpm=plan.tempo_bpm,
        musical_key=plan.musical_key,
        meter=plan.meter,
        seed=int(req.seed),
        vram_released=True,
        warnings=list(plan.warnings),
        elapsed_ms=int((time.monotonic() - t_start) * 1000),
    )
