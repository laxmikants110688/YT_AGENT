"""Indexer for licensed local music and SFX folders.

Public index records deliberately omit absolute host paths. A caller that must
play an asset can resolve its opaque integer ID through ``resolve_asset_path``.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable


AUDIO_EXTENSIONS = frozenset({".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"})
MEDIA_KINDS = frozenset({"music", "sfx"})


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_relative(path: Path, root: Path) -> str:
    resolved = path.resolve(strict=True)
    try:
        return resolved.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("Media file is outside its configured folder.") from exc


def probe_duration(path: str | Path) -> float | None:
    """Probe audio duration with ffprobe; malformed or unprobeable media is skipped."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return None
    try:
        process = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if process.returncode != 0:
            return None
        duration = float(json.loads(process.stdout)["format"]["duration"])
        if not math.isfinite(duration) or duration < 0:
            return None
        return duration
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


class LicensedMediaDrawerIndexer:
    """SQLite-backed local media indexer with configurable music and SFX roots."""

    def __init__(
        self,
        database: str | Path,
        *,
        duration_probe: Callable[[str | Path], float | None] | None = None,
        extensions: Iterable[str] = AUDIO_EXTENSIONS,
    ):
        self.database = str(Path(database))
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.duration_probe = duration_probe or probe_duration
        self.extensions = frozenset(
            extension.lower() if extension.startswith(".") else f".{extension.lower()}"
            for extension in extensions
        )
        self.db = sqlite3.connect(self.database, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA busy_timeout = 30000")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS media_drawer_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('music', 'sfx')),
                path TEXT NOT NULL,
                label TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(kind, path)
            );
            CREATE TABLE IF NOT EXISTS media_drawer_assets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_id INTEGER NOT NULL REFERENCES media_drawer_folders(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('music', 'sfx')),
                path TEXT NOT NULL UNIQUE,
                relative_path TEXT NOT NULL,
                name TEXT NOT NULL,
                extension TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                duration_seconds REAL,
                modified_ns INTEGER NOT NULL,
                indexed_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS media_drawer_kind_idx ON media_drawer_assets(kind);
            CREATE INDEX IF NOT EXISTS media_drawer_folder_idx ON media_drawer_assets(folder_id);
            """
        )
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    @staticmethod
    def _folder(path: str | Path) -> Path:
        value = Path(path).expanduser()
        if not value.is_absolute():
            raise ValueError("Media folder must be an absolute local path.")
        try:
            root = value.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("Media folder does not exist.") from exc
        if not root.is_dir():
            raise ValueError("Media folder must be a directory.")
        return root

    def add_folder(self, path: str | Path, kind: str, label: str | None = None) -> dict:
        kind = kind.lower().strip()
        if kind not in MEDIA_KINDS:
            raise ValueError("Media folder kind must be 'music' or 'sfx'.")
        root = self._folder(path)
        folder_label = (label or root.name).strip() or root.name
        try:
            with self.db:
                cursor = self.db.execute(
                    "INSERT INTO media_drawer_folders(kind, path, label, created_at) VALUES (?, ?, ?, ?)",
                    (kind, str(root), folder_label, _timestamp()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("That media folder and kind are already configured.") from exc
        return self.folder(cursor.lastrowid)

    def folder(self, folder_id: int) -> dict:
        row = self.db.execute("SELECT * FROM media_drawer_folders WHERE id = ?", (folder_id,)).fetchone()
        if row is None:
            raise KeyError("Media folder was not found.")
        return self._folder_json(row)

    def list_folders(self, kind: str | None = None) -> list[dict]:
        if kind is not None:
            kind = kind.lower()
            if kind not in MEDIA_KINDS:
                raise ValueError("Media kind must be 'music' or 'sfx'.")
            rows = self.db.execute(
                "SELECT * FROM media_drawer_folders WHERE kind = ? ORDER BY id", (kind,)
            ).fetchall()
        else:
            rows = self.db.execute("SELECT * FROM media_drawer_folders ORDER BY id").fetchall()
        return [self._folder_json(row) for row in rows]

    def remove_folder(self, folder_id: int) -> bool:
        with self.db:
            changed = self.db.execute(
                "DELETE FROM media_drawer_folders WHERE id = ?", (folder_id,)
            ).rowcount
        if not changed:
            raise KeyError("Media folder was not found.")
        return True

    def _files(self, folder: dict) -> tuple[list[tuple[Path, os.stat_result, str]], list[dict]]:
        root = Path(folder["path"])
        files: list[tuple[Path, os.stat_result, str]] = []
        errors: list[dict] = []
        try:
            walker = os.walk(root, followlinks=False)
            for current, directories, names in walker:
                current_path = Path(current)
                directories[:] = [
                    name for name in directories if not (current_path / name).is_symlink()
                ]
                for name in names:
                    path = current_path / name
                    if path.suffix.lower() not in self.extensions or path.is_symlink():
                        continue
                    try:
                        relative = _safe_relative(path, root)
                        files.append((path.resolve(strict=True), path.stat(), relative))
                    except (OSError, RuntimeError, ValueError) as exc:
                        errors.append({"folder_id": folder["id"], "relative_path": name, "error": str(exc)})
        except OSError as exc:
            errors.append({"folder_id": folder["id"], "error": str(exc)})
        return files, errors

    def index(self, folder_id: int | None = None) -> dict:
        """Rebuild selected media indexes; public result contains no absolute asset paths."""
        folders = [self.folder(folder_id)] if folder_id is not None else self.list_folders()
        indexed: list[dict] = []
        skipped: list[dict] = []
        errors: list[dict] = []
        for folder in folders:
            root = Path(folder["path"])
            if not root.is_dir():
                errors.append({"folder_id": folder["id"], "error": "Configured folder is unavailable."})
                with self.db:
                    self.db.execute(
                        "DELETE FROM media_drawer_assets WHERE folder_id = ?", (folder["id"],)
                    )
                continue
            files, folder_errors = self._files(folder)
            errors.extend(folder_errors)
            valid_paths: set[str] = set()
            for path, stat, relative in files:
                path_text = str(path)
                duration = self.duration_probe(path)
                if isinstance(duration, bool):
                    duration = None
                else:
                    try:
                        duration = float(duration) if duration is not None else None
                    except (TypeError, ValueError, OverflowError):
                        duration = None
                if duration is not None and not math.isfinite(duration):
                    duration = None
                elif duration is not None and duration < 0:
                    duration = None
                if duration is None:
                    skipped.append({
                        "folder_id": folder["id"],
                        "relative_path": relative,
                        "reason": "duration_unavailable",
                    })
                    continue
                valid_paths.add(path_text)
                indexed_at = _timestamp()
                with self.db:
                    self.db.execute(
                        """
                        INSERT INTO media_drawer_assets
                            (folder_id, kind, path, relative_path, name, extension,
                             size_bytes, duration_seconds, modified_ns, indexed_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(path) DO UPDATE SET
                            folder_id = excluded.folder_id,
                            kind = excluded.kind,
                            relative_path = excluded.relative_path,
                            name = excluded.name,
                            extension = excluded.extension,
                            size_bytes = excluded.size_bytes,
                            duration_seconds = excluded.duration_seconds,
                            modified_ns = excluded.modified_ns,
                            indexed_at = excluded.indexed_at
                        """,
                        (
                            folder["id"], folder["kind"], path_text, relative, path.name,
                            path.suffix.lower(), stat.st_size, float(duration), stat.st_mtime_ns,
                            indexed_at,
                        ),
                    )
                    row = self.db.execute(
                        "SELECT * FROM media_drawer_assets WHERE path = ?", (path_text,)
                    ).fetchone()
                indexed.append(self._asset_json(row))

            # A rebuild prunes missing, unsupported, symlinked, or now-unprobeable files.
            folder_paths = {
                row["path"]
                for row in self.db.execute(
                    "SELECT path FROM media_drawer_assets WHERE folder_id = ?", (folder["id"],)
                )
            }
            removed = folder_paths - valid_paths
            if removed:
                with self.db:
                    self.db.executemany(
                        "DELETE FROM media_drawer_assets WHERE path = ?", [(path,) for path in removed]
                    )
        return {
            "indexed": indexed,
            "skipped": skipped,
            "errors": errors,
            "indexed_at": _timestamp(),
        }

    def list_assets(self, kind: str | None = None, *, folder_id: int | None = None) -> list[dict]:
        clauses: list[str] = []
        params: list[object] = []
        if kind is not None:
            kind = kind.lower()
            if kind not in MEDIA_KINDS:
                raise ValueError("Media kind must be 'music' or 'sfx'.")
            clauses.append("a.kind = ?")
            params.append(kind)
        if folder_id is not None:
            clauses.append("a.folder_id = ?")
            params.append(folder_id)
        query = (
            "SELECT a.*, f.label AS folder_label FROM media_drawer_assets a "
            "JOIN media_drawer_folders f ON f.id = a.folder_id"
        )
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY a.kind, a.name, a.id"
        return [self._asset_json(row) for row in self.db.execute(query, params).fetchall()]

    def resolve_asset_path(self, asset_id: int) -> str:
        """Resolve an ID to a currently indexed file without accepting client paths."""
        row = self.db.execute(
            """
            SELECT a.path, f.path AS folder_path
            FROM media_drawer_assets a
            JOIN media_drawer_folders f ON f.id = a.folder_id
            WHERE a.id = ?
            """,
            (asset_id,),
        ).fetchone()
        if row is None:
            raise KeyError("Media asset was not found.")
        path = Path(row["path"]).resolve(strict=True)
        root = Path(row["folder_path"]).resolve(strict=True)
        _safe_relative(path, root)
        if not path.is_file():
            raise FileNotFoundError("Indexed media file is no longer available.")
        return str(path)

    @staticmethod
    def _folder_json(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "kind": row["kind"],
            "path": row["path"],
            "label": row["label"],
            "created_at": row["created_at"],
        }

    @staticmethod
    def _asset_json(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "folder_id": row["folder_id"],
            "kind": row["kind"],
            "name": row["name"],
            "relative_path": row["relative_path"],
            "extension": row["extension"],
            "size_bytes": row["size_bytes"],
            "duration_seconds": row["duration_seconds"],
            "indexed_at": row["indexed_at"],
        }


MediaDrawerIndexer = LicensedMediaDrawerIndexer

