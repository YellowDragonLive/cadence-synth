"""单一契约与职责边界守卫（纯标准库，零第三方依赖）。

严守 VMD Studio 六大角色职责铁律：
  - 本仓角色固定为 `ace-music`（上游原创音源、干声分轨、ABC 乐谱与先验歌词语义生产厂）；
  - 收到 `.pmx/.vmd/.glb` 3D 资产、`.mp4/.mov` 视频动捕输入、或要求本仓越权锁死交付时间窗时，
    立即抛出 `RESPONSIBILITY_REJECTED [ace-music -> <正确责任方>]`，绝不静默硬吞。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

ACE_MUSIC_RESULT_SCHEMA = "ace_music_result.v1"
LYRIC_SEM_SCHEMA = "vmd_lyric_sem.v1"
REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = REPO_ROOT / "config" / "ace_music_defaults.json"

FORBIDDEN_3D_EXTS: frozenset[str] = frozenset(
    {".pmx", ".pmd", ".vmd", ".vpd", ".glb", ".gltf", ".fbx", ".bvh"}
)
FORBIDDEN_VIDEO_EXTS: frozenset[str] = frozenset(
    {".mp4", ".mov", ".mkv", ".avi", ".webm"}
)
ALLOWED_AUDIO_EXTS: frozenset[str] = frozenset(
    {".wav", ".flac", ".mp3", ".ogg", ".m4a"}
)
ALLOWED_BACKENDS: tuple[str, ...] = (
    "auto",
    "mock",
    "audio_cpp",
    "acemusic_cli",
    "acemusic_http",
)
ALLOWED_ENGINES: tuple[str, ...] = (
    "ace_music_v1_flash",
    "ace_step_1_5_mit",
)


class ResponsibilityRejectedError(ValueError):
    """跨仓越界请求标准拒单异常。"""

    def __init__(self, target_owner: str, reason: str) -> None:
        self.target_owner = target_owner
        self.reason = reason
        self.code = f"RESPONSIBILITY_REJECTED [ace-music -> {target_owner}]"
        super().__init__(f"{self.code}: {reason}")


@lru_cache(maxsize=1)
def load_defaults() -> dict[str, Any]:
    """读取 config/ace_music_defaults.json 单一配置真源。"""
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def enforce_responsibility_boundaries(
    *,
    task_kind: str = "generate_music",
    input_paths: list[str | Path] | None = None,
    lock_audio_window: bool = False,
) -> None:
    """校验输入边界，越界立即以统一协议拒单。"""
    if lock_audio_window or task_kind in ("lock_audio_window", "analyze_beats", "select_chorus"):
        raise ResponsibilityRejectedError(
            "cadence-cut",
            "ace-music 仅产出原始音轨与建议时长，最终 [start_sec, duration_sec] 交付时间窗与 beats.json 必须由 cadence-cut 锁死。",
        )
    if task_kind in ("choreograph_vmd", "render_3d", "camera_vmd"):
        owner = "cadence-cam" if task_kind == "camera_vmd" else "vmd_studio_repo"
        raise ResponsibilityRejectedError(
            owner,
            f"ace-music 不处理 3D 骨骼或镜头任务 ({task_kind})。",
        )

    for raw_p in input_paths or []:
        if not raw_p:
            continue
        ext = Path(raw_p).suffix.lower()
        if ext in FORBIDDEN_3D_EXTS:
            raise ResponsibilityRejectedError(
                "vmd_studio_repo",
                f"拒绝接收 3D 模型/动作资产 `{Path(raw_p).name}` ({ext})；3D 资产归主仓管理。",
            )
        if ext in FORBIDDEN_VIDEO_EXTS:
            raise ResponsibilityRejectedError(
                "gvhmr-vmd / cadence-post",
                f"拒绝接收视频文件 `{Path(raw_p).name}` ({ext})；视频动捕归 gvhmr-vmd，2D 后期归 cadence-post。",
            )


@dataclass
class SongGenRequest:
    """音乐生成与翻唱统一请求契约。"""

    genre: str = "kpop"
    description: str = ""
    lyrics: str = ""
    language: str = "zh"
    duration_sec: float = 30.0
    bpm: int | None = None
    musical_key: str = ""
    meter: str = "4/4"
    seed: int = 42
    instrumental: bool = False
    write_abc: bool = True
    extract_stems: bool = True
    compile_lyric_sem: bool = True
    cover_audio_path: str = ""
    lora_path: str = ""
    lora_scale: float = 0.75
    vram_profile: str = "8gb_safe"
    backend: str = "auto"
    engine_model: str = "ace_music_v1_flash"
    out_dir: str = ""
    title_slug: str = "ace_song"

    def validate(self) -> list[str]:
        """执行前置参数合法性校验并返回非致命告警列表。"""
        cfg = load_defaults()
        warnings: list[str] = []

        enforce_responsibility_boundaries(
            input_paths=[self.cover_audio_path] if self.cover_audio_path else None
        )
        if self.cover_audio_path:
            ext = Path(self.cover_audio_path).suffix.lower()
            if ext and ext not in ALLOWED_AUDIO_EXTS:
                raise ValueError(f"翻唱参考音频格式不支持: {ext}（仅支持 {sorted(ALLOWED_AUDIO_EXTS)}）")

        if self.backend not in ALLOWED_BACKENDS:
            raise ValueError(f"未知 backend={self.backend!r}，可选: {ALLOWED_BACKENDS}")
        if self.engine_model not in ALLOWED_ENGINES:
            raise ValueError(f"未知 engine_model={self.engine_model!r}，可选: {ALLOWED_ENGINES}")
        if self.vram_profile not in cfg["vram_profiles"]:
            raise ValueError(f"未知 vram_profile={self.vram_profile!r}，可选: {list(cfg['vram_profiles'])}")

        min_d, max_d = float(cfg["min_duration_sec"]), float(cfg["max_duration_sec"])
        if not (min_d <= float(self.duration_sec) <= max_d):
            raise ValueError(f"duration_sec 必须在 [{min_d}, {max_d}] 秒之间，当前: {self.duration_sec}")

        lang = "instrumental" if self.instrumental else (self.language or "zh").strip().lower()
        if lang not in cfg["supported_languages"]:
            raise ValueError(
                f"ACE-Music-V1-Flash 暂不支持语种 {lang!r}（例如乌尔都语 ur 未收录）；"
                f"支持列表共 30 种语言 + instrumental: {cfg['supported_languages']}"
            )

        total_chars = len(self.description or "") + len(self.lyrics or "")
        max_chars = int(cfg["max_prompt_plus_lyrics_chars"])
        if total_chars > max_chars:
            raise ValueError(
                f"描述 + 歌词总字符数 ({total_chars}) 超过模型上限 {max_chars}，请精简歌词重复段或编曲描述。"
            )
        if total_chars > int(max_chars * 0.85):
            warnings.append(f"描述+歌词长度 ({total_chars}/{max_chars}) 接近上下文上限，长尾段落可能被提前收尾。")

        if self.engine_model == "ace_music_v1_flash":
            warnings.append(
                "LICENSE_NOTICE: ACE-Music-V1-Flash 权重允许非生歌主业免费商用（年营收<=50万美元），"
                "对外产品界面须标注 'ACE Music' 链接至 acemusic.ai；若需无限制构建生歌 API 请切至 engine_model='ace_step_1_5_mit'。"
            )
        return warnings


@dataclass
class SongGenPlan:
    """生成前的音乐曲式与调速先验计划。"""

    genre: str
    language: str
    instrumental: bool
    tempo_bpm: int
    musical_key: str
    meter: str
    target_duration_sec: float
    resolved_prompt: str
    gguf_quant: str
    mem_saver: bool
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SongGenResult:
    """交付给 VMD Studio 主仓的标准 JSON 信封。"""

    ok: bool
    schema_version: str = ACE_MUSIC_RESULT_SCHEMA
    backend_used: str = "mock"
    engine_model: str = "ace_music_v1_flash"
    audio_path: str = ""
    dry_vocal_path: str = ""
    drums_stem_path: str = ""
    bass_stem_path: str = ""
    abc_score_path: str = ""
    plan_json_path: str = ""
    lyric_sem_path: str = ""
    subtitles: list[dict[str, Any]] = field(default_factory=list)
    requested_duration_sec: float = 0.0
    actual_duration_sec: float = 0.0
    sample_rate_hz: int = 48000
    channels: int = 2
    tempo_bpm: int = 120
    musical_key: str = "C"
    meter: str = "4/4"
    seed: int = 42
    vram_released: bool = True
    duration_is_advisory: bool = True
    requires_cadence_cut_lock: bool = True
    attribution_required: str = "ACE Music (https://acemusic.ai)"
    warnings: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
