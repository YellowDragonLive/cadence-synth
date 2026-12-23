"""`bin/ace-music` 双平台统一命令行入口（所有子命令均原生支持 `--json` 单一信封输出）。"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from ace_music_sandbox import __version__
from ace_music_sandbox.abc_score import parse_abc_metadata, shift_abc_octave, transpose_abc
from ace_music_sandbox.backends import execute_generation, is_mock_forced
from ace_music_sandbox.contracts import (
    ALLOWED_BACKENDS,
    ALLOWED_ENGINES,
    ResponsibilityRejectedError,
    SongGenRequest,
    enforce_responsibility_boundaries,
    load_defaults,
)
from ace_music_sandbox.gpu_guard import probe_nvidia_gpu
from ace_music_sandbox.lyric_sem_bridge import compile_prior_lyric_sem
from ace_music_sandbox.prompt_craft import build_song_plan


def _emit(payload: dict[str, Any], as_json: bool) -> int:
    if as_json:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    else:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        sys.stdout.flush()
    return 0 if payload.get("ok", True) else 2


def _cmd_doctor(args: argparse.Namespace) -> int:
    gpu = probe_nvidia_gpu()
    audio_cpp_bin = os.environ.get("ACE_MUSIC_AUDIO_CPP_BIN", "").strip() or shutil.which("audio-cli") or ""
    gguf_path = os.environ.get("ACE_MUSIC_GGUF_PATH", "").strip()
    acemusic_bin = os.environ.get("ACEMUSIC_CLI_BIN", "").strip() or shutil.which("acemusic") or ""
    ffmpeg_bin = shutil.which("ffmpeg") or ""
    demucs_bin = shutil.which("demucs") or ""

    gguf_ready = bool(gguf_path and Path(gguf_path).is_file())
    real_ready = bool((audio_cpp_bin and gguf_ready) or acemusic_bin or os.environ.get("ACE_MUSIC_HTTP_URL"))
    return _emit(
        {
            "ok": True,
            "role": "ace-music",
            "version": __version__,
            "mock_forced": is_mock_forced(),
            "real_inference_ready": real_ready,
            "gpu": {
                "detected": gpu.nvidia_smi_found,
                "name": gpu.gpu_name,
                "total_vram_mib": gpu.total_vram_mib,
                "free_vram_mib": gpu.free_vram_mib,
                "recommended_profile": gpu.recommended_profile,
            },
            "binaries": {
                "audio_cpp": str(audio_cpp_bin),
                "gguf_weights_ready": gguf_ready,
                "acemusic_cli": str(acemusic_bin),
                "ffmpeg": str(ffmpeg_bin),
                "demucs": str(demucs_bin),
            },
        },
        args.json,
    )


def _cmd_capabilities(args: argparse.Namespace) -> int:
    cfg = load_defaults()
    return _emit(
        {
            "ok": True,
            "role": "ace-music",
            "schema_version": "ace_music_capabilities.v1",
            "version": __version__,
            "supported_genres": list(cfg["genre_profiles"].keys()),
            "supported_languages": cfg["supported_languages"],
            "vram_profiles": cfg["vram_profiles"],
            "backends": list(ALLOWED_BACKENDS),
            "engines": list(ALLOWED_ENGINES),
            "contracts": {
                "outputs": ["audio_path", "dry_vocal_path", "drums_stem_path", "abc_score_path", "lyric_sem_path"],
                "lyric_sem_schema": "vmd_lyric_sem.v1",
                "requires_cadence_cut_lock": True,
            },
        },
        args.json,
    )


def _build_req_from_args(args: argparse.Namespace) -> SongGenRequest:
    if getattr(args, "lock_audio_window", False):
        enforce_responsibility_boundaries(lock_audio_window=True)
    if getattr(args, "reject_input", ""):
        enforce_responsibility_boundaries(input_paths=[args.reject_input])

    lyrics_text = getattr(args, "lyrics", "") or ""
    if getattr(args, "lyrics_file", ""):
        lf = Path(args.lyrics_file)
        enforce_responsibility_boundaries(input_paths=[lf])
        lyrics_text = lf.read_text(encoding="utf-8")

    backend = "mock" if getattr(args, "mock", False) else getattr(args, "backend", "auto")
    return SongGenRequest(
        genre=args.genre,
        description=args.description or "",
        lyrics=lyrics_text,
        language=args.language,
        duration_sec=float(args.duration),
        bpm=args.bpm,
        musical_key=args.key or "",
        meter=args.meter,
        seed=int(args.seed),
        instrumental=bool(args.instrumental),
        write_abc=not getattr(args, "no_abc", False),
        extract_stems=not getattr(args, "no_stems", False),
        compile_lyric_sem=not getattr(args, "no_lyric_sem", False),
        cover_audio_path=getattr(args, "cover_audio", "") or "",
        lora_path=getattr(args, "lora", "") or "",
        lora_scale=float(getattr(args, "lora_scale", 0.75)),
        vram_profile=args.vram_profile,
        backend=backend,
        engine_model=args.engine_model,
        out_dir=getattr(args, "out_dir", ".") or ".",
        title_slug=getattr(args, "slug", "ace_song") or "ace_song",
    )


def _cmd_plan(args: argparse.Namespace) -> int:
    req = _build_req_from_args(args)
    plan = build_song_plan(req)
    bundle = compile_prior_lyric_sem(
        lyrics="" if plan.instrumental else req.lyrics,
        duration_sec=plan.target_duration_sec,
        genre=req.genre,
        bpm=plan.tempo_bpm,
    )
    return _emit(
        {
            "ok": True,
            "plan": plan.to_dict(),
            "lyric_sem_preview": bundle["lyric_sem"],
            "subtitles_count": len(bundle["subtitles"]),
        },
        args.json,
    )


def _cmd_generate(args: argparse.Namespace) -> int:
    req = _build_req_from_args(args)
    plan = build_song_plan(req)
    bundle = compile_prior_lyric_sem(
        lyrics="" if plan.instrumental else req.lyrics,
        duration_sec=plan.target_duration_sec,
        genre=req.genre,
        bpm=plan.tempo_bpm,
    )
    res = execute_generation(req, plan, bundle)
    return _emit(res.to_dict(), args.json)


def _cmd_transpose_abc(args: argparse.Namespace) -> int:
    src = Path(args.input).read_text(encoding="utf-8")
    modified = transpose_abc(src, int(args.semitones)) if args.semitones else src
    if args.octaves:
        modified = shift_abc_octave(modified, int(args.octaves))
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(modified, encoding="utf-8")
    meta = parse_abc_metadata(modified)
    return _emit(
        {
            "ok": True,
            "metadata": meta,
            "output": str(Path(args.output).resolve()) if args.output else "",
            "abc_text": modified if not args.output else "",
        },
        args.json,
    )


def _cmd_compile_lyric_sem(args: argparse.Namespace) -> int:
    lyrics_txt = Path(args.lyrics_file).read_text(encoding="utf-8") if args.lyrics_file else (args.lyrics or "")
    bundle = compile_prior_lyric_sem(
        lyrics=lyrics_txt,
        duration_sec=float(args.duration),
        genre=args.genre,
        bpm=int(args.bpm),
    )
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(bundle["lyric_sem"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return _emit(
        {
            "ok": True,
            "output": str(Path(args.output).resolve()) if args.output else "",
            **bundle,
        },
        args.json,
    )


def _add_common_gen_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--genre", default="kpop", help="kpop/acg/groove/lyrical/guofeng/cyber_guofeng/stage_talk_bgm")
    p.add_argument("--description", "-d", default="", help="附加风格/配器描述")
    p.add_argument("--lyrics", default="", help="结构化歌词字符串（含 [Verse]/[Chorus]）")
    p.add_argument("--lyrics-file", default="", help="歌词 UTF-8 文本文件路径")
    p.add_argument("--language", default="zh", help="30 种支持语种代码或 instrumental")
    p.add_argument("--duration", type=float, default=30.0, help="建议目标时长（10~600 秒）")
    p.add_argument("--bpm", type=int, default=None, help="可选目标 BPM")
    p.add_argument("--key", default="", help="可选调号，如 C / Am / F#m")
    p.add_argument("--meter", default="4/4", help="拍号，默认 4/4")
    p.add_argument("--seed", type=int, default=42, help="随机种子")
    p.add_argument("--instrumental", action="store_true", help="纯器乐无歌词模式")
    p.add_argument("--vram-profile", default="8gb_safe", help="8gb_safe / 12gb_balanced / 24gb_max")
    p.add_argument("--backend", default="auto", choices=list(ALLOWED_BACKENDS))
    p.add_argument("--engine-model", default="ace_music_v1_flash", choices=list(ALLOWED_ENGINES))
    p.add_argument("--mock", action="store_true", help="启用零显卡确定性 48kHz 合成与分轨桩")
    p.add_argument("--lock-audio-window", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--reject-input", default="", help=argparse.SUPPRESS)
    p.add_argument("--json", action="store_true", help="输出单行紧凑 JSON 信封")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ace-music", description="ACE-Music-V1-Flash isolated worker CLI")
    sub = parser.add_subparsers(dest="subcmd", required=True)

    p_doc = sub.add_parser("doctor", help="探测本机显卡空闲显存与推理后端就绪度")
    p_doc.add_argument("--json", action="store_true")
    p_doc.set_defaults(func=_cmd_doctor)

    p_cap = sub.add_parser("capabilities", help="公示本沙盒支持的流派、语种、显存档位与输出契约")
    p_cap.add_argument("--json", action="store_true")
    p_cap.set_defaults(func=_cmd_capabilities)

    p_plan = sub.add_parser("plan", help="仅编译先验曲式 Plan 与歌词语义预览，不启动音频推理")
    _add_common_gen_flags(p_plan)
    p_plan.set_defaults(func=_cmd_plan)

    p_gen = sub.add_parser("generate", help="生成 48kHz 音乐、干声分轨、ABC 乐谱与 vmd_lyric_sem.v1")
    _add_common_gen_flags(p_gen)
    p_gen.add_argument("--out-dir", "-o", default="./outputs")
    p_gen.add_argument("--slug", default="ace_song")
    p_gen.add_argument("--cover-audio", default="", help="可选翻唱参考音频路径")
    p_gen.add_argument("--lora", default="", help="可选风格 LoRA 权重路径")
    p_gen.add_argument("--lora-scale", type=float, default=0.75)
    p_gen.add_argument("--no-abc", action="store_true")
    p_gen.add_argument("--no-stems", action="store_true")
    p_gen.add_argument("--no-lyric-sem", action="store_true")
    p_gen.set_defaults(func=_cmd_generate)

    p_cov = sub.add_parser("cover", help="基于参考音频（SheetSage2 ABC 扒谱路径）重编曲翻唱")
    _add_common_gen_flags(p_cov)
    p_cov.add_argument("--cover-audio", required=True, help="参考音频文件路径 (.wav/.flac/.mp3)")
    p_cov.add_argument("--out-dir", "-o", default="./outputs")
    p_cov.add_argument("--slug", default="ace_cover")
    p_cov.add_argument("--lora", default="")
    p_cov.add_argument("--lora-scale", type=float, default=0.75)
    p_cov.add_argument("--no-abc", action="store_true")
    p_cov.add_argument("--no-stems", action="store_true")
    p_cov.add_argument("--no-lyric-sem", action="store_true")
    p_cov.set_defaults(func=_cmd_generate)

    p_abc = sub.add_parser("transpose-abc", help="对 ABC 乐谱做精确半音移调或人声八度升降")
    p_abc.add_argument("--input", "-i", required=True)
    p_abc.add_argument("--output", "-o", default="")
    p_abc.add_argument("--semitones", type=int, default=0)
    p_abc.add_argument("--octaves", type=int, default=0)
    p_abc.add_argument("--json", action="store_true")
    p_abc.set_defaults(func=_cmd_transpose_abc)

    p_sem = sub.add_parser("compile-lyric-sem", help="独立将结构化歌词编译为 vmd_lyric_sem.v1 JSON")
    p_sem.add_argument("--lyrics", default="")
    p_sem.add_argument("--lyrics-file", default="")
    p_sem.add_argument("--duration", type=float, required=True)
    p_sem.add_argument("--genre", default="guofeng")
    p_sem.add_argument("--bpm", type=int, default=96)
    p_sem.add_argument("--output", "-o", default="")
    p_sem.add_argument("--json", action="store_true")
    p_sem.set_defaults(func=_cmd_compile_lyric_sem)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    as_json = bool(getattr(args, "json", False))
    try:
        return int(args.func(args))
    except ResponsibilityRejectedError as exc:
        return _emit(
            {
                "ok": False,
                "error_code": exc.code,
                "target_owner": exc.target_owner,
                "error": str(exc),
            },
            as_json,
        )
    except Exception as exc:  # noqa: BLE001
        return _emit(
            {
                "ok": False,
                "error_code": "ACE_MUSIC_RUNTIME_ERROR",
                "error": str(exc),
            },
            as_json,
        )
