"""Create timestamped gameplay event labels and measure scan proposals."""

import argparse
import hashlib
import json
import math
import sys
import uuid
from pathlib import Path

EVENT_TYPES = ("clutch", "rescue", "boss", "failure")


def source_hash(source):
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_interval(item, duration):
    if not isinstance(item, dict) or item.get("type") not in EVENT_TYPES:
        raise ValueError("Each event requires a supported type.")
    start, end = item.get("start_sec"), item.get("end_sec")
    if (isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, (int, float))
            or not isinstance(end, (int, float)) or not math.isfinite(start) or not math.isfinite(end)
            or not 0 <= start < end <= duration):
        raise ValueError("Event timestamps must be finite, ordered, and within the video.")


def _validate(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Expected a version 1 event annotation file.")
    duration, digest = data.get("duration_sec"), data.get("source_sha256")
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or duration <= 0):
        raise ValueError("Annotation duration must be positive and finite.")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Annotation source hash is invalid.")
    if type(data.get("annotations_complete")) is not bool or not isinstance(data.get("events"), list):
        raise ValueError("Invalid annotation state.")
    for event in data["events"]:
        _validate_interval(event, duration)


def _write(path, data, create=False):
    text = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if create:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)
        return
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temp.write_text(text, encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def evaluate(annotation, scan):
    _validate(annotation)
    if not annotation["annotations_complete"]:
        raise ValueError("Review the entire video and mark annotations complete first.")
    if (not isinstance(scan, dict) or scan.get("version") != 1
            or scan.get("source_sha256") != annotation["source_sha256"]
            or scan.get("duration_sec") != annotation["duration_sec"]
            or not isinstance(scan.get("events"), list)):
        raise ValueError("Scan and annotation must describe the same source and duration.")
    predictions = scan["events"]
    for event in predictions:
        _validate_interval(event, annotation["duration_sec"])
    truth = annotation["events"]
    pairs = [[] for _ in predictions]
    for i, predicted in enumerate(predictions):
        for j, actual in enumerate(truth):
            if predicted["type"] != actual["type"]:
                continue
            overlap = max(0, min(predicted["end_sec"], actual["end_sec"])
                          - max(predicted["start_sec"], actual["start_sec"]))
            union = max(predicted["end_sec"], actual["end_sec"]) - min(predicted["start_sec"], actual["start_sec"])
            if overlap / union >= 0.1:
                pairs[i].append((overlap / union, j))
    assigned = {}

    def match(i, seen):
        for _, j in sorted(pairs[i], reverse=True):
            if j in seen:
                continue
            seen.add(j)
            if j not in assigned or match(assigned[j], seen):
                assigned[j] = i
                return True
        return False

    matched = sum(match(i, set()) for i in range(len(predictions)))
    return {
        "annotated_events": len(truth), "predicted_events": len(predictions), "matched_events": matched,
        "false_positives": len(predictions) - matched, "missed_events": len(truth) - matched,
        "precision": round(matched / len(predictions), 4) if predictions else None,
        "recall": round(matched / len(truth), 4) if truth else None,
        "matching": "One-to-one, same event type and temporal intersection-over-union >= 0.1.",
        "limitations": "Descriptive for this reviewed source only; not proof of reliable recognition or editing quality.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create", help="Create an annotation file for a local video")
    create.add_argument("source", type=Path)
    create.add_argument("annotations", type=Path)
    add = sub.add_parser("add", help="Add one manually observed event")
    add.add_argument("annotations", type=Path)
    add.add_argument("--type", choices=EVENT_TYPES, required=True)
    add.add_argument("--start", type=float, required=True)
    add.add_argument("--end", type=float, required=True)
    finish = sub.add_parser("finish", help="Mark a fully reviewed source complete")
    finish.add_argument("annotations", type=Path)
    finish.add_argument("--reviewed-entire-video", action="store_true", required=True)
    compare = sub.add_parser("evaluate", help="Compare labels with a saved Studio scan")
    compare.add_argument("annotations", type=Path)
    compare.add_argument("scan", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "create":
            import shorts_agent
            source = args.source.resolve(strict=True)
            if not source.is_file():
                raise ValueError("Source must be a video file.")
            data = {"version": 1, "source": str(source), "source_sha256": source_hash(source),
                    "duration_sec": shorts_agent.get_video_duration(source),
                    "annotations_complete": False, "events": []}
            _validate(data)
            _write(args.annotations, data, create=True)
            print(f"Created {args.annotations}")
        else:
            data = json.loads(args.annotations.read_text(encoding="utf-8"))
            _validate(data)
            if args.action == "evaluate":
                print(json.dumps(evaluate(data, json.loads(args.scan.read_text(encoding="utf-8"))), indent=2))
            else:
                if data["annotations_complete"]:
                    raise ValueError("This annotation is complete; create a new file to revise it.")
                if args.action == "add":
                    event = {"type": args.type, "start_sec": args.start, "end_sec": args.end}
                    _validate_interval(event, data["duration_sec"])
                    data["events"].append(event)
                else:
                    data["annotations_complete"] = True
                _write(args.annotations, data)
                print(f"Updated {args.annotations}")
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Annotation error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
