"""多后端统一分发器（支持 mock / audio_cpp / acemusic_cli / acemusic_http / auto）。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from ace_music_sandbox.contracts import SongGenPlan, SongGenRequest, SongGenResult


def is_mock_forced() -> bool:
    return os.environ.get("ACE_MUSIC_MOCK", "").strip().lower() in ("1", "true", "yes", "on")


def resolve_backend(requested: str, vram_profile: str = "8gb_safe") -> str:
    """按环境变量与本机已安装二进制自动选择最优后端。"""
    if requested == "mock" or is_mock_forced():
        return "mock"
    if requested != "auto":
        return requested

    audio_cpp_bin = os.environ.get("ACE_MUSIC_AUDIO_CPP_BIN", "").strip() or shutil.which("audio-cli")
    gguf_model = os.environ.get("ACE_MUSIC_GGUF_PATH", "").strip()
    if audio_cpp_bin and gguf_model and Path(gguf_model).is_file():
        return "audio_cpp"

    acemusic_bin = os.environ.get("ACEMUSIC_CLI_BIN", "").strip() or shutil.which("acemusic")
    if acemusic_bin:
        return "acemusic_cli"

    if os.environ.get("ACE_MUSIC_HTTP_URL", "").strip():
        return "acemusic_http"

    raise RuntimeError(
        "未探测到本机推理后端（audio.cpp + GGUF 或 acemusic CLI）；"
        "本地低算力 Agent 开发与单测请传 `--mock` 或设置环境变量 `ACE_MUSIC_MOCK=1`。"
    )


def execute_generation(req: SongGenRequest, plan: SongGenPlan, lyric_bundle: dict) -> SongGenResult:
    backend_name = resolve_backend(req.backend, req.vram_profile)
    if backend_name == "mock":
        from ace_music_sandbox.backends.mock_synth import run_mock_backend
        return run_mock_backend(req, plan, lyric_bundle)
    if backend_name == "audio_cpp":
        from ace_music_sandbox.backends.audio_cpp_runner import run_audio_cpp_backend
        return run_audio_cpp_backend(req, plan, lyric_bundle)
    if backend_name in ("acemusic_cli", "acemusic_http"):
        from ace_music_sandbox.backends.acemusic_runner import run_acemusic_backend
        return run_acemusic_backend(req, plan, lyric_bundle, mode=backend_name)
    raise ValueError(f"Unsupported backend: {backend_name}")
