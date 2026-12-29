"""Isolated thumbnail candidate extraction and rendering for local MP4 files."""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat


CANDIDATE_COUNT = 6
WIDTH = 1280
HEIGHT = 720
MAX_TITLE_LENGTH = 160
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")


def _source_path(video_path: str | Path) -> Path:
    path = Path(video_path)
    if not path.is_absolute():
        path = (Path.cwd() / path).resolve()
    else:
        path = path.resolve()
    if path.suffix.lower() != ".mp4":
        raise ValueError("Thumbnail source must be a local MP4 file.")
    if not path.is_file():
        raise ValueError(f"Thumbnail source does not exist: {path}")
    return path


def _run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, check=True, **kwargs)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode("utf-8", errors="replace").strip() if isinstance(
            exc.stderr, bytes
        ) else ""
        message = f"FFmpeg command failed{f': {detail}' if detail else '.'}"
        raise RuntimeError(message) from exc
    except OSError as exc:
        raise RuntimeError(f"Could not run FFmpeg: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg command timed out.") from exc


def _probe_video(video: Path) -> float:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "format=duration:stream=codec_name,width,height",
            "-of",
            "json",
            str(video),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=30,
        text=True,
    )
    try:
        probe = json.loads(result.stdout)
        duration = float(probe["format"]["duration"])
        streams = probe.get("streams") or []
        if not streams:
            raise ValueError
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        # A numeric duration is accepted for ffprobe wrappers that omit JSON metadata.
        try:
            duration = float(str(result.stdout).strip())
        except (TypeError, ValueError) as exc:
            raise RuntimeError("ffprobe did not report a valid video stream and duration.") from exc
    if duration <= 0:
        raise ValueError("The MP4 duration must be greater than zero.")
    return duration


def _candidate_directory(video: Path) -> Path:
    path = video.with_name(f".{video.stem}_thumbnail_candidates")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stable_id(prefix: str, video: Path, *parts: Any) -> str:
    digest_source = "|".join(
        [str(video), str(video.stat().st_mtime_ns), *(str(part) for part in parts)]
    )
    return f"{prefix}-{hashlib.sha256(digest_source.encode('utf-8')).hexdigest()[:16]}"


def _iso_mtime(path: Path) -> str:
    value = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _url(path: Path, base_url: str | None) -> str:
    if base_url:
        quoted_name = path.name.replace(" ", "%20")
        return f"{base_url.rstrip('/')}/{quoted_name}"
    return path.resolve().as_uri()


def _image_metrics(data: bytes) -> tuple[dict[str, Any], int, int]:
    try:
        with Image.open(io.BytesIO(data)) as image:
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            gray = image.convert("L")
            width, height = image.size
            contrast = float(ImageStat.Stat(gray).stddev[0])
            sharpness = float(ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).stddev[0])
            return (
                {"sharpness": round(sharpness, 4), "contrast": round(contrast, 4)},
                width,
                height,
            )
    except (OSError, ValueError) as exc:
        raise RuntimeError("FFmpeg did not produce a valid JPEG candidate.") from exc


def extract_candidates(
    video_path: str | Path, *, url_prefix: str | None = None
) -> dict[str, Any]:
    """Extract and persist six deterministic, 0-based candidate records."""
    video = _source_path(video_path)
    duration = _probe_video(video)
    candidate_dir = _candidate_directory(video)
    candidates: list[dict[str, Any]] = []

    for index in range(CANDIDATE_COUNT):
        timestamp = duration * (index + 1) / (CANDIDATE_COUNT + 1)
        result = _run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{timestamp:.6f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                "-vf",
                f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
                f"crop={WIDTH}:{HEIGHT}",
                "-q:v",
                "2",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
        )
        data = result.stdout
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise RuntimeError(f"FFmpeg produced no image data for candidate {index}.")
        metrics, width, height = _image_metrics(bytes(data))
        candidate_path = candidate_dir / f"candidate_{index + 1:02d}.jpg"
        candidate_path.write_bytes(data)
        candidates.append(
            {
                "id": _stable_id("candidate", video, index, f"{timestamp:.6f}"),
                "index": index,
                "timestamp_seconds": round(timestamp, 6),
                "timestamp_ms": round(timestamp * 1000),
                "width": width,
                "height": height,
                **metrics,
                "path": str(candidate_path.resolve()),
                "url": _url(candidate_path, url_prefix),
            }
        )

    return {
        "id": _stable_id("thumbnail-job", video),
        "video_path": str(video),
        "video_url": _url(video, url_prefix),
        "video_updated_at": _iso_mtime(video),
        "duration_seconds": round(duration, 6),
        "candidate_count": CANDIDATE_COUNT,
        "candidates": candidates,
    }


generate_candidates = extract_candidates


def _clean_title(title: str | None) -> str:
    if title is None:
        return ""
    if not isinstance(title, str):
        raise ValueError("Thumbnail title must be text or null.")
    title = _CONTROL_CHARACTERS.sub(" ", title)
    title = " ".join(title.split())
    if len(title) > MAX_TITLE_LENGTH:
        raise ValueError(f"Thumbnail title cannot exceed {MAX_TITLE_LENGTH} characters.")
    return title


def _font(size: int) -> ImageFont.ImageFont:
    candidates = (
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
    )
    for font_path in candidates:
        try:
            return ImageFont.truetype(font_path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _overlay_title(image: Image.Image, title: str) -> Image.Image:
    canvas = ImageOps.fit(image.convert("RGB"), (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    if not title:
        return canvas

    words = title.split()
    font_size = 76
    lines: list[str] = []
    font = _font(font_size)
    max_width = WIDTH - 160
    while font_size >= 28:
        font = _font(font_size)
        probe = ImageDraw.Draw(canvas)
        lines = []
        current = ""
        for word in words:
            proposed = f"{current} {word}".strip()
            if current and probe.textbbox((0, 0), proposed, font=font, stroke_width=2)[2] > max_width:
                lines.append(current)
                current = word
            else:
                current = proposed
        if current:
            lines.append(current)
        if len(lines) <= 2:
            break
        font_size -= 4

    draw = ImageDraw.Draw(canvas)
    line_height = max(1, draw.textbbox((0, 0), "Ag", font=font)[3])
    total_height = len(lines) * int(line_height * 1.08)
    y = HEIGHT - total_height - 58
    box = (60, y - 24, WIDTH - 60, HEIGHT - 25)
    draw.rounded_rectangle(box, radius=24, fill=(0, 0, 0, 210))
    for line in lines:
        bounds = draw.textbbox((0, 0), line, font=font, stroke_width=3)
        x = (WIDTH - (bounds[2] - bounds[0])) // 2 - bounds[0]
        draw.text(
            (x, y),
            line,
            font=font,
            fill=(255, 245, 70),
            stroke_width=5,
            stroke_fill=(0, 0, 0),
        )
        y += int(line_height * 1.08)
    return canvas


def select_frame(
    video_path: str | Path,
    frame_index: int,
    title: str | None = None,
    *,
    url_prefix: str | None = None,
    candidate_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Select a zero-based candidate and write the final thumbnail beside the MP4."""
    if isinstance(frame_index, bool) or not isinstance(frame_index, int):
        raise ValueError("Frame index must be an integer.")
    if not 0 <= frame_index < CANDIDATE_COUNT:
        raise ValueError(f"Frame index must be between 0 and {CANDIDATE_COUNT - 1}.")
    clean_title = _clean_title(title)
    payload = candidate_payload or extract_candidates(video_path, url_prefix=url_prefix)
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if not isinstance(candidates, list):
        raise ValueError("candidate_payload must contain a candidates list.")
    try:
        candidate = next(item for item in candidates if item.get("index") == frame_index)
    except (StopIteration, AttributeError) as exc:
        raise ValueError(f"Candidate index {frame_index} is unavailable.") from exc

    video = _source_path(video_path)
    expected_video = Path(str(payload.get("video_path", video))).resolve()
    if expected_video != video:
        raise ValueError("Candidate payload belongs to a different video.")
    candidate_path = (
        _candidate_directory(video) / f"candidate_{frame_index + 1:02d}.jpg"
    )
    if not candidate_path.is_file():
        raise ValueError(f"Candidate image is missing: {candidate_path}")

    output_path = video.with_name(f"{video.stem}_thumbnail.jpg")
    try:
        with Image.open(candidate_path) as source:
            rendered = _overlay_title(source, clean_title)
            rendered.save(output_path, format="JPEG", quality=95, optimize=True)
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"Could not render the selected thumbnail: {exc}") from exc

    return {
        "id": _stable_id("thumbnail", video, frame_index, clean_title),
        "video_path": str(video),
        "selected_candidate_id": candidate["id"],
        "selected_index": frame_index,
        "timestamp_seconds": candidate["timestamp_seconds"],
        "timestamp_ms": candidate["timestamp_ms"],
        "title": clean_title or None,
        "width": WIDTH,
        "height": HEIGHT,
        "path": str(output_path.resolve()),
        "url": _url(output_path, url_prefix),
        "video_updated_at": _iso_mtime(video),
    }


select_thumbnail = select_frame
create_thumbnail = select_frame

