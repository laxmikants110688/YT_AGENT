"""Validate explicit Studio highlight-review approvals."""

import math


def example_for_clip(examples, clip_id, start_sec):
    exact = next((item for item in examples if isinstance(item, dict)
                  and item.get("review_clip_id") == clip_id), None)
    if exact is not None:
        return exact
    return next((item for item in examples if isinstance(item, dict)
                 and "review_clip_id" not in item and item.get("start_sec") == start_sec), None)


def validate_approval(data, selected, edits=None, variants=None):
    clips = data["plan"]["clips"]
    if (not isinstance(clips, list)
            or any(not isinstance(clip, dict) or type(clip.get("clip_id")) is not int for clip in clips)
            or len({clip["clip_id"] for clip in clips}) != len(clips)):
        raise ValueError("The review highlight IDs are invalid.")
    if not isinstance(selected, list) or not selected or any(type(value) is not int for value in selected):
        raise ValueError("Select at least one highlight, or cancel the job.")
    if len(set(selected)) != len(selected):
        raise ValueError("Duplicate highlight IDs are not allowed.")
    limit = data.get("max_clips", len(clips))
    if type(limit) is not int or not 1 <= limit <= 8:
        raise ValueError("The review clip limit is invalid.")
    if len(selected) > limit:
        raise ValueError(f"Select no more than {limit} highlights.")
    by_id = {clip["clip_id"]: clip for clip in clips}
    if not set(selected) <= set(by_id):
        raise ValueError("Selected highlights are not in this review.")
    intervals = []
    variant_keys = set()
    duration = data.get("source_duration")
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, (int, float))
                                 or not math.isfinite(duration) or duration <= 0):
        raise ValueError("The review source duration is invalid.")
    if edits is None:
        edits = data.get("approved_edits")
    edited = {}
    if edits is not None:
        if duration is None:
            raise ValueError("Editing requires the saved source duration; create a new review.")
        if (not isinstance(edits, list) or len(edits) != len(selected)
                or any(not isinstance(item, dict) or type(item.get("clip_id")) is not int for item in edits)):
            raise ValueError("Each selected highlight must have one edited interval.")
        edited = {item["clip_id"]: item for item in edits}
        if len(edited) != len(edits) or set(edited) != set(selected):
            raise ValueError("Edited intervals must match the selected highlights.")
    for identifier in selected:
        clip = edited.get(identifier, by_id[identifier])
        start, end = clip.get("start_sec"), clip.get("end_sec")
        if (isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or not math.isfinite(start) or not math.isfinite(end) or not 0 <= start < end
                or (duration is not None and end > duration)):
            raise ValueError("Review highlight timestamps are invalid.")
        if edits is not None and not 15 <= end - start <= 180:
            raise ValueError("Edited highlights must be between 15 and 180 seconds.")
        intervals.append((identifier, start, end))
    if variants is None:
        variants = data.get("approved_variants", [])
    if not isinstance(variants, list):
        raise ValueError("Highlight variants must be a list.")
    if len(selected) + len(variants) > limit:
        raise ValueError(f"Select no more than {limit} total highlights and variants.")
    if variants and duration is None:
        raise ValueError("Variants require the saved source duration; create a new review.")
    for variant in variants:
        if not isinstance(variant, dict) or type(variant.get("clip_id")) is not int:
            raise ValueError("Each variant must identify a selected highlight.")
        identifier = variant["clip_id"]
        if identifier not in selected:
            raise ValueError("Variants must belong to selected highlights.")
        start, end = variant.get("start_sec"), variant.get("end_sec")
        if (isinstance(start, bool) or isinstance(end, bool)
                or not isinstance(start, (int, float)) or not isinstance(end, (int, float))
                or not math.isfinite(start) or not math.isfinite(end)
                or not 0 <= start < end <= duration):
            raise ValueError("Variant timestamps are invalid.")
        if not 15 <= end - start <= 180:
            raise ValueError("Variants must be between 15 and 180 seconds.")
        mode = variant.get("mode", "trim")
        if mode not in ("trim", "result-first"):
            raise ValueError("Unknown alternate-cut mode.")
        split = variant.get("split_sec")
        if mode == "result-first":
            if (isinstance(split, bool) or not isinstance(split, (int, float))
                    or not math.isfinite(split) or not start + 2 <= split <= end - 2):
                raise ValueError("Choose a result-first split at least two seconds from each boundary.")
        elif split is not None:
            raise ValueError("A split is only supported for result-first cuts.")
        _, base_start, base_end = next(item for item in intervals if item[0] == identifier)
        overlap = max(0, min(end, base_end) - max(start, base_start))
        if overlap < 0.5 * min(end - start, base_end - base_start):
            raise ValueError("An alternate cut must substantially overlap its selected highlight.")
        if mode == "trim" and any(parent == identifier and start == other_start and end == other_end
               for parent, other_start, other_end in intervals):
            raise ValueError("Each variant must have different start or end times.")
        key = (identifier, start, end, mode, split)
        if key in variant_keys:
            raise ValueError("Duplicate alternate cuts are not allowed.")
        variant_keys.add(key)
        intervals.append((identifier, start, end))
    for index, (parent, start, end) in enumerate(intervals):
        if any(parent != other_parent and start < other_end and other_start < end
               for other_parent, other_start, other_end in intervals[index + 1:]):
            raise ValueError("Selected highlights overlap; choose non-overlapping windows.")
