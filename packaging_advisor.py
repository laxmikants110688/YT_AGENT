"""Deterministic packaging advice derived only from supplied analytics summaries."""

from __future__ import annotations

import math
from typing import Any, Mapping


CONTRACT_VERSION = "1.0"
MIN_TIMING_CLIPS = 5
MIN_TIMING_SOURCES = 3
DEFAULT_CAVEATS = (
    "Recommendations are descriptive: historical performance does not establish causation.",
    "Small, non-random samples may reflect game, content, audience, or seasonality effects.",
    "Validate packaging changes in controlled A/B tests before treating a suggestion as a rule.",
)


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _positive_int(value: Any) -> int | None:
    if type(value) is not int or value < 0:
        return None
    return value


def _text(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def _eligible_groups(summary: Mapping[str, Any], key: str, label_key: str) -> list[dict[str, Any]]:
    rows = summary.get(key, [])
    if not isinstance(rows, list):
        return []
    eligible = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        label = _text(row.get(label_key))
        metric = _finite_number(row.get("median_retention"))
        clips = _positive_int(row.get("clips"))
        sources = _positive_int(row.get("sources"))
        if not label or metric is None or clips is None or sources is None:
            continue
        if clips < MIN_TIMING_CLIPS or sources < MIN_TIMING_SOURCES:
            continue
        eligible.append({
            "label": label,
            "median_retention": metric,
            "clips": clips,
            "sources": sources,
        })
    return sorted(
        eligible,
        key=lambda item: (
            -item["median_retention"],
            -item["clips"],
            -item["sources"],
            item["label"].casefold(),
        ),
    )


def _timing_groups(summary: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = summary.get("publishing_summary", summary.get("publish_time_summary", []))
    if not isinstance(rows, list):
        return []
    eligible = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        day = _text(row.get("day_of_week"))
        hour = _positive_int(row.get("hour_utc"))
        clips = _positive_int(row.get("clips"))
        sources = _positive_int(row.get("sources"))
        retention = _finite_number(row.get("median_retention"))
        views = _finite_number(row.get("median_views"))
        if (
            not day
            or hour is None
            or hour > 23
            or clips is None
            or sources is None
            or retention is None
            or clips < MIN_TIMING_CLIPS
            or sources < MIN_TIMING_SOURCES
        ):
            continue
        eligible.append({
            "day_of_week": day,
            "hour_utc": hour,
            "median_retention": retention,
            "median_views": views,
            "clips": clips,
            "sources": sources,
        })
    return sorted(
        eligible,
        key=lambda item: (
            -item["median_retention"],
            -(item["median_views"] if item["median_views"] is not None else -1.0),
            item["day_of_week"].casefold(),
            item["hour_utc"],
        ),
    )


def build_packaging_advice(
    analytics_summary: Mapping[str, Any] | None,
    *,
    video_title: str | None = None,
    game: str | None = None,
    max_pinned_comments: int = 3,
    max_time_suggestions: int = 3,
) -> dict[str, Any]:
    """Return stable JSON-ready advice without making network or database calls."""
    if analytics_summary is None:
        summary: Mapping[str, Any] = {}
    elif isinstance(analytics_summary, Mapping):
        summary = analytics_summary
    else:
        raise ValueError("analytics_summary must be a JSON object or null")
    if type(max_pinned_comments) is not int or not 0 <= max_pinned_comments <= 10:
        raise ValueError("max_pinned_comments must be from 0 to 10")
    if type(max_time_suggestions) is not int or not 0 <= max_time_suggestions <= 10:
        raise ValueError("max_time_suggestions must be from 0 to 10")

    title = _text(video_title)
    game_name = _text(game)
    structures = _eligible_groups(summary, "structure_summary", "structure")
    games = _eligible_groups(summary, "game_summary", "game")
    caveats = list(DEFAULT_CAVEATS)

    drafts = []
    if title:
        drafts.append({
            "id": "title-question",
            "text": f"What surprised you most about “{title}”?",
            "kind": "discussion",
            "basis": "Uses the supplied video title and no performance claim.",
        })
    if game_name:
        drafts.append({
            "id": "game-question",
            "text": f"What is your favorite moment in {game_name}?",
            "kind": "discussion",
            "basis": "Uses the supplied game label and no performance claim.",
        })
    if structures:
        drafts.append({
            "id": "structure-prompt",
            "text": "What would you like to see broken down next?",
            "kind": "repeat-viewer-feedback",
            "basis": (
                f"{structures[0]['label']} has the highest eligible descriptive median "
                f"retention ({structures[0]['median_retention']:.1f}%) in the summary."
            ),
        })
    elif not drafts:
        drafts.append({
            "id": "neutral-question",
            "text": "Which moment should I break down next?",
            "kind": "discussion",
            "basis": "No eligible structure cohort was available; this is a neutral draft.",
        })
    elif not games and len(drafts) < max_pinned_comments:
        drafts.append({
            "id": "neutral-question",
            "text": "Which detail did I miss?",
            "kind": "discussion",
            "basis": "No eligible game cohort was available; this is a neutral draft.",
        })

    if games and len(drafts) < max_pinned_comments and max_pinned_comments:
        strongest = games[0]
        drafts.append({
            "id": "game-cohort-feedback",
            "text": "Want more videos with this format? Tell me what to cover next.",
            "kind": "audience-feedback",
            "basis": (
                f"{strongest['label']} has an eligible descriptive median retention "
                f"of {strongest['median_retention']:.1f}% across {strongest['clips']} clips."
            ),
        })

    timing = _timing_groups(summary)
    best_times = [
        {
            "rank": rank,
            "day_of_week": row["day_of_week"],
            "hour_utc": row["hour_utc"],
            "label": f"{row['day_of_week']} {row['hour_utc']:02d}:00 UTC",
            "basis": (
                f"{row['clips']} clips from {row['sources']} sources; "
                f"{row['median_retention']:.1f}% median retention"
                + (
                    f" and {row['median_views']:g} median views"
                    if row["median_views"] is not None
                    else ""
                )
                + "."
            ),
        }
        for rank, row in enumerate(timing[:max_time_suggestions], 1)
    ]
    if not best_times:
        caveats.append(
            "No best publish time is estimated because the supplied summary has no eligible "
            "publishing_summary or publish_time_summary cohorts with publish day/hour, clips, "
            "sources, and median_retention."
        )

    return {
        "contract_version": CONTRACT_VERSION,
        "method": "deterministic-template-ranking",
        "pinned_comment_drafts": drafts[:max_pinned_comments],
        "best_time_suggestions": best_times,
        "evidence": {
            "eligible_structure_cohorts": len(structures),
            "eligible_game_cohorts": len(games),
            "eligible_publishing_cohorts": len(timing),
        },
        "caveats": caveats,
    }


advise = build_packaging_advice
