"""Item #3: 2-Voice 'Gamer Debate' & 'Myth vs. Fact' Studio with speaker-colored ASS captions."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

import brand_kit
import job_checkpoints
import ollama_server
import shorts_agent
import visual_cards


DEBATE_MODES = ("debate", "myth-vs-fact")


class DialogueTurn(BaseModel):
    speaker: Literal["A", "B"]
    line: str = Field(min_length=4, max_length=260)


class DebateScript(BaseModel):
    title: str
    hook: str
    speaker_a_label: str = Field(default="HOST A")
    speaker_b_label: str = Field(default="HOST B")
    turns: list[DialogueTurn] = Field(min_length=4, max_length=12)
    source_ids: list[int] = Field(default_factory=list)
    verdict_or_takeaway: str = Field(default="")


def build_debate_prompt(
    game: str,
    mode: str,
    sources: list[dict[str, Any]],
    *,
    topic_hint: str = "",
    kit: dict[str, Any] | None = None,
) -> str:
    if mode not in DEBATE_MODES:
        raise ValueError(f"Unsupported debate mode: {mode}")
    dna = brand_kit.prompt_guidance(kit or brand_kit.DEFAULT_BRAND_KIT)
    if mode == "myth-vs-fact":
        role_desc = (
            "Speaker A is 'MYTH' (states a popular gaming rumor, misconception, or bold claim) and "
            "Speaker B is 'FACT' (calmly checks the evidence from the supplied sources and delivers the verdict)."
        )
    else:
        role_desc = (
            "Speaker A ('HYPE') argues the pro/optimistic gamer perspective while Speaker B ('SKEPTIC') "
            "pushes back with sharp counterpoints grounded in the supplied sources."
        )
    focus = f"Specific angle/topic: {topic_hint}\n" if topic_hint.strip() else ""
    return (
        f"Write a punchy, natural 2-voice YouTube Short dialogue about '{game}' ({mode}).\n"
        f"{focus}{role_desc}\n"
        f"{dna}\n"
        "Target 6 to 8 rapid back-and-forth turns (total 85-135 spoken words, ~35-55 seconds). "
        "Open immediately on Turn 1 with a sharp curiosity hook (no 'Hey guys'). "
        "Use only facts directly supported by the supplied sources. End with a debate question "
        "that invites viewers to pick a side in the comments.\n"
        f"SOURCES: {json.dumps(sources[:6], ensure_ascii=False)}\n"
        "Return only valid JSON matching title, hook, speaker_a_label, speaker_b_label, turns, "
        "source_ids, verdict_or_takeaway."
    )


def generate_debate_script(
    game: str,
    mode: str,
    sources: list[dict[str, Any]],
    *,
    selector: str = "ollama",
    topic_hint: str = "",
    kit: dict[str, Any] | None = None,
) -> DebateScript:
    prompt = build_debate_prompt(game, mode, sources, topic_hint=topic_hint, kit=kit)
    if selector == "gemini":
        raw = shorts_agent._request_gemini_json(prompt, DebateScript, "2-voice debate script")
    elif selector == "openai":
        raw = shorts_agent._request_openai_json(prompt, "2-voice debate script")
    elif selector in {"copilot", "antigravity"}:
        raw = shorts_agent._request_agent_json_with_retry(prompt, selector, DebateScript, "2-voice debate script")
    else:
        raw = shorts_agent._request_ollama_json(
            prompt,
            think=False,
            num_ctx=8192,
            num_predict=1600,
            task_description="writing 2-voice debate script",
            response_schema=DebateScript,
        )
    script = DebateScript.model_validate_json(raw)
    speakers = {t.speaker for t in script.turns}
    if speakers != {"A", "B"}:
        raise RuntimeError("2-voice script must include both Speaker A and Speaker B turns.")
    return script


def synthesize_dual_voice_kokoro(
    turns: list[DialogueTurn],
    output_wav: Path,
    *,
    voice_a: str = "af_heart",
    voice_b: str = "am_michael",
    lang_code: str = "a",
) -> list[dict[str, Any]]:
    """Synthesize alternating speakers locally via Kokoro and return exact turn timings."""
    try:
        from kokoro import KPipeline
    except ImportError as exc:
        raise RuntimeError("Kokoro is not installed in this environment.") from exc

    pipeline = KPipeline(lang_code=lang_code)
    sample_rate = 24_000
    gap = np.zeros(int(sample_rate * 0.22), dtype=np.float32)
    audio_parts: list[np.ndarray] = []
    timings: list[dict[str, Any]] = []
    cursor_samples = 0

    for idx, turn in enumerate(turns):
        voice = voice_a if turn.speaker == "A" else voice_b
        chunks: list[np.ndarray] = []
        for _, _, audio in pipeline(turn.line, voice=voice, speed=1.04):
            if hasattr(audio, "detach"):
                audio = audio.detach().cpu().numpy()
            arr = np.asarray(audio, dtype=np.float32).reshape(-1)
            if arr.size:
                chunks.append(arr)
        if not chunks:
            continue
        if audio_parts:
            audio_parts.append(gap)
            cursor_samples += len(gap)
        turn_audio = np.concatenate(chunks)
        start_sec = cursor_samples / sample_rate
        end_sec = (cursor_samples + len(turn_audio)) / sample_rate
        audio_parts.append(turn_audio)
        cursor_samples += len(turn_audio)
        timings.append({
            "index": idx,
            "speaker": turn.speaker,
            "line": turn.line,
            "start_sec": round(start_sec, 3),
            "end_sec": round(end_sec, 3),
        })

    if not audio_parts:
        raise RuntimeError("Dual-voice Kokoro synthesis produced no audio.")
    combined = np.concatenate(audio_parts)
    pcm = (np.clip(combined, -1.0, 1.0) * 32767).astype("<i2")
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_wav), "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm.tobytes())
    return timings


def build_dual_speaker_ass(
    timings: list[dict[str, Any]],
    ass_path: Path,
    *,
    speaker_a_label: str = "HOST A",
    speaker_b_label: str = "HOST B",
    kit: dict[str, Any] | None = None,
) -> Path:
    """Create speaker-colored ASS captions (Speaker A in Accent Cyan, Speaker B in Primary Gold)."""
    theme = brand_kit.validate_brand_kit(kit)
    preset = brand_kit.CAPTION_PRESETS.get(theme["caption_preset"], brand_kit.CAPTION_PRESETS["mrbeast-pop"])
    color_a = brand_kit.hex_to_ass_bgr(theme["accent_color"])
    color_b = brand_kit.hex_to_ass_bgr(theme["primary_color"])

    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: SpeakerA,{preset['font']},72,{color_a},&H00FFFFFF,{preset['outline']},&H90000000,-1,0,0,0,100,100,0,0,1,{preset['outline_width']},{preset['shadow']},2,55,55,620,1\n"
        f"Style: SpeakerB,{preset['font']},72,{color_b},&H00FFFFFF,{preset['outline']},&H90000000,-1,0,0,0,100,100,0,0,1,{preset['outline_width']},{preset['shadow']},2,55,55,620,1\n"
        f"Style: BadgeA,{preset['font']},44,&H00FFFFFF,{color_a},&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,10,0,2,55,55,740,1\n"
        f"Style: BadgeB,{preset['font']},44,&H00141414,{color_b},&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,10,0,2,55,55,740,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events: list[str] = []
    for item in timings:
        is_a = item["speaker"] == "A"
        style = "SpeakerA" if is_a else "SpeakerB"
        badge_style = "BadgeA" if is_a else "BadgeB"
        label = (speaker_a_label if is_a else speaker_b_label).upper()[:18]
        start = float(item["start_sec"])
        end = float(item["end_sec"])
        words = [re.sub(r"[\\{}]", "", w).upper() for w in str(item["line"]).split() if w.strip()]
        if not words or end <= start:
            continue
        events.append(
            f"Dialogue: 2,{shorts_agent._ass_ts(start)},{shorts_agent._ass_ts(end)},{badge_style},,0,0,0,,{label}"
        )
        # Split long lines into 4-word chunks timed evenly across the turn
        chunks = [words[i : i + 4] for i in range(0, len(words), 4)]
        span = (end - start) / len(chunks)
        for idx, chunk in enumerate(chunks):
            c_start = start + idx * span
            c_end = start + (idx + 1) * span
            pop = r"{\fscx112\fscy112\t(0,80,\fscx100\fscy100)}"
            events.append(
                f"Dialogue: 1,{shorts_agent._ass_ts(c_start)},{shorts_agent._ass_ts(c_end)},{style},,0,0,0,,{pop}{' '.join(chunk)}"
            )
    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8-sig")
    return ass_path


def render_debate_short(config: dict[str, Any], job_dir: Path) -> Path:
    """End-to-end 2-voice Gamer Debate / Myth-vs-Fact vertical Short renderer."""
    game = str(config.get("game", "")).strip()
    mode = str(config.get("mode", "debate")).strip().lower()
    selector = str(config.get("selector", "ollama")).strip().lower()
    b_roll = [Path(p) for p in (config.get("b_roll") or []) if Path(p).is_file()]
    topic_hint = str(config.get("topic_hint", "")).strip()
    kit = brand_kit.validate_brand_kit(config.get("brand_kit"))
    if not game:
        raise ValueError("Enter a game name for 2-voice debate mode.")
    if not b_roll:
        raise ValueError("Select at least one B-roll clip for 2-voice debate mode.")

    checkpoint = job_checkpoints.JobCheckpoint(job_dir, mode)
    script_file = job_dir / "debate_script.json"
    sources_file = job_dir / "debate_sources.json"

    if checkpoint.verify_files("script_or_select", ("script", "sources")):
        script = DebateScript.model_validate_json(script_file.read_text(encoding="utf-8"))
        sources = json.loads(sources_file.read_text(encoding="utf-8"))
    else:
        try:
            print(f"[1/4] Researching & writing 2-voice {mode} script for '{game}'...", flush=True)
            sources = shorts_agent.fetch_game_research(game, "lore")
            script = generate_debate_script(game, mode, sources, selector=selector, topic_hint=topic_hint, kit=kit)
            shorts_agent._atomic_write_text(script_file, script.model_dump_json(indent=2))
            shorts_agent._atomic_write_text(sources_file, json.dumps(sources, ensure_ascii=False, indent=2))
            checkpoint.mark_completed("script_or_select", {"script": str(script_file), "sources": str(sources_file)})
        except Exception as exc:
            checkpoint.mark_failed("script_or_select", str(exc))
            raise

    if selector == "ollama":
        ollama_server.unload_all_models()

    audio_wav = job_dir / "debate_voice.wav"
    timings_file = job_dir / "debate_timings.json"
    if checkpoint.verify_files("audio", ("audio", "timings")):
        timings = json.loads(timings_file.read_text(encoding="utf-8"))
    else:
        try:
            print(f"[2/4] Synthesizing dual Kokoro voices ({kit['voice_a']} vs {kit['voice_b']})...", flush=True)
            timings = synthesize_dual_voice_kokoro(
                script.turns,
                audio_wav,
                voice_a=kit["voice_a"],
                voice_b=kit["voice_b"],
                lang_code=shorts_agent.KOKORO_LANG_CODE or "a",
            )
            shorts_agent._atomic_write_text(timings_file, json.dumps(timings, ensure_ascii=False, indent=2))
            checkpoint.mark_completed("audio", {"audio": str(audio_wav), "timings": str(timings_file)})
        except Exception as exc:
            checkpoint.mark_failed("audio", str(exc))
            raise

    print("[3/4] Rendering vertical 2-voice Short with speaker-colored captions...", flush=True)
    duration = shorts_agent.get_video_duration(audio_wav)
    ass_path = job_dir / "debate_captions.ass"
    build_dual_speaker_ass(
        timings,
        ass_path,
        speaker_a_label=script.speaker_a_label,
        speaker_b_label=script.speaker_b_label,
        kit=kit,
    )
    hook_card = job_dir / "debate_hook_card.png"
    visual_cards.render_stat_card(
        hook_card,
        label=mode.replace("-", " ").upper(),
        metric=script.hook[:26],
        delta=f"{script.speaker_a_label} vs {script.speaker_b_label}",
        source=game,
        canvas_size=(1080, 1920),
        kit=kit,
    )

    output_dir = job_dir / "shorts_ready"
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", script.title).strip("_")[:40] or "Debate_Short"
    out_mp4 = output_dir / f"debate_{safe_title}_{run_id}.mp4"
    partial = out_mp4.with_suffix(".partial.mp4")
    montage = job_dir / ".debate_broll.mp4"

    try:
        bg_video = shorts_agent._create_broll_montage(b_roll, montage)
        escaped_ass = ass_path.resolve().as_posix().replace(":", "\\:").replace("'", "\\'")
        has_bg_audio = shorts_agent._video_has_audio(bg_video)
        audio_filter = (
            "[1:a]asplit=2[voice][vside];"
            "[0:a][vside]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[game];"
            "[game][voice]amix=inputs=2:duration=shortest:normalize=0,loudnorm=I=-14:LRA=7:TP=-1.5[aout]"
            if has_bg_audio
            else "[1:a]loudnorm=I=-14:LRA=7:TP=-1.5[aout]"
        )
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(bg_video),
            "-i", str(audio_wav),
            "-loop", "1", "-i", str(hook_card),
            "-filter_complex",
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1[base];"
            "[base][2:v]overlay=0:0:shortest=1:enable='between(t,0,3.2)'[hooked];"
            f"[hooked]subtitles=filename='{escaped_ass}',format=yuv420p[vout];{audio_filter}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{duration:.3f}", "-shortest",
            *shorts_agent._video_encoder_args(19),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(partial),
        ]
        subprocess.run(cmd, check=True)
        shorts_agent.validate_short_export(partial, duration)
        partial.replace(out_mp4)
        checkpoint.mark_completed("render", {"video": str(out_mp4)})
    except Exception as exc:
        checkpoint.mark_failed("render", str(exc))
        raise
    finally:
        partial.unlink(missing_ok=True)
        montage.unlink(missing_ok=True)

    print("[4/4] Saving debate manifest & citations...", flush=True)
    narration = "\n".join(f"{t.speaker}: {t.line}" for t in script.turns)
    manifest = {
        "format": mode,
        "game": game,
        "title": script.title,
        "hook": script.hook,
        "narration": narration,
        "turns": [t.model_dump() for t in script.turns],
        "speaker_a_label": script.speaker_a_label,
        "speaker_b_label": script.speaker_b_label,
        "verdict_or_takeaway": script.verdict_or_takeaway,
        "tts_provider": "kokoro-dual",
        "duration_seconds": round(duration, 2),
        "sources": [s for s in sources if not script.source_ids or s.get("id") in script.source_ids],
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    shorts_agent._atomic_write_text(out_mp4.with_suffix(".sources.json"), json.dumps(manifest, ensure_ascii=False, indent=2))
    checkpoint.mark_completed("package", {"video": str(out_mp4)})
    print(f"[Debate] Created {out_mp4.name} ({duration:.1f}s)", flush=True)
    return out_mp4


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    job_dir = os.getenv("YT_AGENT_WEB_JOB_DIR", "").strip()
    if not job_dir:
        raise RuntimeError("Debate Studio requires YT_AGENT_WEB_JOB_DIR.")
    shorts_agent.verify_system_tools()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    render_debate_short(config, Path(job_dir))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
