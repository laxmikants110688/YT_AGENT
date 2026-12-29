"""Unified Long-Form 16:9 Chaptered Video Studio + 1-to-5 Long-Form -> Shorts Flywheel."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps
from pydantic import BaseModel, Field

import brand_kit
import game_recommendations
import job_checkpoints
import ollama_server
import shorts_agent
import visual_cards


class LongformChapterPlan(BaseModel):
    chapter_title: str
    focus: str
    key_stat: str = Field(default="", description="Optional short stat or takeaway for an on-screen visual card.")


class LongformBlueprint(BaseModel):
    video_title: str
    thumbnail_text: str = Field(description="Two to four uppercase words.")
    seo_description: str
    tags: list[str]
    hook_angle: str
    chapters: list[LongformChapterPlan]


class LongformChapterScript(BaseModel):
    narration_text: str
    card_headline: str = Field(default="")
    card_bullets: list[str] = Field(default_factory=list)


def _format_yt_timestamp(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def build_chapters_text(chapter_timings: list[dict[str, Any]]) -> str:
    """Format YouTube-ready chapter timestamps starting at 00:00."""
    lines = []
    for idx, ch in enumerate(chapter_timings):
        start = 0.0 if idx == 0 else float(ch.get("start_sec", 0.0))
        title = " ".join(str(ch.get("title") or f"Chapter {idx + 1}").split())[:80]
        lines.append(f"{_format_yt_timestamp(start)} {title}")
    return "\n".join(lines)


def _request_structured(prompt: str, selector: str, schema: type[BaseModel], task: str) -> BaseModel:
    if selector == "gemini":
        raw = shorts_agent._request_gemini_json(prompt, schema, task)
    elif selector == "openai":
        raw = shorts_agent._request_openai_json(prompt, task)
    elif selector in {"copilot", "antigravity"}:
        raw = shorts_agent._request_agent_json_with_retry(prompt, selector, schema, task)
    else:
        raw = shorts_agent._request_ollama_json(
            prompt,
            think=False,
            num_ctx=8192,
            num_predict=2200,
            task_description=task,
            response_schema=schema,
        )
    return schema.model_validate_json(raw)


def generate_blueprint(
    game: str,
    *,
    chapter_count: int = 5,
    selector: str = "ollama",
    kit: dict[str, Any] | None = None,
) -> tuple[LongformBlueprint, list[dict[str, Any]], dict[str, Any] | None]:
    """Scout game research + Steam trends and produce a structured 16:9 chaptered blueprint."""
    if not 3 <= chapter_count <= 8:
        raise ValueError("chapter_count must be between 3 and 8.")
    sources = shorts_agent.fetch_game_research(game, "lore")
    steam_snapshot = None
    try:
        steam_snapshot = game_recommendations.steam_breakouts(hours=72)
    except RuntimeError:
        steam_snapshot = None

    dna = brand_kit.prompt_guidance(kit or brand_kit.DEFAULT_BRAND_KIT)
    prompt = (
        f"Plan a high-retention 16:9 YouTube gaming breakdown video about '{game}'.\n"
        f"{dna}\n"
        f"Create exactly {chapter_count} distinct chapters that build curiosity from an intense "
        "opening hook to a memorable synthesis.\n"
        "Use only facts supported by the supplied sources; do not invent dates, quotes, or leaks.\n"
        "thumbnail_text must be 2-4 punchy UPPERCASE words.\n"
        "tags must contain 5-10 precise gaming search tags.\n"
        f"RESEARCH SOURCES: {json.dumps(sources[:6], ensure_ascii=False)}\n"
        "Return only valid JSON matching the schema."
    )
    blueprint = _request_structured(prompt, selector, LongformBlueprint, "long-form video blueprint")
    if not blueprint.chapters:
        raise RuntimeError("Blueprint returned no chapters.")
    blueprint.chapters = blueprint.chapters[:chapter_count]
    return blueprint, sources, steam_snapshot


def generate_chapter_scripts(
    game: str,
    blueprint: LongformBlueprint,
    sources: list[dict[str, Any]],
    *,
    selector: str = "ollama",
    kit: dict[str, Any] | None = None,
) -> list[LongformChapterScript]:
    """Draft spoken narration and on-screen visual-card bullets for each chapter."""
    dna = brand_kit.prompt_guidance(kit or brand_kit.DEFAULT_BRAND_KIT)
    scripts: list[LongformChapterScript] = []
    prior_titles: list[str] = []
    for index, chapter in enumerate(blueprint.chapters, 1):
        print(f"      Writing chapter {index}/{len(blueprint.chapters)}: {chapter.chapter_title}", flush=True)
        prompt = (
            f"Write Chapter {index} of {len(blueprint.chapters)} for the YouTube video '{blueprint.video_title}' "
            f"about {game}.\n"
            f"CHAPTER TITLE: {chapter.chapter_title}\n"
            f"CHAPTER FOCUS: {chapter.focus}\n"
            f"PREVIOUS CHAPTERS: {json.dumps(prior_titles, ensure_ascii=False)}\n"
            f"{dna}\n"
            "Write 120-220 words of pure, natural spoken narration (no markdown, no stage directions, "
            "no 'welcome back'). Also provide a short card_headline (max 40 chars) and 2-3 crisp "
            "card_bullets (max 65 chars each) summarizing verified facts from the sources.\n"
            f"SOURCES: {json.dumps(sources[:6], ensure_ascii=False)}\n"
            "Return only valid JSON matching narration_text, card_headline, card_bullets."
        )
        script = _request_structured(prompt, selector, LongformChapterScript, f"chapter {index} narration")
        if len(script.narration_text.split()) < 25:
            raise RuntimeError(f"Chapter {index} narration is too short.")
        scripts.append(script)
        prior_titles.append(chapter.chapter_title)
    return scripts


def create_longform_thumbnail(
    output_path: Path,
    *,
    thumbnail_text: str,
    background_image: Path | None = None,
    kit: dict[str, Any] | None = None,
) -> Path:
    """Compose a bold 1280x720 YouTube thumbnail with left-side negative-space gradient."""
    theme = brand_kit.validate_brand_kit(kit)
    primary = brand_kit.hex_to_rgb(theme["primary_color"])
    bg = brand_kit.hex_to_rgb(theme["background_color"])

    if background_image and background_image.is_file():
        with Image.open(background_image) as src:
            image = ImageOps.fit(src.convert("RGB"), (1280, 720), method=Image.Resampling.LANCZOS)
    else:
        image = Image.new("RGB", (1280, 720), bg)
        draw_bg = ImageDraw.Draw(image)
        accent = brand_kit.hex_to_rgb(theme["accent_color"])
        draw_bg.ellipse((680, -120, 1420, 620), fill=accent)
        draw_bg.ellipse((820, 260, 1340, 820), fill=primary)

    gradient = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    grad_draw = ImageDraw.Draw(gradient)
    for x in range(780):
        alpha = round(215 * (1.0 - x / 780.0))
        grad_draw.line((x, 0, x, 720), fill=(0, 0, 0, alpha))
    image = Image.alpha_composite(image.convert("RGBA"), gradient)
    draw = ImageDraw.Draw(image)

    words = thumbnail_text.upper().split() or ["GAMING", "BREAKDOWN"]
    split_at = max(1, (len(words) + 1) // 2)
    lines = [" ".join(words[:split_at]), " ".join(words[split_at:])]
    size = 114
    font = visual_cards._load_font(size, bold=True)
    while size > 36:
        font = visual_cards._load_font(size, bold=True)
        if max(draw.textbbox((0, 0), line, font=font, stroke_width=6)[2] for line in lines if line) <= 560:
            break
        size -= 4
    y = 220 if not lines[1] else 180
    for idx, line in enumerate(lines):
        if line:
            fill = (255, 255, 255, 255) if idx == 0 else (*primary, 255)
            draw.text((52, y + idx * (size + 18)), line, font=font, fill=fill, stroke_width=6, stroke_fill=(15, 15, 15, 255))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    for quality in (92, 86, 80, 72):
        image.convert("RGB").save(output_path, "JPEG", quality=quality, optimize=True)
        if output_path.stat().st_size < 2 * 1024 * 1024:
            return output_path
    return output_path


def _chunk_caption_words(words: list[dict[str, Any]], max_words: int = 4, max_chars: int = 28) -> list[list[dict[str, Any]]]:
    """Group words into compact, readable single-line phrases that break cleanly on punctuation."""
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    current_chars = 0
    for word in words:
        token = word["word"]
        projected = current_chars + (1 if current else 0) + len(token)
        if current and (len(current) >= max_words or projected > max_chars):
            chunks.append(current)
            current = []
            current_chars = 0
        current.append(word)
        current_chars += (1 if len(current) > 1 else 0) + len(token)
        if token.endswith((".", "?", "!", ";")):
            chunks.append(current)
            current = []
            current_chars = 0
    if current:
        chunks.append(current)
    return chunks


def _write_karaoke_ass_16x9(
    words: list[dict[str, Any]],
    ass_path: Path,
    kit: dict[str, Any] | None = None,
) -> Path:
    theme = brand_kit.validate_brand_kit(kit)
    preset = brand_kit.CAPTION_PRESETS.get(theme["caption_preset"], brand_kit.CAPTION_PRESETS["mrbeast-pop"])
    active_color = brand_kit.hex_to_ass_bgr(theme["primary_color"])
    # Sleek, single-line 16:9 caption styling with crisp dark outline and zero overlap
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Karaoke,{preset['font']},50,{preset['primary']},{active_color},{preset['outline']},&HA0000000,-1,0,0,0,100,100,0,0,1,4,2,2,140,140,68,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    cleaned = sorted(
        (
            {
                "word": re.sub(r"[\\{}]", "", str(w.get("word", "")).strip()).upper(),
                "start": max(0.0, float(w.get("start", 0.0))),
                "end": max(0.0, float(w.get("end", 0.0))),
            }
            for w in words
            if str(w.get("word", "")).strip()
        ),
        key=lambda item: (item["start"], item["end"]),
    )
    # Enforce strictly monotonic, non-overlapping centisecond intervals so libass NEVER stacks lines.
    dialogues: list[str] = []
    chunks = _chunk_caption_words(cleaned, max_words=4, max_chars=28)
    flat_next_start: list[float | None] = [
        cleaned[idx + 1]["start"] if idx + 1 < len(cleaned) else None
        for idx in range(len(cleaned))
    ]
    word_cursor = 0
    last_end_cs = 0
    for group in chunks:
        for active_idx, cur in enumerate(group):
            next_start = flat_next_start[word_cursor]
            word_cursor += 1
            start_cs = max(last_end_cs, int(round(cur["start"] * 100)))
            raw_end = cur["end"]
            if active_idx + 1 < len(group):
                raw_end = group[active_idx + 1]["start"]
            elif next_start is not None:
                raw_end = min(raw_end + 0.12, next_start)
            else:
                raw_end = raw_end + 0.20
            if next_start is not None:
                raw_end = min(raw_end, next_start)
            end_cs = int(round(max(0.0, raw_end) * 100))
            if end_cs <= start_cs:
                continue
            last_end_cs = end_cs
            st = shorts_agent._ass_ts(start_cs / 100.0)
            et = shorts_agent._ass_ts(end_cs / 100.0)
            tokens = [
                f"{{\\c{active_color}&}}{tok['word']}{{\\c{preset['primary']}&}}"
                if j == active_idx
                else tok["word"]
                for j, tok in enumerate(group)
            ]
            dialogues.append(f"Dialogue: 0,{st},{et},Karaoke,,0,0,0,,{' '.join(tokens)}")
    ass_path.write_text(header + "\n".join(dialogues) + "\n", encoding="utf-8-sig")
    return ass_path


def _extract_frame(video_path: Path, output_jpg: Path, at_sec: float = 2.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-ss", f"{max(0.0, at_sec):.2f}", "-i", str(video_path),
            "-frames:v", "1", "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
            "-q:v", "2", str(output_jpg),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return output_jpg


def render_longform_video(config: dict[str, Any], job_dir: Path) -> Path:
    """Run the checkpointed 16:9 chaptered Long-Form Studio pipeline."""
    game = str(config.get("game", "")).strip()
    if not game:
        raise ValueError("Enter a game or topic name for Long-Form Studio.")
    chapter_count = int(config.get("chapter_count", 5))
    selector = str(config.get("selector", "ollama")).strip().lower()
    tts_provider = str(config.get("tts_provider", "kokoro")).strip().lower()
    b_roll_paths = [Path(p) for p in (config.get("b_roll") or []) if Path(p).is_file()]
    music_path = Path(config["music"]) if config.get("music") and Path(config["music"]).is_file() else None
    kit = brand_kit.validate_brand_kit(config.get("brand_kit"))
    include_captions = bool(config.get("captions", True))

    checkpoint = job_checkpoints.JobCheckpoint(job_dir, "longform")
    blueprint_file = job_dir / "blueprint.json"
    scripts_file = job_dir / "chapter_scripts.json"
    sources_file = job_dir / "research_sources.json"

    # Stage 1 & 2: Blueprint + Chapter Scripts
    if checkpoint.verify_files("script_or_select", ("blueprint", "scripts", "sources")):
        print("[Longform] Resuming from saved blueprint & chapter scripts checkpoint.", flush=True)
        blueprint = LongformBlueprint.model_validate_json(blueprint_file.read_text(encoding="utf-8"))
        scripts = [LongformChapterScript.model_validate(item) for item in json.loads(scripts_file.read_text(encoding="utf-8"))]
        sources = json.loads(sources_file.read_text(encoding="utf-8"))
    else:
        try:
            print(f"[1/5] Researching & planning {chapter_count}-chapter 16:9 video for '{game}'...", flush=True)
            blueprint, sources, _ = generate_blueprint(game, chapter_count=chapter_count, selector=selector, kit=kit)
            checkpoint.mark_completed("analyze", {"sources": str(sources_file)})
            scripts = generate_chapter_scripts(game, blueprint, sources, selector=selector, kit=kit)
            shorts_agent._atomic_write_text(blueprint_file, blueprint.model_dump_json(indent=2))
            shorts_agent._atomic_write_text(
                scripts_file,
                json.dumps([s.model_dump(mode="json") for s in scripts], ensure_ascii=False, indent=2),
            )
            shorts_agent._atomic_write_text(sources_file, json.dumps(sources, ensure_ascii=False, indent=2))
            checkpoint.mark_completed(
                "script_or_select",
                {"blueprint": str(blueprint_file), "scripts": str(scripts_file), "sources": str(sources_file)},
            )
        except Exception as exc:
            checkpoint.mark_failed("script_or_select", str(exc))
            raise

    # RAM-safe local model handoff before TTS/Whisper
    if selector == "ollama":
        ollama_server.unload_all_models()

    # Stage 3: Chapter Audio Synthesis
    audio_files: list[Path] = []
    if checkpoint.verify_files("audio", ("chapter_audios",)):
        print("[Longform] Resuming from saved chapter audio checkpoint.", flush=True)
        audio_files = [Path(p) for p in checkpoint.stage_artifacts("audio")["chapter_audios"]]
    else:
        try:
            print(f"[2/5] Synthesizing {len(scripts)} chapter voice-overs with {tts_provider}...", flush=True)
            ext = ".wav" if tts_provider == "kokoro" else ".mp3"
            for idx, script in enumerate(scripts, 1):
                out_audio = job_dir / f"chapter_{idx:02d}{ext}"
                if not out_audio.is_file():
                    if tts_provider == "elevenlabs":
                        shorts_agent._generate_elevenlabs_audio(script.narration_text, out_audio)
                    else:
                        shorts_agent._generate_kokoro_audio(script.narration_text, out_audio)
                audio_files.append(out_audio)
            checkpoint.mark_completed("audio", {"chapter_audios": [str(p) for p in audio_files]})
        except Exception as exc:
            checkpoint.mark_failed("audio", str(exc))
            raise

    # Stage 4: Render 16:9 Chapters + Visual Cards + Stitch + Captions
    output_dir = job_dir / "shorts_ready"
    output_dir.mkdir(parents=True, exist_ok=True)
    safe_slug = re.sub(r"[^a-zA-Z0-9]+", "_", blueprint.video_title).strip("_")[:42] or "Longform_Video"
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    final_mp4 = output_dir / f"longform_{safe_slug}_{run_id}.mp4"
    stitched_mp4 = job_dir / "raw_stitched_16x9.mp4"
    chapter_timings: list[dict[str, Any]] = []

    try:
        print("[3/5] Rendering 16:9 chapters with data-driven visual cards...", flush=True)
        chapter_videos: list[Path] = []
        cursor = 0.0
        for idx, (chap, script, audio_path) in enumerate(zip(blueprint.chapters, scripts, audio_files), 1):
            dur = shorts_agent.get_video_duration(audio_path)
            chapter_timings.append({
                "chapter": idx,
                "title": chap.chapter_title,
                "focus": chap.focus,
                "start_sec": round(cursor, 2),
                "end_sec": round(cursor + dur, 2),
                "duration_sec": round(dur, 2),
                "narration": script.narration_text,
            })
            cursor += dur

            chap_mp4 = job_dir / f"chapter_{idx:02d}.mp4"
            if chap_mp4.is_file() and chap_mp4.stat().st_size > 10_000:
                chapter_videos.append(chap_mp4)
                continue

            card_png = job_dir / f"chapter_{idx:02d}_card.png"
            bullets = script.card_bullets[:3] or [chap.focus[:65]]
            visual_cards.render_patch_note_card(
                card_png,
                heading=script.card_headline or chap.chapter_title[:42],
                bullets=bullets,
                badge=f"CHAPTER {idx}",
                canvas_size=(1920, 1080),
                kit=kit,
            )
            bg_rgb = brand_kit.hex_to_rgb(kit["background_color"])
            bg_hex = f"0x{bg_rgb[0]:02x}{bg_rgb[1]:02x}{bg_rgb[2]:02x}"
            enc = shorts_agent._video_encoder_args(20)

            if b_roll_paths:
                broll = b_roll_paths[(idx - 1) % len(b_roll_paths)]
                cmd = [
                    "ffmpeg", "-y", "-v", "error",
                    "-stream_loop", "-1", "-i", str(broll),
                    "-i", str(audio_path),
                    "-loop", "1", "-i", str(card_png),
                    "-filter_complex",
                    "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=30,setsar=1[bg];"
                    f"[bg][2:v]overlay=0:0:shortest=1:enable='between(t,1.2,{min(dur, 8.5):.2f})'[vout]",
                    "-map", "[vout]", "-map", "1:a",
                    "-t", f"{dur:.3f}", "-shortest",
                    *enc, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(chap_mp4),
                ]
            else:
                cmd = [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c={bg_hex}:s=1920x1080:r=30:d={dur:.3f}",
                    "-i", str(audio_path),
                    "-loop", "1", "-i", str(card_png),
                    "-filter_complex",
                    "[0:v][2:v]overlay=0:0:shortest=1[vout]",
                    "-map", "[vout]", "-map", "1:a",
                    "-t", f"{dur:.3f}", "-shortest",
                    *enc, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                    str(chap_mp4),
                ]
            subprocess.run(cmd, check=True)
            chapter_videos.append(chap_mp4)

        concat_list = job_dir / "chapters_concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in chapter_videos) + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(stitched_mp4)],
            check=True,
        )

        print("[4/5] Mastering audio, burning captions & finalizing 16:9 export...", flush=True)
        ass_path = job_dir / "longform_captions.ass"
        v_filter = "format=yuv420p"
        if include_captions:
            words = shorts_agent.transcribe_video_words(stitched_mp4)
            if words:
                _write_karaoke_ass_16x9(words, ass_path, kit=kit)
                escaped = ass_path.resolve().as_posix().replace(":", "\\:").replace("'", "\\'")
                v_filter = f"subtitles=filename='{escaped}',format=yuv420p"

        partial = final_mp4.with_suffix(".partial.mp4")
        enc = shorts_agent._video_encoder_args(19)
        if music_path:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(stitched_mp4),
                "-stream_loop", "-1", "-i", str(music_path),
                "-filter_complex",
                f"[0:v]{v_filter}[vout];"
                "[0:a]asplit=2[voice][vside];"
                "[1:a]volume=0.18[mlow];"
                "[mlow][vside]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[mduck];"
                "[voice][mduck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:LRA=7:TP=-1.5[aout]",
                "-map", "[vout]", "-map", "[aout]",
                *enc, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(partial),
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-i", str(stitched_mp4),
                "-vf", v_filter,
                "-af", "loudnorm=I=-14:LRA=7:TP=-1.5",
                *enc, "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(partial),
            ]
        subprocess.run(cmd, check=True)
        partial.replace(final_mp4)
        checkpoint.mark_completed("render", {"video": str(final_mp4)})
    except Exception as exc:
        checkpoint.mark_failed("render", str(exc))
        raise

    # Stage 5: Thumbnail + Chapters + Manifest Packaging
    try:
        print("[5/5] Generating 16:9 thumbnail, YouTube chapters & manifest...", flush=True)
        bg_frame = job_dir / "thumb_bg_frame.jpg"
        if b_roll_paths:
            _extract_frame(b_roll_paths[0], bg_frame, at_sec=2.0)
        thumb_path = final_mp4.with_name(f"{final_mp4.stem}_thumbnail.jpg")
        create_longform_thumbnail(
            thumb_path,
            thumbnail_text=blueprint.thumbnail_text,
            background_image=bg_frame if bg_frame.is_file() else None,
            kit=kit,
        )
        chapters_txt = build_chapters_text(chapter_timings)
        (output_dir / f"{final_mp4.stem}_chapters.txt").write_text(chapters_txt + "\n", encoding="utf-8")
        full_narration = "\n\n".join(ch["narration"] for ch in chapter_timings)
        manifest = {
            "format": "longform-16x9",
            "game": game,
            "title": blueprint.video_title,
            "thumbnail_text": blueprint.thumbnail_text,
            "seo_description": blueprint.seo_description + "\n\nChapters:\n" + chapters_txt,
            "tags": blueprint.tags,
            "hook_angle": blueprint.hook_angle,
            "narration": full_narration,
            "chapters": chapter_timings,
            "chapters_text": chapters_txt,
            "tts_provider": tts_provider,
            "music_used": bool(music_path),
            "music_license_note": kit.get("music_license_note", "") if music_path else "",
            "captions_burned": bool(include_captions),
            "broll_has_watermark": bool(b_roll_paths),
            "clean_master_path": str(stitched_mp4.resolve()),
            "duration_seconds": round(cursor, 2),
            "sources": sources,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        shorts_agent._atomic_write_text(
            final_mp4.with_suffix(".sources.json"),
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )
        checkpoint.mark_completed("package", {"video": str(final_mp4), "thumbnail": str(thumb_path)})
    except Exception as exc:
        checkpoint.mark_failed("package", str(exc))
        raise

    print(f"[Longform] Created {final_mp4.name} ({cursor:.1f}s)", flush=True)
    return final_mp4


def extract_flywheel_shorts(
    longform_video: Path,
    job_dir: Path,
    *,
    max_shorts: int = 5,
    include_captions: bool = True,
    kit: dict[str, Any] | None = None,
) -> list[Path]:
    """Item #1: 1-to-5 Long-Form -> Shorts Flywheel.

    Extracts top chapter hooks from a rendered Long-Form video into 9:16 vertical Shorts
    linked back to the parent Long-Form video via Related-Video CTA metadata.
    """
    if not longform_video.is_file():
        raise ValueError("Long-form video file does not exist.")
    if not 1 <= max_shorts <= 5:
        raise ValueError("Flywheel max_shorts must be between 1 and 5.")

    manifest_path = longform_video.with_suffix(".sources.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    chapters = manifest.get("chapters") or []
    total_dur = shorts_agent.get_video_duration(longform_video)
    if not chapters:
        # Fallback: split evenly into 35-second segments across the video
        step = max(35.0, total_dur / max_shorts)
        chapters = [
            {
                "chapter": i + 1,
                "title": f"{manifest.get('title', longform_video.stem)[:28]} Pt {i + 1}",
                "start_sec": round(i * step, 2),
                "end_sec": round(min(total_dur, i * step + 45.0), 2),
            }
            for i in range(max_shorts)
            if i * step + 15.0 <= total_dur
        ]

    selected = chapters[:max_shorts]
    theme = brand_kit.validate_brand_kit(kit)
    # Use the clean uncaptioned 16:9 master if available so Flywheel Shorts never double-burn captions!
    source_for_shorts = longform_video
    clean_candidate = None
    if isinstance(manifest.get("clean_master_path"), str) and manifest["clean_master_path"]:
        clean_candidate = Path(manifest["clean_master_path"])
    else:
        sibling_raw = longform_video.parent.parent / "raw_stitched_16x9.mp4"
        if sibling_raw.is_file():
            clean_candidate = sibling_raw
    using_clean_master = bool(clean_candidate and clean_candidate.is_file())
    if using_clean_master and clean_candidate is not None:
        source_for_shorts = clean_candidate
        print(f"[Flywheel] Using clean uncaptioned master {clean_candidate.name} to avoid overlapping captions.", flush=True)

    # Avoid double-burning captions if the only available source already has burned-in 16:9 captions.
    render_captions = bool(include_captions)
    if not using_clean_master and (manifest.get("captions_burned") or manifest.get("format") == "longform-16x9"):
        render_captions = False
        print("[Flywheel] Parent already has burned captions and no clean master was found; skipping duplicate captions.", flush=True)

    # Prevent double floating watermarks when parent B-roll already carries a channel watermark.
    flywheel_kit = dict(theme)
    if manifest.get("broll_has_watermark") or manifest.get("format") == "longform-16x9":
        flywheel_kit["watermark_position"] = "off"

    output_dir = job_dir / "shorts_ready"
    output_dir.mkdir(parents=True, exist_ok=True)
    words = shorts_agent.transcribe_video_words(source_for_shorts) if render_captions else []
    font_family, hook_sfx, cta_sfx = shorts_agent.ensure_assets()
    parent_title = str(manifest.get("title") or longform_video.stem)
    game = str(manifest.get("game") or "")
    created: list[Path] = []

    original_shorts_dir = shorts_agent.SHORTS_DIR
    try:
        shorts_agent.SHORTS_DIR = output_dir
        for idx, ch in enumerate(selected, 1):
            start = max(0.0, float(ch.get("start_sec", 0.0)))
            raw_end = float(ch.get("end_sec", start + 45.0))
            end = min(total_dur, start + min(58.0, max(18.0, raw_end - start)))
            if end - start < 15.0:
                continue
            ch_title = str(ch.get("title") or f"Highlight {idx}").strip()
            clip = shorts_agent.ShortClipCandidate(
                clip_id=idx,
                start_sec=round(start, 2),
                end_sec=round(end, 2),
                virality_score=85,
                hook_banner_text=" ".join(ch_title.upper().split()[:5]) or "WATCH THIS BREAKDOWN",
                focal_pointer_label="PART " + str(idx),
                cta_overlay_text=theme["default_cta"],
                raw_title=ch_title[:24] or f"Part {idx}",
                two_emojis="🔥🎮",
                niche_tags=[game or "Gaming", "Breakdown", "Shorts"],
                reasoning=f"Extracted from Long-Form chapter '{ch_title}' to funnel viewers to full video.",
            )
            mp4 = shorts_agent.render_vertical_short(
                source_for_shorts,
                clip,
                words,
                font_family,
                hook_sfx,
                cta_sfx,
                include_captions=render_captions,
                brand_kit_data=flywheel_kit,
                caption_margin_v=500,
            )
            short_manifest = {
                "format": "flywheel-short",
                "game": game,
                "title": f"{ch_title[:60]}",
                "parent_longform_title": parent_title,
                "parent_longform_file": longform_video.name,
                "related_video_cta": theme["default_cta"],
                "clip": clip.model_dump(mode="json"),
                "narration": str(ch.get("narration") or ""),
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
            }
            shorts_agent._atomic_write_text(
                mp4.with_suffix(".highlight.json"),
                json.dumps(short_manifest, ensure_ascii=False, indent=2),
            )
            created.append(mp4)
    finally:
        shorts_agent.SHORTS_DIR = original_shorts_dir

    if not created:
        raise RuntimeError("No eligible chapters (15s+) were available to extract into Shorts.")
    print(f"[Flywheel] Extracted {len(created)} vertical Shorts from {longform_video.name}.", flush=True)
    return created


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    lf = sub.add_parser("longform", help="Render a 16:9 chaptered Long-Form video")
    lf.add_argument("--config", type=Path, required=True)
    fw = sub.add_parser("flywheel", help="Extract 1-5 vertical Shorts from a Long-Form video")
    fw.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    job_dir = os.getenv("YT_AGENT_WEB_JOB_DIR", "").strip()
    if not job_dir:
        raise RuntimeError("Long-Form Studio requires YT_AGENT_WEB_JOB_DIR.")
    shorts_agent.verify_system_tools()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if args.action == "longform":
        render_longform_video(config, Path(job_dir))
    else:
        extract_flywheel_shorts(
            Path(config["video_path"]),
            Path(job_dir),
            max_shorts=int(config.get("max_shorts", 5)),
            include_captions=bool(config.get("captions", True)),
            kit=config.get("brand_kit"),
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
