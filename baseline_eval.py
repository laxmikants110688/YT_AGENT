"""Capture local analysis and evaluate candidate coverage against manually marked moments."""

import argparse
import contextlib
import hashlib
import json
import math
import sys
import tempfile
import time
from pathlib import Path

import shorts_agent


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capture(source: Path, destination: Path) -> None:
    source = source.resolve(strict=True)
    if not source.is_file():
        raise ValueError(f"Source is not a file: {source}")
    if destination.exists():
        raise FileExistsError(f"Snapshot already exists: {destination}")
    started = time.monotonic()
    with contextlib.redirect_stdout(sys.stderr), tempfile.TemporaryDirectory() as directory:
        duration = shorts_agent.get_video_duration(source)
        has_audio = shorts_agent._video_has_audio(source)
        peaks = shorts_agent.analyze_audio_energy_spikes(source) if has_audio else []
        original_output = shorts_agent.OUTPUT_DIR
        try:
            shorts_agent.OUTPUT_DIR = Path(directory)
            words = shorts_agent.transcribe_video_words(source) if has_audio else []
        finally:
            shorts_agent.OUTPUT_DIR = original_output
    snapshot = {
        "schema_version": 1,
        "source": str(source),
        "source_sha256": _sha256(source),
        "duration_sec": duration,
        "transcription_model": shorts_agent.WHISPER_MODEL_NAME if has_audio else None,
        "analysis_seconds": round(time.monotonic() - started, 3),
        "words": words,
        "audio_peaks": peaks,
        "annotations_complete": False,
        "highlights": [],
    }
    with destination.open("x", encoding="utf-8") as stream:
        json.dump(snapshot, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def _number(value, description: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{description} must be a finite number.")
    return float(value)


def evaluate(snapshot: dict, max_clips: int = 3, clip_duration: int | None = None) -> dict:
    if not isinstance(snapshot, dict) or snapshot.get("schema_version") != 1:
        raise ValueError("Expected a version 1 baseline snapshot.")
    if snapshot.get("annotations_complete") is not True:
        raise ValueError("Mark annotations_complete true only after reviewing the entire source.")
    if type(max_clips) is not int or not 1 <= max_clips <= 8:
        raise ValueError("max_clips must be between 1 and 8.")
    duration = _number(snapshot.get("duration_sec"), "duration_sec")
    if duration <= 0:
        raise ValueError("duration_sec must be positive.")
    words = snapshot.get("words")
    peaks = snapshot.get("audio_peaks")
    highlights = snapshot.get("highlights")
    if not all(isinstance(value, list) for value in (words, peaks, highlights)):
        raise ValueError("words, audio_peaks, and highlights must be lists.")
    for word in words:
        if not isinstance(word, dict) or not isinstance(word.get("word"), str):
            raise ValueError("Each word must contain text and valid timestamps.")
        start = _number(word.get("start"), "word start")
        end = _number(word.get("end"), "word end")
        if start < 0 or end < start or end > duration + 0.25:
            raise ValueError("Word timestamps are outside the source.")
    for peak in peaks:
        if not isinstance(peak, dict):
            raise ValueError("Each audio peak must be an object.")
        second = _number(peak.get("second"), "audio peak second")
        _number(peak.get("intensity_z"), "audio peak intensity_z")
        if not 0 <= second <= duration:
            raise ValueError("Audio peak is outside the source.")
    intervals = []
    for highlight in highlights:
        if not isinstance(highlight, dict):
            raise ValueError("Each highlight must be an object.")
        start = _number(highlight.get("start_sec"), "highlight start_sec")
        end = _number(highlight.get("end_sec"), "highlight end_sec")
        if not 0 <= start < end <= duration:
            raise ValueError("Highlight timestamps must be ordered and within the source.")
        intervals.append((start, end))
    candidates = shorts_agent._build_candidate_windows(
        duration, words, peaks, min(8, max(4, max_clips * 3)), clip_duration,
    )
    enhanced = shorts_agent._expand_highlight_candidates(
        candidates, duration, words, peaks, clip_duration, max(8, max_clips * 6),
    ) if words or peaks else candidates

    def measure(proposals):
        results = []
        for start, end in intervals:
            coverage = max(
                (max(0.0, min(end, item["end_sec"]) - max(start, item["start_sec"])) / (end - start)
                 for item in proposals),
                default=0.0,
            )
            results.append({"start_sec": start, "end_sec": end, "best_coverage": coverage,
                            "covered": coverage >= 0.5})
        return results

    results = measure(candidates)
    enhanced_results = measure(enhanced)
    covered = sum(item["covered"] for item in results)
    enhanced_covered = sum(item["covered"] for item in enhanced_results)
    return {
        "source": snapshot.get("source"),
        "source_sha256": snapshot.get("source_sha256"),
        "max_clips": max_clips,
        "clip_duration": clip_duration,
        "candidate_count": len(candidates),
        "marked_moments": len(results),
        "covered_moments": covered,
        "candidate_recall": round(covered / len(results), 4) if results else None,
        "moments": results,
        "candidates": candidates,
        "expanded_candidate_count": len(enhanced),
        "expanded_covered_moments": enhanced_covered,
        "expanded_candidate_recall": round(enhanced_covered / len(results), 4) if results else None,
        "expanded_moments": enhanced_results,
        "expanded_candidates": enhanced,
        "limitations": (
            "Coverage means one proposed candidate contains at least half the marked interval. "
            "This measures candidate proposals before region filtering, not model selections, editing quality, or virality."
        ),
    }


def evaluate_review(snapshot: dict, review: dict) -> dict:
    if not isinstance(review, dict) or review.get("version") != 1:
        raise ValueError("Expected a version 1 highlight review.")
    source = Path(review["source"]).resolve(strict=True)
    if _sha256(source) != snapshot.get("source_sha256"):
        raise ValueError("Review source does not match the annotated snapshot.")
    plan = review.get("plan")
    if not isinstance(plan, dict):
        raise ValueError("Review plan must be an object.")
    clips = plan.get("clips")
    if not isinstance(clips, list):
        raise ValueError("Review clips must be a list.")
    ids = [clip.get("clip_id") if isinstance(clip, dict) else None for clip in clips]
    if any(type(value) is not int for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Review clip IDs must be unique integers.")
    approved = review.get("approved_ids")
    if approved is not None:
        if (not isinstance(approved, list) or not approved
                or any(type(value) is not int for value in approved)
                or len(set(approved)) != len(approved) or not set(approved) <= set(ids)):
            raise ValueError("Review approval is invalid.")
        clips = [clip for clip in clips if clip["clip_id"] in approved]
        from review_validation import validate_approval

        validate_approval(review, approved)
        edits = {item["clip_id"]: item for item in review.get("approved_edits", [])}
        clips = [{**clip, **edits.get(clip["clip_id"], {})} for clip in clips]
        clips.extend(review.get("approved_variants", []))
    duration = _number(snapshot["duration_sec"], "duration_sec")
    selected = []
    for clip in clips:
        start = _number(clip.get("start_sec"), "clip start_sec")
        end = _number(clip.get("end_sec"), "clip end_sec")
        if not 0 <= start < end <= duration:
            raise ValueError("Review clip timestamps must be ordered and within the source.")
        selected.append((clip["clip_id"], start, end))
    marks = [(item["start_sec"], item["end_sec"]) for item in snapshot["highlights"]]
    covered = {
        index for index, (start, end) in enumerate(marks)
        if any(max(0.0, min(end, clip_end) - max(start, clip_start)) / (end - start) >= 0.5
               for _, clip_start, clip_end in selected)
    }
    matched_clips = sum(
        any(max(0.0, min(end, clip_end) - max(start, clip_start)) / (end - start) >= 0.5
            for start, end in marks)
        for _, clip_start, clip_end in selected
    )
    return {
        "stage": "approved" if approved is not None else "proposed",
        "selected_clips": len(selected), "marked_moments": len(marks),
        "covered_moments": len(covered),
        "selection_recall": round(len(covered) / len(marks), 4) if marks else None,
        "clips_matching_a_mark": matched_clips,
        "selection_match_rate": round(matched_clips / len(selected), 4) if selected else None,
        "limitations": "A match covers at least half of one annotated interval; this is not editing quality or audience performance.",
    }


def evaluate_batch(snapshots: list[dict], max_clips: int = 3, clip_duration: int | None = None) -> dict:
    if not snapshots:
        raise ValueError("Provide at least one annotated snapshot.")
    reports = []
    seen = set()
    for snapshot in snapshots:
        source_hash = snapshot.get("source_sha256") if isinstance(snapshot, dict) else None
        if (not isinstance(source_hash, str) or len(source_hash) != 64
                or any(char not in "0123456789abcdef" for char in source_hash)):
            raise ValueError("Each snapshot must contain a valid lowercase SHA-256 source hash.")
        if source_hash in seen:
            raise ValueError("Duplicate source hashes are not allowed in a batch.")
        seen.add(source_hash)
        reports.append(evaluate(snapshot, max_clips, clip_duration))
    marked = sum(report["marked_moments"] for report in reports)
    covered = sum(report["covered_moments"] for report in reports)
    expanded = sum(report["expanded_covered_moments"] for report in reports)
    with_marks = [report for report in reports if report["marked_moments"]]
    return {
        "sources": len(reports),
        "sources_with_no_marked_moments": len(reports) - len(with_marks),
        "marked_moments": marked,
        "candidate_recall_pooled": round(covered / marked, 4) if marked else None,
        "expanded_candidate_recall_pooled": round(expanded / marked, 4) if marked else None,
        "candidate_recall_mean_per_source": round(
            sum(report["covered_moments"] / report["marked_moments"] for report in with_marks)
            / len(with_marks), 4) if with_marks else None,
        "reports": reports,
        "limitations": (
            "Descriptive candidate overlap only; this does not verify event detection, final edits, "
            "negative-source false positives, representativeness or audience performance."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    capture_parser = subcommands.add_parser("capture", help="Analyze a local video into a new snapshot")
    capture_parser.add_argument("source", type=Path)
    capture_parser.add_argument("snapshot", type=Path)
    evaluate_parser = subcommands.add_parser("evaluate", help="Evaluate a manually annotated snapshot")
    evaluate_parser.add_argument("snapshot", type=Path)
    evaluate_parser.add_argument("--max-clips", type=int, default=3)
    evaluate_parser.add_argument("--clip-duration", type=int)
    evaluate_parser.add_argument("--review-plan", type=Path,
                                 help="Compare a Studio highlight_review.json against these annotations")
    batch_parser = subcommands.add_parser("evaluate-batch", help="Summarize multiple independently annotated snapshots")
    batch_parser.add_argument("snapshots", type=Path, nargs="+")
    batch_parser.add_argument("--max-clips", type=int, default=3)
    batch_parser.add_argument("--clip-duration", type=int)
    args = parser.parse_args()
    try:
        if args.action == "capture":
            capture(args.source, args.snapshot)
            print(f"Snapshot created: {args.snapshot}")
        elif args.action == "evaluate":
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
            report = evaluate(snapshot, args.max_clips, args.clip_duration)
            if args.review_plan:
                review = json.loads(args.review_plan.read_text(encoding="utf-8"))
                report["selection"] = evaluate_review(snapshot, review)
            print(json.dumps(report,
                             indent=2, ensure_ascii=False, allow_nan=False))
        else:
            snapshots = [json.loads(path.read_text(encoding="utf-8")) for path in args.snapshots]
            print(json.dumps(evaluate_batch(snapshots, args.max_clips, args.clip_duration),
                             indent=2, ensure_ascii=False, allow_nan=False))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f"Baseline error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
