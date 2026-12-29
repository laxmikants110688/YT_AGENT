"""Item #9: Advertiser-Friendly & Copyright Pre-Flight Guardrail before YouTube upload."""

from __future__ import annotations

import re
from typing import Any

import brand_kit


# Deterministic demonetization / yellow-icon trigger categories (non-exhaustive pre-flight screen)
_SENSITIVE_PATTERNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "profanity": (
        "warn",
        (r"\bfuck\w*\b", r"\bshit\w*\b", r"\bbitch\w*\b", r"\basshole\b", r"\bmotherfuck\w*\b", r"\bcunt\b"),
    ),
    "graphic_or_self_harm": (
        "block",
        (r"\bsuicide\b", r"\bself[- ]harm\b", r"\bkill yourself\b", r"\bterroris\w*\b"),
    ),
    "adult_or_hate": (
        "block",
        (r"\bporn\w*\b", r"\bnsfw\b", r"\bslur\b"),
    ),
    "misleading_clickbait": (
        "warn",
        (r"\b100% confirmed leak\b", r"\bfree v-?bucks\b", r"\bguaranteed giveaway\b"),
    ),
}


def inspect_preflight(
    manifest: dict[str, Any],
    *,
    title: str = "",
    description: str = "",
    kit: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run advertiser-friendly, copyright attribution, claim-citation, and Brand Kit checks."""
    theme = brand_kit.validate_brand_kit(kit)
    clip = manifest.get("clip") or {}
    evidence = manifest.get("selection_evidence") or {}
    resolved_title = title or str(clip.get("raw_title") or manifest.get("title") or "")
    resolved_desc = description or str(manifest.get("seo_description") or "")
    narration = str(manifest.get("narration") or "")
    transcript = str(evidence.get("transcript") or "")
    combined_text = "\n".join(part for part in (resolved_title, resolved_desc, narration, transcript) if part)

    findings: list[dict[str, Any]] = []
    severity_rank = {"pass": 0, "warn": 1, "block": 2}
    overall = "pass"

    def add_finding(level: str, category: str, message: str, matches: list[str] | None = None) -> None:
        nonlocal overall
        if severity_rank[level] > severity_rank[overall]:
            overall = level
        findings.append({
            "severity": level,
            "category": category,
            "message": message,
            "matches": matches or [],
        })

    # 1. Advertiser-friendly language scan
    for category, (level, patterns) in _SENSITIVE_PATTERNS.items():
        hits: list[str] = []
        for pattern in patterns:
            for m in re.finditer(pattern, combined_text, flags=re.IGNORECASE):
                word = m.group(0)
                if word.casefold() not in {h.casefold() for h in hits}:
                    hits.append(word)
        if hits:
            add_finding(
                level,
                f"advertiser_{category}",
                f"Detected {category.replace('_', ' ')} term(s) that may trigger limited ads or review.",
                hits[:8],
            )

    # 2. Brand Kit banned phrases check
    banned_hits = [
        phrase
        for phrase in theme.get("banned_phrases", [])
        if phrase and phrase.casefold() in combined_text.casefold()
    ]
    if banned_hits:
        add_finding(
            "warn",
            "brand_kit_banned_phrase",
            "Text contains phrase(s) listed in your Channel Brand Kit banned list.",
            banned_hits[:8],
        )

    # 3. Music & copyright attribution check
    music_used = bool(manifest.get("music_used"))
    license_note = str(manifest.get("music_license_note") or theme.get("music_license_note") or "").strip()
    if music_used and not license_note:
        add_finding(
            "warn",
            "copyright_music",
            "Background music was mixed in, but no license/rights note is recorded in Brand Kit.",
        )

    # 4. Source citation & claim check for scripted formats
    fmt = str(manifest.get("format") or "")
    scripted_formats = {"did-you-know", "top-5", "latest-news", "lore", "longform-16x9", "debate", "myth-vs-fact"}
    if fmt in scripted_formats:
        sources = manifest.get("sources") or []
        if not sources:
            add_finding(
                "warn",
                "unverified_claims",
                "Scripted video has no saved source citations; verify factual claims manually before publishing.",
            )

    # 5. Title & packaging sanity
    if not resolved_title.strip():
        add_finding("warn", "packaging", "Video title is empty.")
    elif len(resolved_title.strip()) > 100:
        add_finding("block", "packaging", "Title exceeds YouTube's 100-character limit.")

    checks_passed = [
        "Advertiser-friendly text scan" if not any(f["category"].startswith("advertiser_") for f in findings) else None,
        "Brand Kit compliance" if not banned_hits else None,
        "Music attribution recorded" if (not music_used or bool(license_note)) else None,
        "Source citations attached" if (fmt not in scripted_formats or bool(manifest.get("sources"))) else None,
        "YouTube title length valid" if 1 <= len(resolved_title.strip()) <= 100 else None,
    ]

    return {
        "status": overall,
        "ready_to_publish": overall != "block",
        "findings": findings,
        "passed_checks": [c for c in checks_passed if c],
        "music_used": music_used,
        "music_license_note": license_note if music_used else "",
        "scanned_characters": len(combined_text),
        "caveat": (
            "Automated pre-flight screening catches common text, citation, and rights gaps, "
            "but does not replace YouTube Content ID or manual editorial review."
        ),
    }
