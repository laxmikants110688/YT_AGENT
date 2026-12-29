"""Deterministic pre-publish diagnostics for rendered gaming Shorts."""

from __future__ import annotations

from pathlib import Path

import shorts_agent
import web_app


def score_video(path: Path, title: str = "") -> dict:
    if not path.is_file() or path.suffix.lower() != ".mp4":
        raise ValueError("A rendered MP4 is required for the viral scorecard.")
    duration = shorts_agent.get_video_duration(path)
    if duration <= 0 or duration > 180:
        raise ValueError("Viral scorecards support rendered Shorts from 1 to 180 seconds.")
    words = shorts_agent.transcribe_video_words(path)
    peaks = shorts_agent.analyze_audio_energy_spikes(path)
    first_hook = any(word["start"] <= 3.0 for word in words) or any(
        peak["second"] <= 3.0 and peak["intensity_z"] >= 1.0 for peak in peaks
    )
    energy_times = sorted(
        [float(word["start"]) for word in words]
        + [float(peak["second"]) for peak in peaks if peak["intensity_z"] >= 1.0]
    )
    flat_stretches = 0
    if len(energy_times) < 2:
        flat_stretches = int(duration > 6)
    else:
        gaps = [energy_times[index + 1] - energy_times[index] for index in range(len(energy_times) - 1)]
        flat_stretches = sum(gap > 5.0 for gap in gaps)
        flat_stretches += int(energy_times[0] > 5 or duration - energy_times[-1] > 5)
    trailing_words = [word["word"] for word in words if word["end"] >= duration - 2.5]
    opening_words = [word["word"] for word in words if word["start"] <= 2.5]
    shared_loop_terms = set(map(str.casefold, trailing_words)) & set(
        map(str.casefold, opening_words)
    )
    loopable = bool(trailing_words and opening_words and shared_loop_terms)
    packaging = bool(1 <= len(title.strip()) <= 60 and any(char.isalpha() for char in title))
    components = {
        "hook": 25 if first_hook else 8,
        "pacing": max(5, 25 - min(20, flat_stretches * 5)),
        "loopability": 20 if loopable else 8,
        "packaging": 20 if packaging else 8,
        "format_compliance": 10 if shorts_agent._video_has_audio(path) else 3,
    }
    fixes = []
    if not first_hook:
        fixes.append("Move speech or a strong action/audio change into the first 3 seconds.")
    if flat_stretches:
        fixes.append(f"Trim or interrupt {flat_stretches} flat stretch(es) longer than 5 seconds.")
    if not loopable:
        fixes.append("Test a result-first or cleaner replay loop; the ending does not echo the opening.")
    if not packaging:
        fixes.append("Use a 1–60 character title with a clear gaming curiosity hook.")
    return {
        "score": sum(components.values()),
        "duration_seconds": round(duration, 3),
        "components": components,
        "fixes": fixes[:3],
        "evidence": {
            "word_count": len(words),
            "flat_stretches": flat_stretches,
            "audio_spikes": len(peaks),
            "opening_signal": first_hook,
        },
        "caveats": [
            "This deterministic score is a pre-publish checklist, not a guarantee of performance.",
            "It does not visually understand gameplay outcomes or predict audience behavior.",
        ],
    }


def score_library_video(identifier: str) -> dict:
    path = web_app.video_path(identifier)
    manifest = web_app.read_manifest(path)
    title = str(
        (manifest.get("clip") or {}).get("raw_title")
        or manifest.get("title")
        or path.stem
    )
    return score_video(path, title)
