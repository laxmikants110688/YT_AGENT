"""Channel Brand Kit ('Studio DNA') storage, validation, and ASS/FFmpeg helpers."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any


CAPTION_PRESETS: dict[str, dict[str, Any]] = {
    "mrbeast-pop": {
        "label": "MrBeast Pop",
        "font": "Arial Black",
        "size": 78,
        "primary": "&H00FFFFFF",
        "active": "&H0000FFFF",
        "outline": "&H00000000",
        "outline_width": 6,
        "shadow": 3,
        "pop_scale": 118,
    },
    "hormozi-bold": {
        "label": "Hormozi Bold",
        "font": "Impact",
        "size": 84,
        "primary": "&H00FFFFFF",
        "active": "&H0000FF66",
        "outline": "&H00000000",
        "outline_width": 8,
        "shadow": 4,
        "pop_scale": 122,
    },
    "gaming-neon": {
        "label": "Gaming Neon",
        "font": "Bangers",
        "size": 82,
        "primary": "&H00FFF5E6",
        "active": "&H00FFFF00",
        "outline": "&H00300030",
        "outline_width": 7,
        "shadow": 3,
        "pop_scale": 120,
    },
    "clean-minimal": {
        "label": "Clean Minimal",
        "font": "Arial",
        "size": 68,
        "primary": "&H00FFFFFF",
        "active": "&H0066E0FF",
        "outline": "&H00141414",
        "outline_width": 4,
        "shadow": 1,
        "pop_scale": 108,
    },
}

LAYOUT_MODES = ("blurred-canvas", "split-screen-facecam", "full-bleed")
WATERMARK_POSITIONS = ("drift", "top-left", "top-right", "bottom-left", "off")
HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

DEFAULT_BRAND_KIT: dict[str, Any] = {
    "channel_name": "Gaming Studio",
    "channel_handle": "@THELAX1106",
    "primary_color": "#FFE500",
    "accent_color": "#00E5FF",
    "background_color": "#0F172A",
    "caption_preset": "mrbeast-pop",
    "font_name": "Arial",
    "tone_of_voice": "Energetic, authentic gamer-to-gamer commentary with concrete details and zero fluff.",
    "voice_a": "af_heart",
    "voice_b": "am_michael",
    "watermark_position": "drift",
    "layout_mode": "blurred-canvas",
    "facecam_box": {"x": 0.02, "y": 0.65, "w": 0.28, "h": 0.30},
    "gameplay_box": {"x": 0.15, "y": 0.0, "w": 0.70, "h": 1.0},
    "banned_phrases": [
        "you won't believe what happens next",
        "gone wrong",
        "100% real not clickbait",
    ],
    "default_cta": "Full breakdown linked in the related video.",
    "music_license_note": "Royalty-free / creator-licensed local audio track.",
}


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    cleaned = color.strip()
    if not HEX_COLOR_RE.fullmatch(cleaned):
        return (255, 229, 0)
    return (int(cleaned[1:3], 16), int(cleaned[3:5], 16), int(cleaned[5:7], 16))


def hex_to_ass_bgr(color: str) -> str:
    r, g, b = hex_to_rgb(color)
    return f"&H00{b:02X}{g:02X}{r:02X}"


def _validate_box(box: Any, name: str) -> dict[str, float]:
    if not isinstance(box, dict):
        raise ValueError(f"{name} must be an object with x, y, w, h.")
    parsed: dict[str, float] = {}
    for key in ("x", "y", "w", "h"):
        val = box.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
            raise ValueError(f"{name}.{key} must be a finite number.")
        parsed[key] = round(float(val), 4)
    if not (0.0 <= parsed["x"] < 1.0 and 0.0 <= parsed["y"] < 1.0):
        raise ValueError(f"{name} x and y must be between 0 and 1.")
    if not (0.05 <= parsed["w"] <= 1.0 and 0.05 <= parsed["h"] <= 1.0):
        raise ValueError(f"{name} w and h must be between 0.05 and 1.0.")
    if parsed["x"] + parsed["w"] > 1.001 or parsed["y"] + parsed["h"] > 1.001:
        raise ValueError(f"{name} must stay inside the 0..1 frame bounds.")
    return parsed


def validate_brand_kit(value: dict[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return dict(DEFAULT_BRAND_KIT)
    if not isinstance(value, dict):
        raise ValueError("Brand kit must be a JSON object.")
    merged = {**DEFAULT_BRAND_KIT, **value}
    for key, limit in (
        ("channel_name", 80),
        ("channel_handle", 40),
        ("font_name", 60),
        ("tone_of_voice", 400),
        ("voice_a", 60),
        ("voice_b", 60),
        ("default_cta", 160),
        ("music_license_note", 240),
    ):
        raw = merged.get(key, "")
        if not isinstance(raw, str):
            raise ValueError(f"{key} must be text.")
        merged[key] = " ".join(raw.split())[:limit]
    if not merged["channel_name"]:
        merged["channel_name"] = DEFAULT_BRAND_KIT["channel_name"]
    if not merged["voice_a"]:
        merged["voice_a"] = DEFAULT_BRAND_KIT["voice_a"]
    if not merged["voice_b"]:
        merged["voice_b"] = DEFAULT_BRAND_KIT["voice_b"]

    for color_key in ("primary_color", "accent_color", "background_color"):
        color = str(merged.get(color_key, "")).strip()
        if not HEX_COLOR_RE.fullmatch(color):
            raise ValueError(f"{color_key} must be a 6-digit hex color like #FFE500.")
        merged[color_key] = color.upper()

    if merged["caption_preset"] not in CAPTION_PRESETS:
        raise ValueError(f"caption_preset must be one of {', '.join(CAPTION_PRESETS)}.")
    if merged["layout_mode"] not in LAYOUT_MODES:
        raise ValueError(f"layout_mode must be one of {', '.join(LAYOUT_MODES)}.")
    if merged["watermark_position"] not in WATERMARK_POSITIONS:
        raise ValueError(f"watermark_position must be one of {', '.join(WATERMARK_POSITIONS)}.")

    merged["facecam_box"] = _validate_box(merged["facecam_box"], "facecam_box")
    merged["gameplay_box"] = _validate_box(merged["gameplay_box"], "gameplay_box")

    banned = merged.get("banned_phrases", [])
    if not isinstance(banned, list) or len(banned) > 50:
        raise ValueError("banned_phrases must be a list of up to 50 items.")
    cleaned_banned: list[str] = []
    for item in banned:
        if not isinstance(item, str):
            raise ValueError("Every banned phrase must be text.")
        text = " ".join(item.split()).strip()[:100]
        if text and text.casefold() not in {p.casefold() for p in cleaned_banned}:
            cleaned_banned.append(text)
    merged["banned_phrases"] = cleaned_banned
    return merged


def prompt_guidance(kit: dict[str, Any]) -> str:
    """Return concise creator DNA prompt guidance for LLM script/title generation."""
    validated = validate_brand_kit(kit)
    lines = [f"CHANNEL VOICE & TONE ({validated['channel_name']}): {validated['tone_of_voice']}"]
    if validated["banned_phrases"]:
        lines.append(
            "AVOID THESE BANNED CLICKBAIT PHRASES: "
            + ", ".join(f'"{phrase}"' for phrase in validated["banned_phrases"][:12])
        )
    return "\n".join(lines)


def build_vertical_layout_filter(source_label: str, kit: dict[str, Any]) -> str:
    """Build the 1080x1920 vertical video compositing filterchain from Brand Kit layout mode."""
    validated = validate_brand_kit(kit)
    mode = validated["layout_mode"]
    if mode == "full-bleed":
        return (
            f"{source_label}scale=1080:1920:force_original_aspect_ratio=increase,"
            "crop=1080:1920,setsar=1[canvas];"
        )
    if mode == "split-screen-facecam":
        fc = validated["facecam_box"]
        gp = validated["gameplay_box"]
        return (
            f"{source_label}split=2[fc_raw][gp_raw];"
            f"[fc_raw]crop=iw*{fc['w']:.4f}:ih*{fc['h']:.4f}:iw*{fc['x']:.4f}:ih*{fc['y']:.4f},"
            "scale=1080:640:force_original_aspect_ratio=increase,crop=1080:640,setsar=1[top_cam];"
            f"[gp_raw]crop=iw*{gp['w']:.4f}:ih*{gp['h']:.4f}:iw*{gp['x']:.4f}:ih*{gp['y']:.4f},"
            "scale=1080:1280:force_original_aspect_ratio=increase,crop=1080:1280,setsar=1[bot_game];"
            "[top_cam][bot_game]vstack=inputs=2[canvas];"
        )
    # Default: fast quarter-res blurred background + centered gameplay
    return (
        f"{source_label}split=2[bg_raw][fg_raw];"
        "[bg_raw]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "boxblur=6:1,scale=1080:1920:flags=bilinear,eq=brightness=-0.16[bg];"
        "[fg_raw]scale=1240:-2,crop=1080:ih:(iw-1080)/2:0[fg];"
        "[bg][fg]overlay=0:(H-h)/2[canvas];"
    )


def watermark_overlay_expression(position: str) -> str | None:
    if position == "off":
        return None
    if position == "top-left":
        return "x=36:y=96"
    if position == "top-right":
        return "x=W-w-36:y=96"
    if position == "bottom-left":
        return "x=36:y=H-h-220"
    return "x='W*0.12+(W*0.52)*(0.5+0.5*sin(t*0.45))':y='H*0.22+(H*0.48)*(0.5+0.5*cos(t*0.33))'"


class BrandKitStore:
    """SQLite persistence for Channel Brand Kit inside dashboard.sqlite3."""

    def __init__(self, database: str | Path):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.database), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.db:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS brand_kit (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
            )

    def close(self) -> None:
        self.db.close()

    def get(self) -> dict[str, Any]:
        row = self.db.execute("SELECT value FROM brand_kit WHERE id=1").fetchone()
        if not row:
            return dict(DEFAULT_BRAND_KIT)
        try:
            return validate_brand_kit(json.loads(row["value"]))
        except (ValueError, TypeError):
            return dict(DEFAULT_BRAND_KIT)

    def save(self, data: dict[str, Any]) -> dict[str, Any]:
        validated = validate_brand_kit(data)
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO brand_kit(id, value) VALUES (1, ?)",
                (json.dumps(validated, ensure_ascii=False),),
            )
        return validated
