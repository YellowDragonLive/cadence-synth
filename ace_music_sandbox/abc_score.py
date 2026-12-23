"""ABC 记谱法解析、校验、半音移调、八度升降与骨架生成（纯标准库）。

供本地 Agent 或工作台在调用渲染器前：
  1. 先生成或读取 `.abc` 旋律与和弦谱；
  2. 对主旋律与伴奏和弦做精确半音移调（`transpose_abc`）或人声升降八度（`shift_abc_octave`）；
  3. 提取谱面内嵌的 `Q:`(BPM)、`K:`(调号)、`M:`(拍号) 与小节数校验结构一致性。
"""
from __future__ import annotations

import re
from typing import Any

_CHROMATIC_SHARP: tuple[str, ...] = (
    "C", "^C", "D", "^D", "E", "F", "^F", "G", "^G", "A", "^A", "B"
)
_KEY_SEMITONES: dict[str, int] = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4,
    "F": 5, "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9,
    "A#": 10, "Bb": 10, "B": 11,
}
_SEMITONE_TO_KEY_MAJOR: tuple[str, ...] = (
    "C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"
)
_NOTE_BASE_SEMITONE: dict[str, int] = {
    "C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11
}
_HEADER_RE = re.compile(r"^([A-Za-z]):\s*(.*)$")
# 匹配引号内和弦名（跳过）或 ABC 音符 token：升降号 + 音名 + 八度标记
_TOKEN_RE = re.compile(r'("[^"]*")|(\^{1,2}|_{1,2}|=)?([A-Ga-g])(,+|' + "'" + '+)?')
_CHORD_ROOT_RE = re.compile(r'^"([A-G])([#b]?)(.*)"$')


def parse_abc_metadata(abc_text: str) -> dict[str, Any]:
    """解析 ABC 谱头元数据与有效小节数。"""
    meta: dict[str, Any] = {
        "reference": "1",
        "title": "Untitled",
        "meter": "4/4",
        "unit_length": "1/8",
        "tempo_bpm": 120,
        "key": "C",
        "bars": 0,
    }
    body_lines: list[str] = []
    for raw_line in (abc_text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("%"):
            continue
        m = _HEADER_RE.match(line)
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "X":
                meta["reference"] = val
            elif tag == "T":
                meta["title"] = val
            elif tag == "M":
                meta["meter"] = val
            elif tag == "L":
                meta["unit_length"] = val
            elif tag == "Q":
                qm = re.search(r"(\d+)\s*$", val)
                if qm:
                    meta["tempo_bpm"] = int(qm.group(1))
            elif tag == "K":
                meta["key"] = val
        else:
            body_lines.append(line)

    joined_body = " ".join(body_lines)
    bars = [b.strip() for b in joined_body.split("|") if b.strip() and not b.strip().startswith(":")]
    meta["bars"] = len(bars)
    return meta


def _midi_to_abc_pitch(midi_note: int) -> str:
    """将 MIDI 音高编号还原为标准 ABC 记谱音符（C4=60 -> C, C5=72 -> c）。"""
    clamped = max(24, min(108, int(midi_note)))
    octave = (clamped // 12) - 1
    pc = clamped % 12
    tok = _CHROMATIC_SHARP[pc]
    acc = "^" if tok.startswith("^") else ""
    letter = tok[-1]
    if octave <= 4:
        marks = "," * (4 - octave)
        return f"{acc}{letter}{marks}"
    marks = "'" * (octave - 5)
    return f"{acc}{letter.lower()}{marks}"


def _abc_token_to_midi(acc: str, letter: str, oct_marks: str) -> int:
    base = _NOTE_BASE_SEMITONE[letter.upper()]
    octave = 4 if letter.isupper() else 5
    if oct_marks:
        octave += oct_marks.count("'") - oct_marks.count(",")
    offset = 0
    if acc == "^":
        offset = 1
    elif acc == "^^":
        offset = 2
    elif acc == "_":
        offset = -1
    elif acc == "__":
        offset = -2
    return (octave + 1) * 12 + base + offset


def _transpose_chord_symbol(chord_quoted: str, semitones: int) -> str:
    m = _CHORD_ROOT_RE.match(chord_quoted)
    if not m:
        return chord_quoted
    root_name = m.group(1) + m.group(2)
    suffix = m.group(3)
    semi = (_KEY_SEMITONES.get(root_name, 0) + semitones) % 12
    new_root = _SEMITONE_TO_KEY_MAJOR[semi]
    return f'"{new_root}{suffix}"'


def transpose_abc(abc_text: str, semitones: int) -> str:
    """对整份 ABC 乐谱（含 K: 调号、引号和弦符号与全部旋律音符）执行精确半音移调。"""
    if semitones == 0:
        return abc_text

    out_lines: list[str] = []
    for raw_line in abc_text.splitlines():
        stripped = raw_line.strip()
        hm = _HEADER_RE.match(stripped)
        if hm:
            tag, val = hm.group(1), hm.group(2).strip()
            if tag == "K":
                km = re.match(r"^([A-G][#b]?)(m|min|maj)?(.*)$", val)
                if km:
                    k_root, k_mode, k_rest = km.group(1), km.group(2) or "", km.group(3) or ""
                    new_semi = (_KEY_SEMITONES.get(k_root, 0) + semitones) % 12
                    out_lines.append(f"K:{_SEMITONE_TO_KEY_MAJOR[new_semi]}{k_mode}{k_rest}")
                    continue
            out_lines.append(raw_line)
            continue
        if stripped.startswith("%") or not stripped:
            out_lines.append(raw_line)
            continue

        def _repl(match: re.Match[str]) -> str:
            chord_q, acc, letter, oct_m = match.groups()
            if chord_q:
                return _transpose_chord_symbol(chord_q, semitones)
            midi = _abc_token_to_midi(acc or "", letter, oct_m or "")
            return _midi_to_abc_pitch(midi + semitones)

        out_lines.append(_TOKEN_RE.sub(_repl, raw_line))

    return "\n".join(out_lines) + ("\n" if abc_text.endswith("\n") else "")


def shift_abc_octave(abc_text: str, octaves: int = 1) -> str:
    """保持调号与和弦根音不变，仅将旋律音高整体升降 N 个八度（适配男女声不同音域）。"""
    if octaves == 0:
        return abc_text
    delta = int(octaves) * 12
    out_lines: list[str] = []
    for raw_line in abc_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("%") or _HEADER_RE.match(stripped):
            out_lines.append(raw_line)
            continue

        def _repl(match: re.Match[str]) -> str:
            chord_q, acc, letter, oct_m = match.groups()
            if chord_q:
                return chord_q
            midi = _abc_token_to_midi(acc or "", letter, oct_m or "")
            return _midi_to_abc_pitch(midi + delta)

        out_lines.append(_TOKEN_RE.sub(_repl, raw_line))
    return "\n".join(out_lines) + ("\n" if abc_text.endswith("\n") else "")


def generate_reference_abc(
    *,
    title: str,
    bpm: int = 120,
    musical_key: str = "C",
    meter: str = "4/4",
    duration_sec: float = 30.0,
) -> str:
    """生成结构合法、可被 SheetSage2 / Flash / MIDI 工具链直接解析的确定性 ABC 乐谱骨架。"""
    sec_per_bar = (60.0 / max(40, bpm)) * 4.0
    total_bars = max(4, int(round(duration_sec / sec_per_bar)))
    is_minor = musical_key.endswith("m")
    root = musical_key[:-1] if is_minor else musical_key
    prog = (
        [f'"{root}m"A2 c2 e2 c2', '"F"F2 A2 c2 A2', '"C"G2 c2 e2 g2', '"G"G2 B2 d2 B2']
        if is_minor
        else [f'"{root}"C2 E2 G2 c2', '"G"D2 G2 B2 d2', '"Am"E2 A2 c2 e2', '"F"F2 A2 c2 A2']
    )
    bars = [prog[i % len(prog)] for i in range(total_bars)]
    lines = [
        "X:1",
        f"T:{title}",
        f"M:{meter}",
        "L:1/8",
        f"Q:1/4={int(bpm)}",
        f"K:{musical_key}",
    ]
    for idx in range(0, len(bars), 4):
        chunk = " | ".join(bars[idx : idx + 4])
        lines.append(f"| {chunk} |")
    return "\n".join(lines) + "\n"
