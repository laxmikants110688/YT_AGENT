"""Isolated SQLite service for packaging A/B experiments."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3
from typing import Any, Iterable, Mapping
import uuid


CONTRACT_VERSION = "1.0"
DEFAULT_METRICS = (
    "impressions",
    "views",
    "likes",
    "comments",
    "shares",
    "watch_time_seconds",
    "average_view_duration_seconds",
    "average_view_percentage",
)


class PackagingExperimentError(ValueError):
    """Invalid experiment service input."""


def _required_text(value: Any, field: str, maximum: int = 500) -> str:
    if not isinstance(value, str):
        raise PackagingExperimentError(f"{field} must be a string")
    result = " ".join(value.split())
    if not result or len(result) > maximum:
        raise PackagingExperimentError(f"{field} must contain 1 to {maximum} characters")
    return result


def _timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise PackagingExperimentError(f"{field} must be an RFC 3339 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise PackagingExperimentError(f"{field} must be an RFC 3339 string") from exc
    if parsed.tzinfo is None:
        raise PackagingExperimentError(f"{field} must include a timezone")
    return parsed.isoformat()


def _finite_nonnegative(value: Any, field: str) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PackagingExperimentError(f"{field} must be a finite non-negative number or null")
    if not math.isfinite(value) or value < 0:
        raise PackagingExperimentError(f"{field} must be a finite non-negative number or null")
    return value


def ensure_schema(connection: sqlite3.Connection) -> None:
    """Add experiment tables without changing any existing dashboard table."""
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS packaging_experiments (
            experiment_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            video_id TEXT NOT NULL,
            hypothesis TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'planned'
                CHECK (status IN ('planned', 'running', 'completed', 'archived')),
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS packaging_variants (
            variant_id TEXT PRIMARY KEY,
            experiment_id TEXT NOT NULL
                REFERENCES packaging_experiments(experiment_id),
            label TEXT NOT NULL,
            title TEXT NOT NULL,
            thumbnail_ref TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (experiment_id, label),
            UNIQUE (experiment_id, variant_id)
        );
        CREATE INDEX IF NOT EXISTS packaging_variants_experiment
            ON packaging_variants(experiment_id);
        CREATE TABLE IF NOT EXISTS packaging_metric_snapshots (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            experiment_id TEXT NOT NULL,
            variant_id TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            source TEXT NOT NULL,
            impressions REAL,
            views REAL,
            likes REAL,
            comments REAL,
            shares REAL,
            watch_time_seconds REAL,
            average_view_duration_seconds REAL,
            average_view_percentage REAL,
            payload TEXT NOT NULL,
            FOREIGN KEY (experiment_id, variant_id)
                REFERENCES packaging_variants(experiment_id, variant_id)
        );
        CREATE INDEX IF NOT EXISTS packaging_metric_snapshots_variant_time
            ON packaging_metric_snapshots(experiment_id, variant_id, captured_at, snapshot_id);
        CREATE TRIGGER IF NOT EXISTS packaging_metric_snapshots_no_update
            BEFORE UPDATE ON packaging_metric_snapshots BEGIN
            SELECT RAISE(ABORT, 'packaging metric snapshots are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS packaging_metric_snapshots_no_delete
            BEFORE DELETE ON packaging_metric_snapshots BEGIN
            SELECT RAISE(ABORT, 'packaging metric snapshots are append-only');
        END;
        """
    )


class PackagingExperimentStore:
    """Synchronous JSON-boundary service backed by an independent SQLite file or shared DB."""

    def __init__(self, database: str | Path):
        self.database = Path(database)

    def _connect(self) -> sqlite3.Connection:
        self.database.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.database))
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        ensure_schema(connection)
        return connection

    def create_experiment(
        self,
        *,
        name: str,
        video_id: str,
        variants: Iterable[Mapping[str, Any]],
        hypothesis: str = "",
        created_at: str,
        experiment_id: str | None = None,
    ) -> dict[str, Any]:
        name = _required_text(name, "name", 200)
        video_id = _required_text(video_id, "video_id", 200)
        timestamp = _timestamp(created_at, "created_at")
        experiment_id = _required_text(experiment_id or uuid.uuid4().hex, "experiment_id", 200)
        if not isinstance(hypothesis, str) or len(hypothesis) > 2000:
            raise PackagingExperimentError("hypothesis must be a string of at most 2000 characters")

        prepared = []
        seen_ids, seen_labels = set(), set()
        for variant in variants:
            if not isinstance(variant, Mapping):
                raise PackagingExperimentError("each variant must be a JSON object")
            variant_id = _required_text(variant.get("variant_id") or uuid.uuid4().hex, "variant_id", 200)
            label = _required_text(variant.get("label"), "variant.label", 100)
            title = _required_text(variant.get("title"), "variant.title", 1000)
            thumbnail = variant.get("thumbnail_ref")
            if thumbnail is not None:
                thumbnail = _required_text(thumbnail, "variant.thumbnail_ref", 2000)
            if variant_id in seen_ids or label.casefold() in seen_labels:
                raise PackagingExperimentError("variant IDs and labels must be unique")
            seen_ids.add(variant_id)
            seen_labels.add(label.casefold())
            prepared.append((variant_id, label, title, thumbnail, timestamp))
        if len(prepared) < 2:
            raise PackagingExperimentError("an experiment requires at least two variants")

        with closing(self._connect()) as connection, connection:
            connection.execute(
                """
                INSERT INTO packaging_experiments
                (experiment_id, name, video_id, hypothesis, status, created_at)
                VALUES (?, ?, ?, ?, 'planned', ?)
                """,
                (experiment_id, name, video_id, hypothesis.strip(), timestamp),
            )
            connection.executemany(
                """
                INSERT INTO packaging_variants
                (variant_id, experiment_id, label, title, thumbnail_ref, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [(variant_id, experiment_id, label, title, thumbnail, variant_created)
                 for variant_id, label, title, thumbnail, variant_created in prepared],
            )
        return self.get_experiment(experiment_id)

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        experiment_id = _required_text(experiment_id, "experiment_id", 200)
        with closing(self._connect()) as connection:
            experiment = connection.execute(
                "SELECT * FROM packaging_experiments WHERE experiment_id = ?", (experiment_id,)
            ).fetchone()
            if experiment is None:
                raise KeyError(f"packaging experiment {experiment_id!r} was not found")
            variants = connection.execute(
                """
                SELECT variant_id, label, title, thumbnail_ref, created_at
                FROM packaging_variants WHERE experiment_id = ? ORDER BY label, variant_id
                """,
                (experiment_id,),
            ).fetchall()
        return {
            "contract_version": CONTRACT_VERSION,
            "experiment_id": experiment["experiment_id"],
            "name": experiment["name"],
            "video_id": experiment["video_id"],
            "hypothesis": experiment["hypothesis"],
            "status": experiment["status"],
            "created_at": experiment["created_at"],
            "variants": [dict(row) for row in variants],
        }

    def append_metric_snapshot(
        self,
        *,
        experiment_id: str,
        variant_id: str,
        captured_at: str,
        source: str,
        metrics: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        experiment_id = _required_text(experiment_id, "experiment_id", 200)
        variant_id = _required_text(variant_id, "variant_id", 200)
        captured_at = _timestamp(captured_at, "captured_at")
        source = _required_text(source, "source", 200)
        if metrics is None:
            metrics = {}
        if not isinstance(metrics, Mapping):
            raise PackagingExperimentError("metrics must be a JSON object")
        unknown = sorted(set(metrics) - set(DEFAULT_METRICS))
        if unknown:
            raise PackagingExperimentError(f"unknown metric fields: {', '.join(unknown)}")
        values = {
            key: _finite_nonnegative(metrics.get(key), key)
            for key in DEFAULT_METRICS
        }
        integer_fields = {"impressions", "views", "likes", "comments", "shares"}
        for field in integer_fields:
            value = values[field]
            if value is not None and not float(value).is_integer():
                raise PackagingExperimentError(f"{field} must be a whole number or null")
        payload = {
            "experiment_id": experiment_id,
            "variant_id": variant_id,
            "captured_at": captured_at,
            "source": source,
            "metrics": values,
        }
        with closing(self._connect()) as connection, connection:
            cursor = connection.execute(
                f"""
                INSERT INTO packaging_metric_snapshots
                (experiment_id, variant_id, captured_at, source, {", ".join(DEFAULT_METRICS)}, payload)
                VALUES (?, ?, ?, ?, {", ".join("?" for _ in DEFAULT_METRICS)}, ?)
                """,
                (
                    experiment_id, variant_id, captured_at, source,
                    *(values[key] for key in DEFAULT_METRICS),
                    json.dumps(payload, sort_keys=True, separators=(",", ":")),
                ),
            )
            snapshot_id = int(cursor.lastrowid)
        return {"contract_version": CONTRACT_VERSION, "snapshot_id": snapshot_id, **payload}

    def list_metric_snapshots(
        self, experiment_id: str, *, variant_id: str | None = None
    ) -> list[dict[str, Any]]:
        experiment_id = _required_text(experiment_id, "experiment_id", 200)
        if variant_id is not None:
            variant_id = _required_text(variant_id, "variant_id", 200)
        query = "SELECT snapshot_id, payload FROM packaging_metric_snapshots WHERE experiment_id = ?"
        params: list[Any] = [experiment_id]
        if variant_id is not None:
            query += " AND variant_id = ?"
            params.append(variant_id)
        query += " ORDER BY captured_at, snapshot_id"
        with closing(self._connect()) as connection:
            rows = connection.execute(query, params).fetchall()
        return [
            {"contract_version": CONTRACT_VERSION, "snapshot_id": row["snapshot_id"],
             **json.loads(row["payload"])}
            for row in rows
        ]
