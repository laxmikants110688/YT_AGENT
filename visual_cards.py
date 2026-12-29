"""Data-driven visual overlay cards (Stat, Steam CCU Chart, Patch Callout, Quote, Comment Bubble)."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any, Sequence

from PIL import Image, ImageDraw, ImageFont

import brand_kit


CARD_TYPES = ("stat", "ccu-chart", "patch-notes", "quote", "comment-bubble")


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\impact.ttf",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
        ]
    )
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _draw_rounded_panel(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    *,
    fill: tuple[int, int, int, int],
    outline: tuple[int, int, int, int],
    radius: int = 28,
    width: int = 4,
) -> ImageDraw.ImageDraw:
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    return draw


def _wrap_lines(text: str, chars: int, max_lines: int) -> list[str]:
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    lines = textwrap.wrap(cleaned, width=chars)[:max_lines]
    if len(textwrap.wrap(cleaned, width=chars)) > max_lines and lines:
        lines[-1] = lines[-1].rstrip(". ")[: max(4, chars - 3)] + "..."
    return lines


def render_stat_card(
    output_path: Path,
    *,
    label: str,
    metric: str,
    delta: str = "",
    source: str = "",
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Render a transparent full-frame overlay with a crisp broadcast stat card."""
    theme = brand_kit.validate_brand_kit(kit)
    primary = brand_kit.hex_to_rgb(theme["primary_color"])
    accent = brand_kit.hex_to_rgb(theme["accent_color"])
    bg = brand_kit.hex_to_rgb(theme["background_color"])
    w, h = canvas_size
    is_vertical = h > w

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_w = int(w * (0.86 if is_vertical else 0.44))
    card_h = int(h * (0.20 if is_vertical else 0.34))
    x0 = (w - card_w) // 2 if is_vertical else int(w * 0.52)
    y0 = int(h * (0.14 if is_vertical else 0.12))
    draw = _draw_rounded_panel(
        canvas,
        (x0, y0, x0 + card_w, y0 + card_h),
        fill=(*bg, 232),
        outline=(*accent, 255),
        radius=28,
        width=5,
    )
    # Left accent bar
    draw.rounded_rectangle((x0 + 14, y0 + 22, x0 + 26, y0 + card_h - 22), radius=6, fill=(*primary, 255))

    pad_x = x0 + 48
    title_font = _load_font(34 if is_vertical else 28, bold=True)
    metric_font = _load_font(86 if is_vertical else 72, bold=True)
    meta_font = _load_font(28 if is_vertical else 24, bold=False)

    draw.text((pad_x, y0 + 28), label.upper()[:48], font=title_font, fill=(*accent, 255))
    draw.text((pad_x, y0 + 82), metric[:26], font=metric_font, fill=(255, 255, 255, 255))
    if delta:
        badge_color = (34, 197, 94, 255) if not delta.strip().startswith("-") else (239, 68, 68, 255)
        draw.text((pad_x, y0 + 190 if is_vertical else y0 + 175), delta[:40], font=title_font, fill=badge_color)
    if source:
        draw.text(
            (pad_x, y0 + card_h - 48),
            f"Source: {source[:54]}",
            font=meta_font,
            fill=(203, 213, 225, 230),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def render_ccu_chart_card(
    output_path: Path,
    *,
    title: str,
    values: Sequence[float],
    labels: Sequence[str] = (),
    source: str = "Steam Charts",
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Render a sparkline / bar-chart trend overlay card (e.g. Steam CCU surge)."""
    points = [float(v) for v in values if isinstance(v, (int, float))]
    if len(points) < 2:
        raise ValueError("CCU chart requires at least 2 numeric values.")
    theme = brand_kit.validate_brand_kit(kit)
    primary = brand_kit.hex_to_rgb(theme["primary_color"])
    accent = brand_kit.hex_to_rgb(theme["accent_color"])
    bg = brand_kit.hex_to_rgb(theme["background_color"])
    w, h = canvas_size
    is_vertical = h > w

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_w = int(w * (0.88 if is_vertical else 0.48))
    card_h = int(h * (0.25 if is_vertical else 0.44))
    x0 = (w - card_w) // 2 if is_vertical else int(w * 0.48)
    y0 = int(h * (0.13 if is_vertical else 0.12))
    draw = _draw_rounded_panel(
        canvas,
        (x0, y0, x0 + card_w, y0 + card_h),
        fill=(*bg, 236),
        outline=(*primary, 255),
        radius=28,
        width=5,
    )
    title_font = _load_font(34 if is_vertical else 28, bold=True)
    small_font = _load_font(24 if is_vertical else 20, bold=False)
    draw.text((x0 + 36, y0 + 24), title[:48], font=title_font, fill=(255, 255, 255, 255))

    chart_x0, chart_y0 = x0 + 44, y0 + 92
    chart_x1, chart_y1 = x0 + card_w - 44, y0 + card_h - 76
    chart_w = max(1, chart_x1 - chart_x0)
    chart_h = max(1, chart_y1 - chart_y0)

    # Subtle gridlines
    for frac in (0.0, 0.5, 1.0):
        gy = int(chart_y0 + chart_h * frac)
        draw.line((chart_x0, gy, chart_x1, gy), fill=(148, 163, 184, 70), width=2)

    low, high = min(points), max(points)
    span = (high - low) or 1.0
    coords = []
    for idx, val in enumerate(points):
        px = int(chart_x0 + chart_w * idx / (len(points) - 1))
        py = int(chart_y1 - chart_h * ((val - low) / span))
        coords.append((px, py))

    # Draw bars + trend line
    bar_w = max(8, int(chart_w / (len(points) * 2.2)))
    for px, py in coords:
        draw.rounded_rectangle(
            (px - bar_w // 2, py, px + bar_w // 2, chart_y1),
            radius=4,
            fill=(*accent, 110),
        )
    draw.line(coords, fill=(*primary, 255), width=6, joint="curve")
    for px, py in coords:
        draw.ellipse((px - 7, py - 7, px + 7, py + 7), fill=(255, 255, 255, 255), outline=(*primary, 255), width=3)

    peak_label = f"Peak: {high:,.0f} · Latest: {points[-1]:,.0f}"
    draw.text((x0 + 36, y0 + card_h - 52), f"{peak_label}  |  {source[:30]}", font=small_font, fill=(203, 213, 225, 235))
    if labels:
        step = max(1, len(labels) // 4)
        for idx in range(0, min(len(labels), len(coords)), step):
            draw.text((coords[idx][0] - 18, chart_y1 + 6), str(labels[idx])[:8], font=small_font, fill=(148, 163, 184, 230))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def render_patch_note_card(
    output_path: Path,
    *,
    heading: str,
    bullets: Sequence[str],
    badge: str = "PATCH UPDATE",
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Render a patch-note / change-log callout card."""
    items = [str(b).strip() for b in bullets if str(b).strip()][:4]
    if not items:
        raise ValueError("Patch-note card requires at least one bullet item.")
    theme = brand_kit.validate_brand_kit(kit)
    primary = brand_kit.hex_to_rgb(theme["primary_color"])
    accent = brand_kit.hex_to_rgb(theme["accent_color"])
    bg = brand_kit.hex_to_rgb(theme["background_color"])
    w, h = canvas_size
    is_vertical = h > w

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_w = int(w * (0.88 if is_vertical else 0.50))
    card_h = int(h * (0.28 if is_vertical else 0.48))
    x0 = (w - card_w) // 2 if is_vertical else int(w * 0.46)
    y0 = int(h * (0.13 if is_vertical else 0.12))
    draw = _draw_rounded_panel(
        canvas,
        (x0, y0, x0 + card_w, y0 + card_h),
        fill=(*bg, 238),
        outline=(*accent, 255),
        radius=26,
        width=5,
    )
    badge_font = _load_font(24 if is_vertical else 22, bold=True)
    head_font = _load_font(38 if is_vertical else 32, bold=True)
    body_font = _load_font(30 if is_vertical else 24, bold=False)

    draw.rounded_rectangle((x0 + 32, y0 + 24, x0 + 270, y0 + 64), radius=12, fill=(*primary, 255))
    draw.text((x0 + 48, y0 + 30), badge.upper()[:22], font=badge_font, fill=(15, 23, 42, 255))
    draw.text((x0 + 32, y0 + 82), heading[:46], font=head_font, fill=(255, 255, 255, 255))

    cursor_y = y0 + 148
    for item in items:
        prefix = "+" if any(k in item.lower() for k in ("buff", "new", "added", "boost")) else "•"
        bullet_color = (74, 222, 128, 255) if prefix == "+" else (*accent, 255)
        draw.text((x0 + 36, cursor_y), prefix, font=head_font, fill=bullet_color)
        for line in _wrap_lines(item, 40 if is_vertical else 44, 2):
            draw.text((x0 + 72, cursor_y + 4), line, font=body_font, fill=(241, 245, 249, 255))
            cursor_y += 38 if is_vertical else 32
        cursor_y += 14

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def render_quote_card(
    output_path: Path,
    *,
    quote: str,
    author: str,
    publisher: str = "",
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Render an attributed quote pop-up card."""
    theme = brand_kit.validate_brand_kit(kit)
    primary = brand_kit.hex_to_rgb(theme["primary_color"])
    bg = brand_kit.hex_to_rgb(theme["background_color"])
    w, h = canvas_size
    is_vertical = h > w

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_w = int(w * (0.88 if is_vertical else 0.50))
    card_h = int(h * (0.24 if is_vertical else 0.40))
    x0 = (w - card_w) // 2 if is_vertical else int(w * 0.46)
    y0 = int(h * (0.14 if is_vertical else 0.14))
    draw = _draw_rounded_panel(
        canvas,
        (x0, y0, x0 + card_w, y0 + card_h),
        fill=(*bg, 238),
        outline=(*primary, 255),
        radius=28,
        width=5,
    )
    quote_font = _load_font(38 if is_vertical else 32, bold=True)
    attr_font = _load_font(28 if is_vertical else 24, bold=False)

    lines = _wrap_lines(f'"{quote}"', 34 if is_vertical else 40, 4)
    cy = y0 + 36
    for line in lines:
        draw.text((x0 + 40, cy), line, font=quote_font, fill=(255, 255, 255, 255))
        cy += 48 if is_vertical else 40
    attribution = f"— {author}" + (f" ({publisher})" if publisher else "")
    draw.text((x0 + 40, y0 + card_h - 56), attribution[:58], font=attr_font, fill=(*primary, 255))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def render_comment_bubble(
    output_path: Path,
    *,
    author: str,
    comment_text: str,
    likes: int = 0,
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Render a YouTube Reply-Short comment bubble overlay positioned in the safe top zone."""
    theme = brand_kit.validate_brand_kit(kit)
    accent = brand_kit.hex_to_rgb(theme["accent_color"])
    w, h = canvas_size
    is_vertical = h > w

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    card_w = int(w * (0.86 if is_vertical else 0.46))
    card_h = int(h * (0.17 if is_vertical else 0.28))
    x0 = (w - card_w) // 2 if is_vertical else int(w * 0.06)
    y0 = int(h * (0.13 if is_vertical else 0.10))
    draw = _draw_rounded_panel(
        canvas,
        (x0, y0, x0 + card_w, y0 + card_h),
        fill=(255, 255, 255, 248),
        outline=(*accent, 255),
        radius=30,
        width=5,
    )
    # Avatar circle
    av_r = 34 if is_vertical else 28
    av_cx, av_cy = x0 + 54, y0 + 58
    draw.ellipse((av_cx - av_r, av_cy - av_r, av_cx + av_r, av_cy + av_r), fill=(30, 41, 59, 255))
    initial = (author.lstrip("@").strip()[:1] or "Y").upper()
    init_font = _load_font(34 if is_vertical else 28, bold=True)
    draw.text((av_cx - 12, av_cy - 20), initial, font=init_font, fill=(255, 255, 255, 255))

    handle_font = _load_font(28 if is_vertical else 24, bold=True)
    body_font = _load_font(34 if is_vertical else 26, bold=True)
    handle = author if author.startswith("@") else f"@{author}"
    header = f"Replying to {handle[:28]}" + (f" · {likes:,} likes" if likes > 0 else "")
    draw.text((x0 + 104, y0 + 34), header, font=handle_font, fill=(71, 85, 105, 255))

    cy = y0 + 82
    for line in _wrap_lines(comment_text, 34 if is_vertical else 38, 3):
        draw.text((x0 + 104, cy), line, font=body_font, fill=(15, 23, 42, 255))
        cy += 44 if is_vertical else 34

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path)
    return output_path


def render_card_from_spec(
    output_path: Path,
    spec: dict[str, Any],
    *,
    canvas_size: tuple[int, int] = (1080, 1920),
    kit: dict[str, Any] | None = None,
) -> Path:
    """Dispatch helper for API & pipeline card generation."""
    if not isinstance(spec, dict):
        raise ValueError("Card specification must be a JSON object.")
    kind = str(spec.get("type", "")).strip().lower()
    if kind == "stat":
        return render_stat_card(
            output_path,
            label=str(spec.get("label", "KEY STAT")),
            metric=str(spec.get("metric", "100%")),
            delta=str(spec.get("delta", "")),
            source=str(spec.get("source", "")),
            canvas_size=canvas_size,
            kit=kit,
        )
    if kind == "ccu-chart":
        return render_ccu_chart_card(
            output_path,
            title=str(spec.get("title", "Steam Player Trend")),
            values=spec.get("values") or [],
            labels=spec.get("labels") or [],
            source=str(spec.get("source", "Steam Charts")),
            canvas_size=canvas_size,
            kit=kit,
        )
    if kind == "patch-notes":
        return render_patch_note_card(
            output_path,
            heading=str(spec.get("heading", "Latest Patch Notes")),
            bullets=spec.get("bullets") or [],
            badge=str(spec.get("badge", "PATCH UPDATE")),
            canvas_size=canvas_size,
            kit=kit,
        )
    if kind == "quote":
        return render_quote_card(
            output_path,
            quote=str(spec.get("quote", "")),
            author=str(spec.get("author", "Developer")),
            publisher=str(spec.get("publisher", "")),
            canvas_size=canvas_size,
            kit=kit,
        )
    if kind == "comment-bubble":
        return render_comment_bubble(
            output_path,
            author=str(spec.get("author", "@viewer")),
            comment_text=str(spec.get("comment_text", "")),
            likes=int(spec.get("likes") or 0),
            canvas_size=canvas_size,
            kit=kit,
        )
    raise ValueError(f"Unsupported visual card type: {kind}. Choose one of {', '.join(CARD_TYPES)}.")
