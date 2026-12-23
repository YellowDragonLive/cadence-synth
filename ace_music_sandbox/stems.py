"""干声（Dry Vocal）与鼓/贝斯分轨提取及静音底噪校验器。

直接服务于 VMD Studio：
  - `ShowSpec.dry_vocal_path` / `lipsync_vmd_service.py`（零伴奏干扰日语五元音口型）；
  - `vocal_arc_planner.py`（前奏/间奏静音门控，杜绝无词乱动）；
  - `cadence-cut`（纯净鼓点瞬态节拍锁定）。
"""
from __future__ import annotations

import array
import math
import shutil
import subprocess
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class WavAuditStats:
    duration_sec: float
    sample_rate_hz: int
    channels: int
    rms_amplitude: float
    peak_amplitude: float
    is_valid_non_silent: bool


def audit_wav_file(wav_path: Path) -> WavAuditStats:
    """快速读取 PCM WAV 头与峰值/均方根幅度，拦截空文件或全零损坏音轨。"""
    with wave.open(str(wav_path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        n_frames = wf.getnframes()
        dur = n_frames / float(sr) if sr > 0 else 0.0
        if sw != 2 or n_frames == 0:
            return WavAuditStats(round(dur, 3), sr, ch, 0.0, 0.0, n_frames > 0)

        # 均匀抽样最多 64,000 帧做极速能量体检
        step_frames = max(1, n_frames // 64000)
        raw = wf.readframes(min(n_frames, 64000 * step_frames))
        samples = array.array("h")
        samples.frombytes(raw)
        if sys_is_big_endian():
            samples.byteswap()

        stride = max(1, ch * step_frames)
        picked = samples[::stride]
        if not picked:
            return WavAuditStats(round(dur, 3), sr, ch, 0.0, 0.0, False)

        peak = max(abs(x) for x in picked) / 32768.0
        sq_sum = sum((x / 32768.0) ** 2 for x in picked)
        rms = math.sqrt(sq_sum / len(picked))
        return WavAuditStats(
            duration_sec=round(dur, 3),
            sample_rate_hz=sr,
            channels=ch,
            rms_amplitude=round(rms, 5),
            peak_amplitude=round(peak, 5),
            is_valid_non_silent=(peak >= 0.005 and dur >= 0.5),
        )


def sys_is_big_endian() -> bool:
    import sys
    return sys.byteorder == "big"


def probe_media_duration_sec(audio_path: Path) -> float:
    """实测落盘音频真实秒数（优先标准库读 WAV，FLAC/MP3 自动回落 ffprobe）。"""
    if audio_path.suffix.lower() == ".wav" and audio_path.is_file():
        return audit_wav_file(audio_path).duration_sec
    ffprobe = shutil.which("ffprobe")
    if ffprobe and audio_path.is_file():
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        try:
            return round(float((proc.stdout or "").strip()), 3)
        except ValueError:
            pass
    return 0.0


def extract_stems_from_mix(
    mix_path: Path,
    out_dir: Path,
    *,
    stem_prefix: str = "ace_song",
) -> dict[str, str]:
    """按「demucs -> ffmpeg 中置人声频带带通隔离」两级策略为真实混音提取干声参考轨。

    注：Mock 模式下由 `mock_synth` 直接合成零串音真分轨，不走本函数。
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    demucs_bin = shutil.which("demucs")
    if demucs_bin:
        proc = subprocess.run(
            [demucs_bin, "--two-stems=vocals", "-n", "htdemucs", "-o", str(out_dir / "_demucs"), str(mix_path)],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        cand_vocal = out_dir / "_demucs" / "htdemucs" / mix_path.stem / "vocals.wav"
        if proc.returncode == 0 and cand_vocal.is_file():
            dst_vocal = out_dir / f"{stem_prefix}_dry_vocal.wav"
            shutil.copy2(cand_vocal, dst_vocal)
            return {"dry_vocal_path": str(dst_vocal.resolve()), "method": "demucs_htdemucs"}

    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        dst_vocal = out_dir / f"{stem_prefix}_dry_vocal.wav"
        # 提取立体声中置人声分量 (0.5*(L+R)) 并做 160Hz~4600Hz 人声共振峰带通滤波供口型提取兜底
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(mix_path),
                "-af",
                "pan=mono|c0=0.5*c0+0.5*c1,highpass=f=160,lowpass=f=4600",
                "-ar",
                "48000",
                str(dst_vocal),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if proc.returncode == 0 and dst_vocal.is_file():
            return {"dry_vocal_path": str(dst_vocal.resolve()), "method": "ffmpeg_center_bandpass"}

    return {"dry_vocal_path": "", "method": "unavailable"}
