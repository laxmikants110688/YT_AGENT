"""Opt-in experiment: evaluate clip features against first-week YouTube retention."""
from __future__ import annotations

import argparse
from contextlib import closing, contextmanager
import json
import math
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np

import feedback_learning
import shorts_agent
import web_app
from googleapiclient.errors import HttpError


MODEL_PATH = web_app.WEB_DIR / "analytics_poc.json"
MIN_VIEWS = 50
MIN_CLIPS = 20
MIN_SOURCES = 10
MIN_BALANCED_ACCURACY = 0.6


@contextmanager
def collector_lock():
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with MODEL_PATH.with_suffix(".lock").open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another analytics collection is already running. Stop it before trying again.") from exc
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def load_uploads(database: Path, today) -> tuple[list[dict], dict]:
    if not database.is_file():
        raise RuntimeError(f"Dashboard database not found: {database}")
    with closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT video, detail, updated FROM uploads WHERE state='uploaded'"
        ).fetchall()
    skipped = {"missing_video_or_context": 0, "invalid_upload": 0, "too_recent": 0}
    uploads = []
    seen = set()
    for identifier, detail, updated in rows:
        parsed = urlsplit(detail.split(" ", 1)[0])
        parts = parsed.path.strip("/").split("/")
        if parsed.hostname not in {"youtube.com", "www.youtube.com"} or len(parts) != 2 or parts[0] != "shorts" or not re.fullmatch(r"[A-Za-z0-9_-]{11}", parts[1]):
            skipped["invalid_upload"] += 1
            continue
        try:
            uploaded = datetime.fromisoformat(updated).date()
        except (TypeError, ValueError):
            skipped["invalid_upload"] += 1
            continue
        if uploaded + timedelta(days=9) > today:
            skipped["too_recent"] += 1
            continue
        try:
            path = web_app.video_path(identifier, allow_cleaned=True)
            manifest = web_app.read_manifest(path)
        except (ValueError, RuntimeError):
            skipped["missing_video_or_context"] += 1
            continue
        candidate = feedback_learning._candidate({"metadata": manifest})
        source = manifest.get("source_file")
        if not candidate or not isinstance(source, str) or not source.strip():
            skipped["missing_video_or_context"] += 1
            continue
        if parts[1] in seen:
            raise RuntimeError("The dashboard contains duplicate YouTube video IDs; resolve them before training.")
        seen.add(parts[1])
        structure = manifest.get("story_structure")
        if not isinstance(structure, str) or structure not in shorts_agent.STRUCTURES:
            structure = None
        game = manifest.get("game")
        if not isinstance(game, str) or not game.strip():
            game = None
        uploads.append({"youtube_id": parts[1], "uploaded": uploaded, "source": source.casefold(), "game": game,
                        "candidate": candidate, "story_structure": structure})
    return uploads, skipped


def collect_metrics(analytics, uploads: list[dict]) -> tuple[list[dict], int]:
    records, unavailable = [], 0
    for index, item in enumerate(uploads, 1):
        print(f"  Reading first-week analytics for clip {index}/{len(uploads)}...", flush=True)
        start = item["uploaded"]
        report = analytics.reports().query(
            ids="channel==MINE",
            startDate=start.isoformat(),
            endDate=(start + timedelta(days=6)).isoformat(),
            metrics="views,averageViewPercentage",
            filters=f"video=={item['youtube_id']}",
        ).execute()
        headers = [column["name"] for column in report.get("columnHeaders", [])]
        rows = report.get("rows", [])
        if not rows:
            unavailable += 1
            continue
        if len(rows) != 1 or len(rows[0]) != len(headers) or not {"views", "averageViewPercentage"} <= set(headers):
            raise RuntimeError("YouTube Analytics returned an unexpected report shape.")
        metrics = dict(zip(headers, rows[0]))
        views, retention = metrics["views"], metrics["averageViewPercentage"]
        if views is None or retention is None:
            unavailable += 1
            continue
        if (
            isinstance(views, bool) or not isinstance(views, (int, float))
            or not math.isfinite(views) or views < 0
            or isinstance(retention, bool) or not isinstance(retention, (int, float))
            or not math.isfinite(retention) or retention < 0
        ):
            raise RuntimeError("YouTube Analytics returned invalid retention metrics.")
        if views < MIN_VIEWS:
            unavailable += 1
            continue
        records.append({**item, "views": views, "retention": retention})
    return records, unavailable


def summarize_structures(records: list[dict]) -> list[dict]:
    groups = {}
    for item in records:
        structure = item.get("story_structure")
        if not isinstance(structure, str) or structure not in shorts_agent.STRUCTURES:
            continue
        groups.setdefault(structure, []).append(item)
    result = []
    for structure, items in sorted(groups.items()):
        sources = len({item["source"] for item in items})
        enough = len(items) >= 5 and sources >= 3
        result.append({"structure": structure, "clips": len(items), "sources": sources,
                       "median_retention": round(float(np.median([item["retention"] for item in items])), 1)
                       if enough else None})
    return result


def summarize_games(records: list[dict]) -> list[dict]:
    groups = {}
    for item in records:
        game = item.get("game")
        if isinstance(game, str) and game.strip():
            groups.setdefault(game.strip().casefold(), []).append(item)
    result = []
    for items in groups.values():
        sources = len({item["source"] for item in items})
        if len(items) >= 5 and sources >= 3:
            result.append({"game": items[0]["game"].strip(), "clips": len(items), "sources": sources,
                           "median_retention": round(float(np.median([item["retention"] for item in items])), 1)})
    return result


def build_coach_report(status: dict) -> list[str]:
    report = []
    if not isinstance(status, dict):
        return ["Analytics data is unavailable."]
    structures = status.get("structure_summary", [])
    eligible = [
        item for item in structures
        if isinstance(item, dict)
        and isinstance(item.get("median_retention"), (int, float))
    ]
    if eligible:
        best = max(eligible, key=lambda item: item["median_retention"])
        report.append(
            f"{best['structure']} has the strongest eligible median retention "
            f"at {best['median_retention']:.1f}% across {best['clips']} clips."
        )
    games = status.get("game_summary", [])
    eligible_games = [
        item for item in games
        if isinstance(item, dict)
        and isinstance(item.get("median_retention"), (int, float))
    ]
    if eligible_games:
        best_game = max(eligible_games, key=lambda item: item["median_retention"])
        report.append(
            f"{best_game['game']} is the strongest eligible game cohort at "
            f"{best_game['median_retention']:.1f}% median retention."
        )
    if status.get("usable"):
        report.append(
            "The validated local ranking model is active and will inform future "
            "candidate selection."
        )
    else:
        report.append(str(status.get("reason") or "More eligible analytics data is needed."))
    return report


def train(records: list[dict]) -> dict:
    sources = sorted({item["source"] for item in records})
    status = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "clips": len(records), "sources": len(sources), "usable": False,
        "target": "above-median first-week average view percentage",
    }
    if len(records) < MIN_CLIPS or len(sources) < MIN_SOURCES:
        status["reason"] = f"Needs at least {MIN_CLIPS} clips from {MIN_SOURCES} source videos with {MIN_VIEWS}+ first-week views each."
        return status

    x = np.array([feedback_learning.featurize(item["candidate"]) for item in records])
    retention = np.array([item["retention"] for item in records])
    groups = {source: i % 5 for i, source in enumerate(sources)}
    fold_scores = []
    for fold in range(5):
        test = np.array([groups[item["source"]] == fold for item in records])
        train_mask = ~test
        threshold = np.median(retention[train_mask])
        y_train = (retention[train_mask] > threshold).astype(float)
        y_test = (retention[test] > threshold).astype(float)
        if min(np.sum(y_train), np.sum(1 - y_train)) < 6 or len(np.unique(y_test)) < 2:
            status["reason"] = "Source-held-out folds need more varied retention data in both performance groups."
            return status
        mean, std = x[train_mask].mean(axis=0), x[train_mask].std(axis=0)
        std[std < 1e-6] = 1.0
        weights, bias = feedback_learning._fit((x[train_mask] - mean) / std, y_train)
        predictions = ((x[test] - mean) / std @ weights + bias) >= 0
        fold_scores.append(float((np.mean(predictions[y_test == 1]) + np.mean(~predictions[y_test == 0])) / 2))
    accuracy = float(np.mean(fold_scores))
    status["source_held_out_balanced_accuracy"] = round(accuracy, 3)
    if accuracy < MIN_BALANCED_ACCURACY:
        status["reason"] = f"Source-held-out balanced accuracy is below {MIN_BALANCED_ACCURACY}; no model was activated."
        return status
    threshold = float(np.median(retention))
    y = (retention > threshold).astype(float)
    if min(np.sum(y), np.sum(1 - y)) < 6:
        status["reason"] = "Not enough distinct retention outcomes to train."
        return status
    mean, std = x.mean(axis=0), x.std(axis=0)
    std[std < 1e-6] = 1.0
    weights, bias = feedback_learning._fit((x - mean) / std, y)
    status.update({"usable": True, "weights": weights.tolist(), "bias": float(bias),
                   "mean": mean.tolist(), "std": std.tolist(), "retention_median": threshold})
    return status


def run_once() -> dict:
    uploads, skipped = load_uploads(web_app.WEB_DIR / "dashboard.sqlite3", datetime.now(timezone.utc).date())
    print(f"Eligible uploaded highlights: {len(uploads)}. Skipped: {json.dumps(skipped)}", flush=True)
    if uploads:
        credentials = shorts_agent._get_youtube_credentials(interactive=False)
        analytics = shorts_agent.build("youtubeAnalytics", "v2", credentials=credentials, cache_discovery=False)
        records, unavailable = collect_metrics(analytics, uploads)
    else:
        records, unavailable = [], 0
    status = train(records)
    status["structure_summary"] = summarize_structures(records)
    status["game_summary"] = summarize_games(records)
    status["skipped"] = {**skipped, "missing_or_low_view_analytics": unavailable}
    status["coach_report"] = build_coach_report(status)
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    shorts_agent._atomic_write_text(MODEL_PATH, json.dumps(status, ensure_ascii=False, indent=2))
    database = web_app.WEB_DIR / "dashboard.sqlite3"
    if database.is_file():
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS analytics_snapshots (
                    id INTEGER PRIMARY KEY,
                    captured_at TEXT NOT NULL,
                    clips INTEGER NOT NULL,
                    sources INTEGER NOT NULL,
                    payload TEXT NOT NULL
                )
            """)
            db.execute(
                "INSERT INTO analytics_snapshots(captured_at,clips,sources,payload) "
                "VALUES(?,?,?,?)",
                (
                    status["updated_at"], status["clips"], status["sources"],
                    json.dumps(status, ensure_ascii=False),
                ),
            )
    return {key: value for key, value in status.items() if key not in {"weights", "bias", "mean", "std"}}


def main() -> int:
    parser = argparse.ArgumentParser(description="Opt-in YouTube Analytics clip-ranking experiment.")
    parser.add_argument("--interval-hours", type=float, help="Repeat collection in this process at this interval (minimum 6 hours).")
    args = parser.parse_args()
    if args.interval_hours is not None and (not math.isfinite(args.interval_hours) or args.interval_hours < 6):
        parser.error("--interval-hours must be at least 6.")
    try:
        while True:
            with collector_lock():
                print(json.dumps(run_once(), indent=2), flush=True)
            if args.interval_hours is None:
                return 0
            print(f"Next refresh in {args.interval_hours:g} hours. Press Ctrl+C to stop.", flush=True)
            time.sleep(args.interval_hours * 3600)
    except (RuntimeError, OSError, sqlite3.Error, HttpError) as exc:
        print(f"Analytics experiment failed: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nAnalytics experiment stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
