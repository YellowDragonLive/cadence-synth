"""先验结构化歌词 -> VMD Studio `vmd_lyric_sem.v1` 语义轨道与字幕无缝桥接编译器。

设计目标：
  - 将 ACE-Music-V1-Flash 输入的结构化歌词（含 `[Intro]` / `[Verse]` / `[Chorus]` / `[Bridge]` / `[Outro]`）
    与实测落盘时长 `actual_duration_sec` 直接对齐，输出 100% 兼容主仓 `lyric_sem_compiler.compile_lyric_plan()`
    的 `vmd_lyric_sem.v1` JSON 文档、标准双语/单语 `subtitles` 数组与换气点 `breaths`；
  - 内置相容平滑守卫，杜绝 `section_moods` 触发主仓 `compat_max_cost >= 4.5` 的硬冲突跳变报错。
"""
from __future__ import annotations

import re
from typing import Any

from ace_music_sandbox.contracts import LYRIC_SEM_SCHEMA, load_defaults

_SECTION_TAG_RE = re.compile(r"^\[\s*([A-Za-z0-9_\-\s\u4e00-\u9fff]+)\s*\]$")

ALLOWED_MOODS: tuple[str, ...] = (
    "tragic_opera",
    "poetic_ink",
    "heroic_martial",
    "court_grace",
    "playful_folk",
    "cyber_guofeng",
)
# 与主仓 lyric_lexicon.json 完全对齐的核心意象与手势词根
_IMAGERY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "moon": ("月", "星", "夜", "银河", "黄昏", "破晓", "moon", "star", "night"),
    "wind": ("风", "云", "苍穹", "山海", "远方", "wind", "sky", "cloud", "breeze"),
    "flower": ("花", "桃花", "樱", "春", "盛夏", "芳华", "flower", "bloom", "petal", "spring"),
    "snow": ("雪", "霜", "寒", "冰", "冬", "白发", "snow", "frost", "ice", "winter"),
    "rain": ("雨", "泪", "烟雨", "泣", "潮湿", "心碎", "rain", "tear", "cry", "storm"),
    "ember": ("火", "灯", "烬", "燃", "红纱", "烛", "烟花", "fire", "flame", "ember", "neon", "burn"),
}
_MOOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "tragic_opera": ("断肠", "泪", "寒夜", "悲", "沧桑", "遗憾", "心碎", "宿命", "孤"),
    "poetic_ink": ("烟雨", "岁月", "年轮", "回忆", "风吹", "黄昏", "水墨", "流连", "从前"),
    "heroic_martial": ("江湖", "剑", "战", "千军", "山海", "苍穹", "刀锋", "赴汤蹈火"),
    "court_grace": ("长安", "风雅", "礼乐", "霓裳", "红纱", "提笔", "宫"),
    "playful_folk": ("笑颜", "欢喜", "甜", "盛夏", "桃花", "轻快", "happy", "smile", "sweet", "dance"),
    "cyber_guofeng": ("电音", "狂欢", "炽热", "耀眼", "摇滚", "呐喊", "neon", "cyber", "bass", "drop", "fire"),
}
_GESTURE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "heart": ("心", "爱", "回忆", "梦", "情", "heart", "love", "feel", "soul"),
    "moon_gaze": ("月", "星", "天", "夜", "光", "sky", "moon", "star", "light"),
    "open_wind": ("风", "飞", "海", "自由", "狂欢", "fly", "wind", "free", "open", "high"),
    "bow_low": ("泪", "霜", "落", "沉", "叹", "fall", "low", "tear"),
    "turn_away": ("离", "别", "转身", "远", "过往", "leave", "turn", "away", "gone"),
}
# 防止跨桶硬冲突跳变（如 tragic_opera <-> playful_folk 互斥）的中继平滑表
_SAFE_BRIDGE_MOOD: dict[tuple[str, str], str] = {
    ("tragic_opera", "playful_folk"): "poetic_ink",
    ("playful_folk", "tragic_opera"): "poetic_ink",
    ("tragic_opera", "cyber_guofeng"): "heroic_martial",
    ("cyber_guofeng", "tragic_opera"): "heroic_martial",
}


def _normalize_section(raw_tag: str) -> str:
    low = raw_tag.strip().lower()
    if any(k in low for k in ("intro", "前奏", "引子")):
        return "intro"
    if any(k in low for k in ("pre-chorus", "prechorus", "导歌", "预副歌")):
        return "pre_chorus"
    if any(k in low for k in ("chorus", "hook", "drop", "副歌", "高潮")):
        return "chorus"
    if any(k in low for k in ("bridge", "interlude", "solo", "桥段", "间奏")):
        return "bridge"
    if any(k in low for k in ("outro", "ending", "尾奏", "结尾")):
        return "outro"
    return "verse"


def _section_energy_and_cam(section: str) -> tuple[float, str]:
    table: dict[str, tuple[float, str]] = {
        "intro": (0.22, "wide_pan"),
        "verse": (0.46, "medium_hold"),
        "pre_chorus": (0.66, "close_push"),
        "chorus": (0.88, "auto"),
        "bridge": (0.58, "close_push"),
        "outro": (0.26, "wide_pan"),
    }
    return table.get(section, (0.48, "auto"))


def parse_structured_lyrics(lyrics: str) -> list[dict[str, str]]:
    """解析带段落标签 `[Verse]` / `[Chorus]` 的歌词文本为有序行结构。"""
    cur_sec = "verse"
    entries: list[dict[str, str]] = []
    for raw in (lyrics or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        m = _SECTION_TAG_RE.match(s)
        if m:
            cur_sec = _normalize_section(m.group(1))
            continue
        # 跳过纯器乐括号舞台提示，如 (Guitar Solo)
        if s.startswith("(") and s.endswith(")") and len(s) <= 28:
            continue
        entries.append({"section": cur_sec, "text": s})
    return entries


def _infer_line_semantics(
    text: str,
    section: str,
    default_mood: str,
    prev_mood: str,
) -> tuple[str, list[str], str]:
    low = text.lower()
    imageries: list[str] = []
    for img, kws in _IMAGERY_KEYWORDS.items():
        if any(k in low for k in kws):
            imageries.append(img)
    if not imageries:
        imageries = ["ember"] if section == "chorus" and default_mood == "cyber_guofeng" else ["moon"]

    best_mood = default_mood
    best_hits = 0
    for md, kws in _MOOD_KEYWORDS.items():
        hits = sum(1 for k in kws if k in low)
        if hits > best_hits:
            best_hits = hits
            best_mood = md

    if prev_mood and (prev_mood, best_mood) in _SAFE_BRIDGE_MOOD:
        best_mood = _SAFE_BRIDGE_MOOD[(prev_mood, best_mood)]

    intent = "open_wind" if section == "chorus" else "calm_rest"
    for gi, kws in _GESTURE_KEYWORDS.items():
        if any(k in low for k in kws):
            intent = gi
            break

    return best_mood, imageries[:2], intent


def compile_prior_lyric_sem(
    *,
    lyrics: str,
    duration_sec: float,
    genre: str = "kpop",
    bpm: int = 120,
) -> dict[str, Any]:
    """将先验歌词与真实音频总时长编译为 `vmd_lyric_sem.v1` + 字幕与换气表。"""
    dur = round(max(1.0, float(duration_sec)), 3)
    cfg = load_defaults()
    g_prof = cfg["genre_profiles"].get(genre) or cfg["genre_profiles"]["kpop"]
    default_mood = str(g_prof.get("default_mood") or "poetic_ink")
    if default_mood not in ALLOWED_MOODS:
        default_mood = "poetic_ink"

    parsed = parse_structured_lyrics(lyrics)
    if not parsed:
        # 纯器乐曲目：生成三段平滑器乐情绪锚点（起幅 -> 展开 -> 收尾），确保舞台灯光与海天照常演进
        t_mid1 = round(dur * 0.25, 3)
        t_mid2 = round(dur * 0.78, 3)
        return {
            "lyric_sem": {
                "schema_version": LYRIC_SEM_SCHEMA,
                "lexicon_version": "1",
                "duration_sec": dur,
                "genre": genre,
                "bpm": int(bpm),
                "instrumental": True,
                "lines": [
                    {
                        "t0": 0.0,
                        "t1": t_mid1,
                        "text": "",
                        "section": "intro",
                        "mood": default_mood,
                        "imagery": ["moon"],
                        "gesture_intent": "calm_rest",
                        "energy": 0.25,
                        "camera_hint": "wide_pan",
                        "confidence": 0.85,
                    },
                    {
                        "t0": t_mid1,
                        "t1": t_mid2,
                        "text": "",
                        "section": "chorus",
                        "mood": default_mood,
                        "imagery": ["wind"],
                        "gesture_intent": "open_wind",
                        "energy": 0.76,
                        "camera_hint": "auto",
                        "confidence": 0.85,
                    },
                    {
                        "t0": t_mid2,
                        "t1": dur,
                        "text": "",
                        "section": "outro",
                        "mood": default_mood,
                        "imagery": ["moon"],
                        "gesture_intent": "calm_rest",
                        "energy": 0.26,
                        "camera_hint": "wide_pan",
                        "confidence": 0.85,
                    },
                ],
            },
            "subtitles": [],
            "breaths": [],
        }

    # 留出自然前奏起幅与尾奏收势留白（对齐 vocal_arc_planner 的前奏蓄势与尾奏身韵）
    intro_pad = min(4.0, round(dur * 0.10, 3)) if dur >= 14.0 else 0.6
    outro_pad = min(3.5, round(dur * 0.08, 3)) if dur >= 14.0 else 0.5
    active_span = max(1.0, dur - intro_pad - outro_pad)
    n_lines = len(parsed)
    slot_sec = active_span / n_lines
    breath_gap = min(0.32, round(slot_sec * 0.12, 3))

    sem_lines: list[dict[str, Any]] = []
    subtitles: list[dict[str, Any]] = []
    breaths: list[dict[str, Any]] = []
    prev_mood = default_mood

    for idx, item in enumerate(parsed):
        sec_name = item["section"]
        text = item["text"]
        t0 = round(intro_pad + idx * slot_sec, 3)
        t1 = round(min(dur - outro_pad, intro_pad + (idx + 1) * slot_sec - breath_gap), 3)
        if t1 <= t0 + 0.15:
            t1 = round(min(dur, t0 + max(0.2, slot_sec * 0.85)), 3)

        mood, imageries, intent = _infer_line_semantics(text, sec_name, default_mood, prev_mood)
        prev_mood = mood
        energy, cam_hint = _section_energy_and_cam(sec_name)

        sem_lines.append(
            {
                "t0": t0,
                "t1": t1,
                "text": text,
                "section": sec_name,
                "mood": mood,
                "imagery": imageries,
                "gesture_intent": intent,
                "energy": energy,
                "camera_hint": cam_hint,
                "confidence": 0.88,
            }
        )
        subtitles.append({"t0": t0, "t1": t1, "text": text})

        next_start = round(intro_pad + (idx + 1) * slot_sec, 3)
        if idx < n_lines - 1 and next_start - t1 >= 0.12:
            breaths.append({"start": t1, "end": next_start, "strength": 0.82})

    return {
        "lyric_sem": {
            "schema_version": LYRIC_SEM_SCHEMA,
            "lexicon_version": "1",
            "duration_sec": dur,
            "genre": genre,
            "bpm": int(bpm),
            "instrumental": False,
            "lines": sem_lines,
        },
        "subtitles": subtitles,
        "breaths": breaths,
    }
