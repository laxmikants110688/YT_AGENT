"""Universal stage-level job checkpointing and resume support."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STAGE_ORDER: tuple[str, ...] = (
    "download",
    "analyze",
    "script_or_select",
    "audio",
    "render",
    "package",
)

STAGE_LABELS: dict[str, str] = {
    "download": "Download / source ingest",
    "analyze": "Audio, transcript & visual analysis",
    "script_or_select": "AI clip selection / script blueprint",
    "audio": "Voice narration & audio mastering",
    "render": "Video & caption rendering",
    "package": "Thumbnail, chapters & metadata packaging",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class JobCheckpoint:
    """Persist per-stage completion data inside a job directory."""

    def __init__(self, job_dir: Path, job_kind: str = ""):
        self.job_dir = Path(job_dir)
        self.path = self.job_dir / "checkpoint.json"
        self.job_kind = job_kind

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {
                "version": 1,
                "job_kind": self.job_kind,
                "updated_at": None,
                "stages": {},
                "last_completed_stage": None,
                "failed_stage": None,
                "last_error": "",
            }
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != 1:
                raise ValueError("Invalid checkpoint version")
            if not isinstance(data.get("stages"), dict):
                data["stages"] = {}
            return data
        except (OSError, ValueError):
            return {
                "version": 1,
                "job_kind": self.job_kind,
                "updated_at": None,
                "stages": {},
                "last_completed_stage": None,
                "failed_stage": None,
                "last_error": "",
            }

    def mark_completed(self, stage: str, artifacts: dict[str, Any] | None = None) -> dict[str, Any]:
        if stage not in STAGE_ORDER:
            raise ValueError(f"Unknown checkpoint stage: {stage}")
        data = self.load()
        if self.job_kind:
            data["job_kind"] = self.job_kind
        now = _utc_now()
        data["stages"][stage] = {
            "status": "completed",
            "completed_at": now,
            "artifacts": artifacts or {},
        }
        data["last_completed_stage"] = stage
        if data.get("failed_stage") == stage:
            data["failed_stage"] = None
            data["last_error"] = ""
        data["updated_at"] = now
        _atomic_write(self.path, data)
        return data

    def mark_failed(self, stage: str, error: str) -> dict[str, Any]:
        if stage not in STAGE_ORDER:
            raise ValueError(f"Unknown checkpoint stage: {stage}")
        data = self.load()
        if self.job_kind:
            data["job_kind"] = self.job_kind
        now = _utc_now()
        data["failed_stage"] = stage
        data["last_error"] = str(error)[:1000]
        data["updated_at"] = now
        _atomic_write(self.path, data)
        return data

    def is_completed(self, stage: str) -> bool:
        data = self.load()
        entry = data.get("stages", {}).get(stage)
        return isinstance(entry, dict) and entry.get("status") == "completed"

    def stage_artifacts(self, stage: str) -> dict[str, Any]:
        data = self.load()
        entry = data.get("stages", {}).get(stage)
        if isinstance(entry, dict) and isinstance(entry.get("artifacts"), dict):
            return entry["artifacts"]
        return {}

    def verify_files(self, stage: str, keys: tuple[str, ...]) -> bool:
        """Check that a completed stage's saved file artifacts still exist on disk."""
        if not self.is_completed(stage):
            return False
        artifacts = self.stage_artifacts(stage)
        for key in keys:
            raw = artifacts.get(key)
            if isinstance(raw, str):
                if not Path(raw).is_file():
                    return False
            elif isinstance(raw, list):
                if not raw or any(not isinstance(item, str) or not Path(item).is_file() for item in raw):
                    return False
            else:
                return False
        return True

    def next_stage(self) -> str | None:
        data = self.load()
        stages = data.get("stages", {})
        for stage in STAGE_ORDER:
            entry = stages.get(stage)
            if not (isinstance(entry, dict) and entry.get("status") == "completed"):
                return stage
        return None

    def summary(self) -> dict[str, Any]:
        data = self.load()
        stages = data.get("stages", {})
        completed = [stage for stage in STAGE_ORDER if (stages.get(stage) or {}).get("status") == "completed"]
        nxt = self.next_stage()
        return {
            "has_checkpoint": self.path.is_file() and bool(completed),
            "completed_stages": completed,
            "last_completed_stage": data.get("last_completed_stage"),
            "next_stage": nxt,
            "next_stage_label": STAGE_LABELS.get(nxt, "") if nxt else "Done",
            "failed_stage": data.get("failed_stage"),
            "last_error": data.get("last_error", ""),
            "updated_at": data.get("updated_at"),
        }
