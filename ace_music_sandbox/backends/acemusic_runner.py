"""官方 `acemusic` CLI 与远端/本地 HTTP 服务驱动器（含 8GB 显存强制释放钩子）。

严格对齐 upstream `ACE-Music/ACE-Music-V1-Flash` CLI 契约：
  - `acemusic run "<desc>" --lyrics-file words.txt --duration N --abc --seed S -o out.flac --json --quiet`
  - `--cover <ref.wav>` 支持基于 SheetSage2 ABC 乐谱的翻唱；
  - `finally` 块在 `release_vram_after_run=True` 时自动调用 `acemusic service stop` 彻底卸载后台模型。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any

from ace_music_sandbox.contracts import SongGenPlan, SongGenRequest, SongGenResult, load_defaults
from ace_music_sandbox.gpu_guard import acquire_gpu_file_lock, stop_acemusic_daemon
from ace_music_sandbox.lyric_sem_bridge import compile_prior_lyric_sem
from ace_music_sandbox.stems import extract_stems_from_mix, probe_media_duration_sec


def build_acemusic_cli_command(
    *,
    exe_path: str,
    out_audio: Path,
    lyrics_file: Path | None,
    req: SongGenRequest,
    plan: SongGenPlan,
) -> list[str]:
    cmd = [
        exe_path,
        "run",
        plan.resolved_prompt,
        "--duration",
        str(int(round(plan.target_duration_sec))),
        "--seed",
        str(int(req.seed)),
        "-o",
        str(out_audio),
        "--json",
        "--quiet",
    ]
    if lyrics_file is not None:
        cmd.extend(["--lyrics-file", str(lyrics_file)])
    if req.write_abc:
        cmd.append("--abc")
    if req.cover_audio_path:
        cmd.extend(["--cover", str(Path(req.cover_audio_path).resolve())])
    return cmd


def _run_http_session(
    base_url: str,
    out_audio: Path,
    req: SongGenRequest,
    plan: SongGenPlan,
) -> dict[str, Any]:
    """支持将生成任务卸载到局域网另一台大显存机器（本地 8GB 显卡零显存消耗）。"""
    payload = {
        "description": plan.resolved_prompt,
        "lyrics": "" if plan.instrumental else (req.lyrics or ""),
        "duration": int(round(plan.target_duration_sec)),
        "seed": int(req.seed),
        "abc": bool(req.write_abc),
    }
    req_obj = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/sessions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req_obj, timeout=600) as resp:
        meta = json.loads(resp.read().decode("utf-8"))

    dl_url = meta.get("audio_url") or f"{base_url.rstrip('/')}/api/sessions/{meta['id']}/audio"
    with urllib.request.urlopen(dl_url, timeout=300) as audio_resp:
        out_audio.write_bytes(audio_resp.read())
    return meta


def run_acemusic_backend(
    req: SongGenRequest,
    plan: SongGenPlan,
    lyric_bundle: dict[str, Any],
    *,
    mode: str = "acemusic_cli",
) -> SongGenResult:
    t_start = time.monotonic()
    cfg = load_defaults()
    v_prof = cfg["vram_profiles"][req.vram_profile]
    should_release = bool(v_prof["release_vram_after_run"])

    out_dir = Path(req.out_dir or ".").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = (req.title_slug or "ace_song").strip() or "ace_song"
    out_audio = out_dir / f"{slug}.wav"

    vram_freed = True
    upstream_meta: dict[str, Any] = {}

    if mode == "acemusic_http":
        url = os.environ.get("ACE_MUSIC_HTTP_URL", "").strip() or str(cfg["default_http_url"])
        upstream_meta = _run_http_session(url, out_audio, req, plan)
    else:
        exe = os.environ.get("ACEMUSIC_CLI_BIN", "").strip() or shutil.which("acemusic")
        if not exe:
            raise FileNotFoundError("未找到 `acemusic` CLI，请先安装官方客户端或设置 ACEMUSIC_CLI_BIN。")

        lyrics_file: Path | None = None
        if not plan.instrumental and (req.lyrics or "").strip():
            lyrics_file = out_dir / f"{slug}_lyrics.txt"
            lyrics_file.write_text(req.lyrics.strip() + "\n", encoding="utf-8")

        cmd = build_acemusic_cli_command(
            exe_path=str(exe),
            out_audio=out_audio,
            lyrics_file=lyrics_file,
            req=req,
            plan=plan,
        )
        with acquire_gpu_file_lock():
            try:
                if req.lora_path:
                    subprocess.run(
                        [
                            str(exe),
                            "service",
                            "start",
                            "--lora",
                            str(Path(req.lora_path).resolve()),
                            "--lora-scale",
                            str(float(req.lora_scale)),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=180,
                        check=False,
                    )
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900, check=False)
                if proc.returncode != 0 or not out_audio.is_file():
                    err_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
                    return SongGenResult(
                        ok=False,
                        backend_used="acemusic_cli",
                        engine_model=req.engine_model,
                        error=f"acemusic run 失败 (code={proc.returncode}): {err_tail}",
                        elapsed_ms=int((time.monotonic() - t_start) * 1000),
                    )
                try:
                    upstream_meta = json.loads((proc.stdout or "{}").strip().splitlines()[-1])
                except json.JSONDecodeError:
                    upstream_meta = {}
            finally:
                if should_release:
                    vram_freed = stop_acemusic_daemon(exe)

    actual_dur = (
        float(upstream_meta.get("seconds") or 0.0)
        or probe_media_duration_sec(out_audio)
        or plan.target_duration_sec
    )
    actual_dur = round(actual_dur, 3)

    upstream_plan = upstream_meta.get("plan") or {}
    eff_bpm = int(upstream_plan.get("tempo") or plan.tempo_bpm)
    eff_key = str(upstream_plan.get("key") or plan.musical_key)
    eff_meter = str(upstream_plan.get("metre") or plan.meter)

    lyric_bundle = compile_prior_lyric_sem(
        lyrics="" if plan.instrumental else req.lyrics,
        duration_sec=actual_dur,
        genre=req.genre,
        bpm=eff_bpm,
    )

    dry_vocal_path = ""
    if req.extract_stems and not plan.instrumental:
        dry_vocal_path = extract_stems_from_mix(out_audio, out_dir, stem_prefix=slug).get("dry_vocal_path", "")

    abc_cand = Path(str(upstream_meta.get("score_file") or out_dir / f"{slug}.abc"))
    abc_path = str(abc_cand) if abc_cand.is_file() else ""

    plan_path = out_dir / f"{slug}_plan.json"
    merged_plan = {**plan.to_dict(), "upstream_plan": upstream_plan}
    plan_path.write_text(json.dumps(merged_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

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
        backend_used=mode,
        engine_model=req.engine_model,
        audio_path=str(out_audio),
        dry_vocal_path=dry_vocal_path,
        abc_score_path=abc_path,
        plan_json_path=str(plan_path),
        lyric_sem_path=lyric_sem_path,
        subtitles=lyric_bundle.get("subtitles") or [],
        requested_duration_sec=plan.target_duration_sec,
        actual_duration_sec=actual_dur,
        tempo_bpm=eff_bpm,
        musical_key=eff_key,
        meter=eff_meter,
        seed=int(req.seed),
        vram_released=vram_freed,
        warnings=list(plan.warnings),
        elapsed_ms=int((time.monotonic() - t_start) * 1000),
    )
