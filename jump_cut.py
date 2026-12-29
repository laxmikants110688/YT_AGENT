"""Auto Jump-Cut dead-air trimmer and pacing analyzer using FFmpeg silencedetect."""

from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path
from typing import Any


_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


def detect_silences(
    media_path: Path,
    *,
    noise_db: float = -32.0,
    min_silence_sec: float = 0.7,
) -> list[tuple[float, float]]:
    """Run FFmpeg silencedetect and return sorted (start, end) silence intervals in seconds."""
    if not Path(media_path).is_file():
        raise ValueError(f"Media file not found: {media_path}")
    if not 0.2 <= min_silence_sec <= 10.0:
        raise ValueError("min_silence_sec must be between 0.2 and 10.0 seconds.")
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats",
        "-i", str(media_path),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_silence_sec:.2f}",
        "-f", "null", "-",
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)
    silences: list[tuple[float, float]] = []
    current_start: float | None = None
    for line in result.stderr.splitlines():
        m_start = _SILENCE_START_RE.search(line)
        if m_start:
            current_start = float(m_start.group(1))
            continue
        m_end = _SILENCE_END_RE.search(line)
        if m_end and current_start is not None:
            end_val = float(m_end.group(1))
            if end_val > current_start:
                silences.append((round(current_start, 3), round(end_val, 3)))
            current_start = None
    return silences


def compute_keep_segments(
    duration: float,
    silences: list[tuple[float, float]],
    *,
    pad_sec: float = 0.12,
    min_segment_sec: float = 0.25,
) -> list[tuple[float, float]]:
    """Invert silence intervals into padded, merged active speech/action segments."""
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Media duration must be positive.")
    if not silences:
        return [(0.0, round(duration, 3))]

    # Shrink each silence by pad_sec on each side so word attacks/releases aren't clipped.
    cuts: list[tuple[float, float]] = []
    for start, end in sorted(silences):
        c_start = max(0.0, start + pad_sec)
        c_end = min(duration, end - pad_sec)
        if c_end - c_start >= 0.15:
            cuts.append((c_start, c_end))
    if not cuts:
        return [(0.0, round(duration, 3))]

    kept: list[tuple[float, float]] = []
    cursor = 0.0
    for c_start, c_end in cuts:
        if c_start - cursor >= min_segment_sec:
            kept.append((round(cursor, 3), round(c_start, 3)))
        cursor = max(cursor, c_end)
    if duration - cursor >= min_segment_sec:
        kept.append((round(cursor, 3), round(duration, 3)))
    return kept or [(0.0, round(duration, 3))]


def analyze_pacing(
    duration: float,
    silences: list[tuple[float, float]],
    words: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce pacing heatmap metrics (silence ratio, dead-air seconds, words/min, cuts/min)."""
    total_silence = sum(max(0.0, min(duration, e) - max(0.0, s)) for s, e in silences)
    keep = compute_keep_segments(duration, silences)
    trimmed_duration = sum(e - s for s, e in keep)
    saved_seconds = max(0.0, duration - trimmed_duration)
    word_count = len(words or [])
    wpm = round(word_count / (duration / 60.0), 1) if duration > 0 and word_count else 0.0
    cuts_per_min = round(max(0, len(keep) - 1) / (duration / 60.0), 1) if duration > 0 else 0.0
    return {
        "original_duration_sec": round(duration, 2),
        "trimmed_duration_sec": round(trimmed_duration, 2),
        "dead_air_seconds": round(total_silence, 2),
        "removable_seconds": round(saved_seconds, 2),
        "silence_ratio_percent": round((total_silence / duration) * 100.0, 1) if duration > 0 else 0.0,
        "keep_segments": [{"start_sec": s, "end_sec": e} for s, e in keep],
        "segment_count": len(keep),
        "estimated_cuts_per_min": cuts_per_min,
        "words_per_min": wpm,
    }


def apply_jump_cut(
    source_video: Path,
    output_video: Path,
    *,
    noise_db: float = -32.0,
    min_silence_sec: float = 0.7,
    crossfade_sec: float = 0.03,
    encoder_args: list[str] | None = None,
) -> dict[str, Any]:
    """Remove dead-air silences from an MP4 video with micro audio crossfades."""
    import shorts_agent

    duration = shorts_agent.get_video_duration(source_video)
    has_audio = shorts_agent._video_has_audio(source_video)
    if not has_audio:
        raise ValueError("Jump-cut silence trimming requires an audio track.")
    silences = detect_silences(source_video, noise_db=noise_db, min_silence_sec=min_silence_sec)
    keep = compute_keep_segments(duration, silences)
    pacing = analyze_pacing(duration, silences)

    if len(keep) == 1 and keep[0][0] <= 0.05 and keep[0][1] >= duration - 0.05:
        return {**pacing, "trimmed": False, "output": str(source_video)}

    # Limit segments to avoid exceeding Windows CLI filter length limits
    if len(keep) > 60:
        keep = keep[:60]

    v_filters = []
    a_filters = []
    for idx, (start, end) in enumerate(keep):
        v_filters.append(f"[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{idx}]")
        a_filters.append(f"[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{idx}]")

    v_concat = "".join(f"[v{i}]" for i in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=0[vout]"

    # Chain tiny audio crossfades (30ms) to avoid clicks between jump cuts
    if len(keep) == 1:
        a_chain = "[a0]loudnorm=I=-14:LRA=7:TP=-1.5[aout]"
    else:
        xfades = []
        prev = "a0"
        for idx in range(1, len(keep)):
            nxt = f"am{idx}"
            fade = min(crossfade_sec, max(0.01, (keep[idx][1] - keep[idx][0]) * 0.25))
            xfades.append(f"[{prev}][a{idx}]acrossfade=d={fade:.3f}:c1=tri:c2=tri[{nxt}]")
            prev = nxt
        a_chain = ";".join(xfades) + f";[{prev}]loudnorm=I=-14:LRA=7:TP=-1.5[aout]"

    filter_complex = ";".join(v_filters + a_filters + [v_concat, a_chain])
    partial = output_video.with_name(f"{output_video.stem}.partial.mp4")
    enc = encoder_args or shorts_agent._video_encoder_args(19)
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source_video),
        "-filter_complex", filter_complex,
        "-map", "[vout]", "-map", "[aout]",
        "-r", "30",
        *enc,
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(partial),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=600)
        partial.replace(output_video)
    finally:
        partial.unlink(missing_ok=True)
    return {**pacing, "trimmed": True, "output": str(output_video)}
