"""Render a local cinematic montage from selected Studio library clips."""

import argparse
import json
import math
import os
import subprocess
import sys
import uuid
from pathlib import Path

import numpy as np
from PIL import ImageFont

import shorts_agent
import web_app


MIN_CLIPS = 2
MAX_CLIPS = 8
MUSIC_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
EXPORT_PROFILES = {
    "short-9x16": (1080, 1920, 180),
    "standard-16x9": (1920, 1080, 900),
    "square-1x1": (1080, 1080, 300),
}


def validate_config(value):
    if not isinstance(value, dict):
        raise ValueError("Montage settings must be an object.")
    clips = value.get("clips")
    if (not isinstance(clips, list) or not MIN_CLIPS <= len(clips) <= MAX_CLIPS
            or any(not isinstance(item, str) for item in clips) or len(set(clips)) != len(clips)):
        raise ValueError(f"Select {MIN_CLIPS} to {MAX_CLIPS} different library clips.")
    for identifier in clips:
        web_app.video_path(identifier)
    profile = value.get("export_profile", "short-9x16")
    if profile not in EXPORT_PROFILES:
        raise ValueError("Choose a supported export profile.")
    _, _, max_duration = EXPORT_PROFILES[profile]
    target = value.get("duration")
    if type(target) is not int or not 15 <= target <= max_duration:
        raise ValueError(
            f"Montage duration must be between 15 and {max_duration} seconds for {profile}."
        )
    music = value.get("music", "")
    if not isinstance(music, str):
        raise ValueError("Music must be a local file path.")
    music = music.strip()
    if music:
        path = Path(music)
        if not path.is_absolute() or path.suffix.lower() not in MUSIC_EXTENSIONS or not path.is_file():
            raise ValueError("Choose an existing local MP3, WAV, M4A, AAC, FLAC, or OGG music file.")
        music = str(path.resolve())
    title = value.get("title", "")
    if not isinstance(title, str) or len(title) > 60 or any(ord(char) < 32 for char in title):
        raise ValueError("Montage title must be a single line of at most 60 characters.")
    return {
        "clips": clips,
        "duration": target,
        "music": music,
        "title": title.strip(),
        "export_profile": profile,
    }


def _allocate_durations(lengths, target, transition):
    budget = min(sum(lengths), target + transition * (len(lengths) - 1))
    result = [0.0] * len(lengths)
    pending = list(range(len(lengths)))
    while pending:
        share = budget / len(pending)
        short = [index for index in pending if lengths[index] <= share]
        if not short:
            for index in pending:
                result[index] = share
            break
        for index in short:
            result[index] = lengths[index]
            budget -= lengths[index]
            pending.remove(index)
    return result


def _music_onsets(path, duration):
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "error", "-stream_loop", "-1", "-i", str(path),
             "-t", str(duration), "-vn", "-ac", "1", "-ar", "22050",
             "-f", "f32le", "-"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Could not analyze the music file: {exc}") from exc
    samples = np.frombuffer(result.stdout, dtype="<f4")
    if not len(samples) or not np.isfinite(samples).all():
        raise RuntimeError("The music file contains no usable audio.")
    window = 1102
    samples = samples[:len(samples) // window * window]
    if not len(samples):
        return []
    energy = np.sqrt(np.mean(samples.reshape(-1, window) ** 2, axis=1))
    novelty = np.maximum(0, np.diff(energy, prepend=energy[0]))
    threshold = max(0.005, float(np.median(novelty) + 3 * np.median(np.abs(novelty - np.median(novelty)))))
    candidates = [
        index * window / 22050 for index in range(1, len(novelty) - 1)
        if novelty[index] >= threshold and novelty[index] >= novelty[index - 1]
        and novelty[index] > novelty[index + 1]
    ]
    onsets = []
    for position in candidates:
        if not onsets or position - onsets[-1] >= 0.2:
            onsets.append(position)
    return onsets


def _align_transitions(lengths, transition, onsets):
    lengths = list(lengths)
    elapsed = lengths[0]
    aligned = 0
    for index in range(len(lengths) - 1):
        center = elapsed - transition / 2
        eligible = [point for point in onsets if 0 <= center - point <= 0.5]
        if eligible:
            reduction = center - max(eligible)
            if lengths[index] - reduction >= 1.0:
                lengths[index] -= reduction
                elapsed -= reduction
                aligned += 1
        elapsed += lengths[index + 1] - transition
    return lengths, aligned


def render(config, job_dir):
    config = validate_config(config)
    width, height, max_duration = EXPORT_PROFILES[config["export_profile"]]
    paths = [web_app.video_path(identifier) for identifier in config["clips"]]
    try:
        lengths = [shorts_agent.get_video_duration(path) for path in paths]
        audio = [shorts_agent._video_has_audio(path) for path in paths]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"Could not inspect a selected clip: {exc}") from exc
    if any(not math.isfinite(length) or length < 1.0 for length in lengths):
        raise ValueError("Every selected clip must be at least one second long.")

    transition = 0.4
    segments = _allocate_durations(lengths, config["duration"], transition)
    aligned = 0
    if config["music"]:
        print("[Montage] Analyzing music onsets for approximate transition alignment...", flush=True)
        onsets = _music_onsets(Path(config["music"]), config["duration"])
        segments, aligned = _align_transitions(segments, transition, onsets)
        print(f"[Montage] Aligned {aligned} of {len(paths) - 1} transitions to detected onsets.", flush=True)
    total = sum(segments) - transition * (len(segments) - 1)
    if total <= 0 or total > config["duration"] + 0.00001:
        raise RuntimeError("Invalid montage timing.")

    output_dir = Path(job_dir) / "shorts_ready"
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"cinematic_{uuid.uuid4().hex[:12]}"
    output = output_dir / f"{stem}.mp4"
    partial = output_dir / f"{stem}.partial.mp4"
    title_image = Path(job_dir) / f"{stem}_title.png"
    command = ["ffmpeg", "-y", "-v", "error", "-filter_complex_threads", "1"]
    for path in paths:
        command += ["-i", str(path)]
    if config["music"]:
        command += ["-stream_loop", "-1", "-i", config["music"]]
    if config["title"]:
        font_path = Path(job_dir) / "assets" / "Bangers-Regular.ttf"
        if not font_path.is_file():
            font_path = Path(r"C:\Windows\Fonts\arialbd.ttf")
        if not font_path.is_file():
            raise RuntimeError("The montage title font is missing; check the Studio assets.")
        font = ImageFont.truetype(str(font_path), 76)
        shorts_agent._make_text_overlay(title_image, config["title"], font, 76, (255, 255, 255, 255), 280)
        command += ["-loop", "1", "-framerate", "30", "-i", str(title_image)]
    filters = []
    for index, (length, has_audio) in enumerate(zip(segments, audio)):
        filters.append(
            f"[{index}:v]trim=duration={length:.6f},setpts=PTS-STARTPTS,fps=30,"
            f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
            f"setsar=1,format=yuv420p,settb=AVTB[v{index}]"
        )
        audio_source = f"[{index}:a]" if has_audio else "anullsrc=r=48000:cl=stereo,"
        filters.append(
            f"{audio_source}aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad,atrim=duration={length:.6f},asetpts=PTS-STARTPTS[a{index}]"
        )
    video, sound, elapsed = "v0", "a0", segments[0]
    for index in range(1, len(paths)):
        offset = elapsed - transition
        filters.append(f"[{video}][v{index}]xfade=transition=fade:duration={transition}:offset={offset:.6f}[vx{index}]")
        filters.append(f"[{sound}][a{index}]acrossfade=d={transition}[ax{index}]")
        video, sound = f"vx{index}", f"ax{index}"
        elapsed += segments[index] - transition
    if config["title"]:
        title_index = len(paths) + int(bool(config["music"]))
        filters.append(f"[{video}][{title_index}:v]overlay=0:0:shortest=1:enable='between(t,0,3)'[titled]")
        video = "titled"
    if config["music"]:
        filters.append(
            f"[{len(paths)}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"atrim=duration={total:.6f},asetpts=PTS-STARTPTS[music]"
        )
        filters.append(f"[{sound}][music]amix=inputs=2:weights='0.75 0.25':normalize=0:duration=first[mix]")
        sound = "mix"
    command += [
        "-filter_complex", ";".join(filters), "-map", f"[{video}]", "-map", f"[{sound}]",
        "-t", f"{total:.6f}", *shorts_agent._video_encoder_args(20),
        "-threads", "2", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(partial),
    ]
    print(f"[Montage] Rendering {len(paths)} clips ({total:.1f}s).", flush=True)
    try:
        subprocess.run(command, check=True)
        shorts_agent.validate_short_export(
            partial, total, width=width, height=height, max_duration=max_duration
        )
        manifest = {
            "format": "cinematic montage", "title": config["title"] or "Cinematic Montage",
            "input_files": [path.name for path in paths],
            "segment_seconds": [round(length, 3) for length in segments],
            "transition_seconds": transition, "music_used": bool(config["music"]),
            "onset_aligned_transitions": aligned,
            "export_profile": config["export_profile"],
        }
        shorts_agent._atomic_write_text(output.with_suffix(".sources.json"), json.dumps(manifest, ensure_ascii=False, indent=2))
        partial.replace(output)
    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
        output.with_suffix(".sources.json").unlink(missing_ok=True)
        raise RuntimeError(f"Montage rendering failed: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
        title_image.unlink(missing_ok=True)
    print(f"[Montage] Saved {output.name}", flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    job_dir = os.getenv("YT_AGENT_WEB_JOB_DIR", "").strip()
    if not job_dir:
        raise RuntimeError("Montage rendering requires an isolated Studio job directory.")
    config = json.loads(args.config.read_text(encoding="utf-8"))
    shorts_agent.verify_system_tools()
    render(config, Path(job_dir))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
