"""VMD Studio 流派到 ACE-Music-V1-Flash 高遵循度提示词编译器。

核心经验固化：
  1. 实测表明，非英语歌曲在「风格描述语言 == 歌词目标语言」时唱腔与咬字准确度显著提升；
  2. 对国风 `tragic_opera`（京昆重戏腔词根）自动发出审美预警，推荐改走纯器乐、国潮电子或挂载戏腔 LoRA；
  3. 自动根据 `8gb_safe` 档位区分「有人声用 Q8_0 保歌词召回率、纯器乐用 Q4_0 省显存」。
"""
from __future__ import annotations

import re
from ace_music_sandbox.contracts import SongGenPlan, SongGenRequest, load_defaults

_OPERA_RISK_KEYWORDS: tuple[str, ...] = (
    "戏腔", "京剧", "昆曲", "青衣", "花旦", "水袖戏", "梨园", "锣鼓经", "qawwali"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_JA_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_KO_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_SECTION_TAG_RE = re.compile(r"^\s*\[[^\]]+\]\s*$")
_STAGE_NOTE_RE = re.compile(r"^\s*[（(].*[）)]\s*$")


def count_sung_lyric_lines(lyrics: str) -> int:
    """统计剔除段落标签与器乐括号提示后的真实待唱行数。"""
    count = 0
    for raw in (lyrics or "").splitlines():
        line = raw.strip()
        if not line or _SECTION_TAG_RE.match(line) or _STAGE_NOTE_RE.match(line):
            continue
        count += 1
    return count


def estimate_min_lyric_duration_sec(lyrics: str, bpm: int) -> tuple[int, float]:
    """按 BPM 与真实待唱行数估算避免末尾截断的安全建议时长（实测标定自 Q8_0 112 BPM 34行案例）。"""
    n_lines = count_sung_lyric_lines(lyrics)
    if n_lines <= 0:
        return 0, 0.0
    eff_bpm = max(40, min(220, int(bpm or 120)))
    # 实测 112 BPM 34 行中文在 90s 处截断末尾 4 句（约差 15s）-> 每行约 5.2 拍（下限 2.6s）+ 12s 前后奏与间奏缓冲
    sec_per_line = max(2.6, 5.2 * (60.0 / eff_bpm))
    intro_outro_buf = 8.0 if n_lines <= 18 else 12.0
    recommended = n_lines * sec_per_line + intro_outro_buf
    return n_lines, round(recommended, 1)


def detect_lyrics_language(lyrics: str, fallback: str = "zh") -> str:
    """轻量启发式检测歌词主语种，避免提示词与歌词语言错配。"""
    txt = (lyrics or "").strip()
    if not txt:
        return "instrumental"
    if _JA_KANA_RE.search(txt):
        return "ja"
    if _KO_HANGUL_RE.search(txt):
        return "ko"
    if _CJK_RE.search(txt):
        return "zh"
    return fallback if fallback != "instrumental" else "en"


def build_song_plan(req: SongGenRequest) -> SongGenPlan:
    """根据请求与流派档案编译生成前先验计划（SongGenPlan）。"""
    warnings = req.validate()
    cfg = load_defaults()
    g_map = cfg["genre_profiles"]
    g_prof = g_map.get(req.genre) or g_map["kpop"]
    v_prof = cfg["vram_profiles"][req.vram_profile]

    is_inst = bool(req.instrumental or g_prof.get("instrumental_only", False) or not (req.lyrics or "").strip())
    eff_lang = "instrumental" if is_inst else (req.language or detect_lyrics_language(req.lyrics))

    if not is_inst and req.lyrics:
        detected = detect_lyrics_language(req.lyrics, fallback=eff_lang)
        if detected in ("zh", "ja", "ko") and detected != eff_lang:
            warnings.append(
                f"检测到歌词包含 `{detected}` 字符，但 language 设为 `{eff_lang}`；建议保持一致以免咬字跑偏。"
            )

    bpm = int(req.bpm if (req.bpm and 40 <= req.bpm <= 220) else g_prof["default_bpm"])
    m_key = (req.musical_key or g_prof["default_key"]).strip()
    meter = (req.meter or g_prof["default_meter"]).strip()

    target_duration = float(req.duration_sec)
    if not is_inst and req.lyrics:
        n_lines, min_dur = estimate_min_lyric_duration_sec(req.lyrics, bpm)
        if n_lines > 0 and target_duration < min_dur:
            safe_dur = min(600.0, float(((int(min_dur) + 4) // 5) * 5))
            warnings.append(
                f"DURATION_AUTO_EXPANDED: 传入时长 {target_duration:.0f}s 仅作参考；当前歌词共 {n_lines} 行待唱（{bpm} BPM），"
                f"估算自然唱完需约 {min_dur:.0f}s，已自动放宽目标时长至 {safe_dur:.0f}s（避免末尾截断，以 AI 自然产出收束优先）。"
            )
            target_duration = safe_dur

    # 优先选取与演唱语言同语种的官方级风格模板
    lang_prompt_key = f"prompt_{eff_lang}"
    base_template = str(g_prof.get(lang_prompt_key) or g_prof.get("prompt_zh") or g_prof["prompt_en"])

    user_desc = (req.description or "").strip()
    combined_check = f"{user_desc} {req.lyrics}"
    if any(kw in combined_check.lower() for kw in _OPERA_RISK_KEYWORDS) and not is_inst and not req.lora_path:
        warnings.append(
            "GENRE_ADVISORY: 检测到传统戏腔/民族唱腔关键词。ACE-Music-V1-Flash 基础模型在重戏腔装饰音上易显生硬，"
            "建议：(1) 开启 --instrumental 生成纯器乐古风伴奏；(2) 改用 cyber_guofeng / 现代流行古风；或 (3) 传入 --lora 挂载古风戏腔微调权重。"
        )
    elif req.genre == "guofeng" and not is_inst and g_prof.get("vocal_caution"):
        warnings.append(str(g_prof["vocal_caution"]))

    parts: list[str] = [user_desc] if user_desc else [base_template]
    if user_desc and req.genre in g_map:
        parts.append(base_template)

    if eff_lang == "zh":
        parts.append(f"速度 {bpm} BPM，{m_key} 调，{meter} 拍，编曲结构完整，结尾自然收束。")
    else:
        mode_tag = "Pure instrumental studio recording, no vocals." if is_inst else "Sing supplied lyrics clearly in order with complete musical ending."
        parts.append(f"{bpm} BPM, key of {m_key}, {meter} time. {mode_tag}")

    quant = str(
        v_prof["instrumental_gguf_quant"] if is_inst else v_prof["vocal_gguf_quant"]
    )
    return SongGenPlan(
        genre=req.genre,
        language=eff_lang,
        instrumental=is_inst,
        tempo_bpm=bpm,
        musical_key=m_key,
        meter=meter,
        target_duration_sec=round(target_duration, 2),
        resolved_prompt=" ".join(p.strip() for p in parts if p.strip()),
        gguf_quant=quant,
        mem_saver=bool(v_prof["mem_saver"]),
        warnings=warnings,
    )
