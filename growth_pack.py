"""Items #7 & #8: Title Variants, Auto-Chapters, Pinned Comments, Community Polls & Feed Preview."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import brand_kit


def _fmt_ts(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


def build_title_variants(
    base_title: str,
    *,
    game: str = "",
    hook: str = "",
    is_short: bool = True,
    kit: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate 5 distinct psychological title variants with mobile truncation diagnostics."""
    theme = brand_kit.validate_brand_kit(kit)
    banned = {p.casefold() for p in theme.get("banned_phrases", [])}
    clean_title = " ".join(str(base_title or "Gaming Moment").split())
    clean_game = " ".join(str(game or "").split())
    prefix = f"{clean_game}: " if clean_game and clean_game.casefold() not in clean_title.casefold() else ""
    max_mobile = 42 if is_short else 58

    raw_variants = [
        ("Curiosity Gap", f"Why Nobody Noticed {clean_title}" if len(clean_title) < 28 else f"The Hidden Detail in {clean_title}"),
        ("High Stakes", f"{prefix}{clean_title} (Zero Margin)" if prefix else f"{clean_title} — Last Second Save"),
        ("Contrarian", f"Stop Playing {clean_game or 'This'} Wrong: {clean_title}" if clean_game else f"Everyone Missed This: {clean_title}"),
        ("Numbered / Direct", f"{prefix}{clean_title}" if prefix else clean_title),
        ("Search / SEO", f"{clean_game} {clean_title} Explained".strip() if clean_game else f"{clean_title} Breakdown"),
    ]
    if hook and len(hook.strip()) >= 8:
        raw_variants[0] = ("Hook-First Curiosity", f"{hook.strip().rstrip('.!?')}? ({clean_game})" if clean_game else hook.strip())

    variants: list[dict[str, Any]] = []
    for idx, (style, text) in enumerate(raw_variants, 1):
        # Strip any Brand Kit banned phrases
        candidate = " ".join(text.split())
        for phrase in banned:
            candidate = re.sub(re.escape(phrase), "", candidate, flags=re.IGNORECASE)
        candidate = " ".join(candidate.split())[:100]
        truncated = len(candidate) > max_mobile
        preview = (candidate[: max_mobile - 1].rstrip() + "…") if truncated else candidate
        variants.append({
            "id": f"V{idx}",
            "angle": style,
            "title": candidate,
            "char_count": len(candidate),
            "mobile_limit": max_mobile,
            "mobile_preview": preview,
            "truncates_on_mobile": truncated,
        })
    return variants


def build_auto_chapters(manifest: dict[str, Any], duration_sec: float | None = None) -> list[dict[str, Any]]:
    """Build YouTube chapter entries from Long-Form chapters, Top-5 timings, or clip structure."""
    if isinstance(manifest.get("chapters"), list) and manifest["chapters"]:
        return [
            {
                "timestamp": _fmt_ts(0.0 if idx == 0 else float(item.get("start_sec", 0.0))),
                "start_sec": 0.0 if idx == 0 else round(float(item.get("start_sec", 0.0)), 2),
                "title": str(item.get("title") or f"Chapter {idx + 1}")[:80],
            }
            for idx, item in enumerate(manifest["chapters"])
        ]
    if isinstance(manifest.get("numbered_point_timings"), list) and manifest["numbered_point_timings"]:
        out = [{"timestamp": "00:00", "start_sec": 0.0, "title": "Opening Hook"}]
        for item in manifest["numbered_point_timings"]:
            start = max(1.0, float(item.get("start_seconds", 0.0)))
            out.append({
                "timestamp": _fmt_ts(start),
                "start_sec": round(start, 2),
                "title": f"Point #{item.get('number')}",
            })
        return out
    dur = float(duration_sec or manifest.get("duration_seconds") or 45.0)
    if dur <= 20:
        return [{"timestamp": "00:00", "start_sec": 0.0, "title": "Opening Hook & Payoff"}]
    return [
        {"timestamp": "00:00", "start_sec": 0.0, "title": "0-3s Hook"},
        {"timestamp": _fmt_ts(min(4.0, dur * 0.15)), "start_sec": round(min(4.0, dur * 0.15), 1), "title": "Setup & Build"},
        {"timestamp": _fmt_ts(dur * 0.65), "start_sec": round(dur * 0.65, 1), "title": "Payoff & Takeaway"},
    ]


def build_community_poll(title: str, game: str = "", format_kind: str = "") -> dict[str, Any]:
    """Generate a ready-to-post YouTube Community Tab poll linked to the video."""
    subject = game or "this game"
    if format_kind in {"debate", "myth-vs-fact"}:
        question = f"Settling the debate on {subject}: Which side are you taking after watching '{title[:48]}'?"
        options = ["Side A — 100% agree", "Side B — Hard disagree", "Somewhere in between", "Make a Part 2 deep dive!"]
    else:
        question = f"Just dropped '{title[:48]}' — what should we break down next for {subject}?"
        options = [
            f"Hidden {subject} secrets & lore",
            f"Best {subject} builds / tactics",
            f"Hardest boss / clutch moments",
            "Switch to a new trending game (comment below)",
        ]
    return {"question": question, "options": options}


def build_pinned_comments(title: str, game: str = "", format_kind: str = "") -> list[dict[str, str]]:
    """Generate high-engagement pinned comment drafts designed to trigger replies."""
    subject = game or "this moment"
    comments = [
        {
            "style": "Debate Trigger",
            "text": f"Hot take time — did you already know this about {subject}, or did it catch you off guard? Drop a YES or NO below.",
        },
        {
            "style": "Next-Video Request",
            "text": f"What detail or boss in {subject} should I test next? Top-liked comment gets featured in the next Reply Short!",
        },
        {
            "style": "Timestamp / Score",
            "text": f"Rate '{title[:40]}' from 1 to 10 — and tell me what you would have done differently!",
        },
    ]
    if format_kind == "flywheel-short":
        comments.insert(0, {
            "style": "Long-Form Bridge",
            "text": "Want the full breakdown with all chapters & stats? Tap the Related Video link right above the title!",
        })
    return comments


def build_growth_pack(
    manifest: dict[str, Any],
    *,
    video_name: str = "",
    duration_sec: float | None = None,
    kit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the complete Growth Pack: 5 Title Variants, Chapters, Pinned Comments, Community Poll, SEO Desc."""
    clip = manifest.get("clip") or {}
    title = str(clip.get("raw_title") or manifest.get("title") or Path(video_name or "video").stem)
    game = str(manifest.get("game") or "").strip()
    hook = str(manifest.get("hook") or clip.get("hook_banner_text") or "").strip()
    fmt = str(manifest.get("format") or ("highlight" if clip else "video"))
    is_short = fmt != "longform-16x9"

    variants = build_title_variants(title, game=game, hook=hook, is_short=is_short, kit=kit)
    chapters = build_auto_chapters(manifest, duration_sec=duration_sec)
    chapters_text = "\n".join(f"{c['timestamp']} {c['title']}" for c in chapters)
    pinned = build_pinned_comments(title, game=game, format_kind=fmt)
    poll = build_community_poll(title, game=game, format_kind=fmt)

    tags = list(manifest.get("tags") or clip.get("niche_tags") or [])
    if game and game.casefold() not in {t.casefold() for t in tags}:
        tags.insert(0, game)
    if is_short and "shorts" not in {t.casefold() for t in tags}:
        tags.append("shorts")
    hashtags = " ".join(f"#{re.sub(r'[^A-Za-z0-9]+', '', t)}" for t in tags[:4] if re.sub(r"[^A-Za-z0-9]+", "", t))

    desc_parts = [str(manifest.get("seo_description") or f"{title} — {game or 'Gaming'} breakdown.").strip()]
    if manifest.get("related_video_cta"):
        desc_parts.append(str(manifest["related_video_cta"]))
    if not is_short and chapters_text:
        desc_parts.append("Chapters:\n" + chapters_text)
    if hashtags:
        desc_parts.append(hashtags)
    seo_description = "\n\n".join(part for part in desc_parts if part)

    return {
        "title": title,
        "game": game,
        "format": fmt,
        "is_short": is_short,
        "title_variants": variants,
        "chapters": chapters,
        "chapters_text": chapters_text,
        "pinned_comments": pinned,
        "community_poll": poll,
        "tags": tags[:12],
        "seo_description": seo_description,
    }
