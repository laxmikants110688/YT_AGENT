"""Persistent, polling-only watch-folder registry and completed-video scanner.

The module has no worker threads or daemon lifecycle. Call ``Scanner.poll()``
from an existing request or scheduler loop.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mpeg", ".mpg"})


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


class WatchFolderRegistry:
    """SQLite-backed registry for local directories safe to scan."""

    def __init__(self, database: str | Path):
        self.database = str(Path(database))
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.database, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.execute("PRAGMA busy_timeout = 30000")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS watch_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL UNIQUE,
                label TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0, 1)),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS watched_file_observations (
                path TEXT PRIMARY KEY,
                folder_id INTEGER NOT NULL REFERENCES watch_folders(id) ON DELETE CASCADE,
                size_bytes INTEGER NOT NULL,
                modified_ns INTEGER NOT NULL,
                checks INTEGER NOT NULL,
                observed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS watched_video_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_id INTEGER NOT NULL REFERENCES watch_folders(id) ON DELETE CASCADE,
                path TEXT NOT NULL UNIQUE,
                relative_path TEXT NOT NULL,
                name TEXT NOT NULL,
                extension TEXT NOT NULL,
                size_bytes INTEGER NOT NULL,
                modified_at TEXT NOT NULL,
                discovered_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS watched_video_folder_idx
                ON watched_video_files(folder_id);
            """
        )
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    @staticmethod
    def _directory(path: str | Path) -> Path:
        value = Path(path).expanduser()
        if not value.is_absolute():
            raise ValueError("Watch folder must be an absolute local path.")
        try:
            resolved = value.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise ValueError("Watch folder does not exist.") from exc
        if not resolved.is_dir():
            raise ValueError("Watch folder must be a directory.")
        return resolved

    def add_folder(self, path: str | Path, label: str | None = None) -> dict:
        root = self._directory(path)
        folder_label = (label or root.name).strip()
        if not folder_label:
            folder_label = "Watch folder"
        try:
            with self.db:
                cursor = self.db.execute(
                    "INSERT INTO watch_folders(path, label, enabled, created_at) VALUES (?, ?, 1, ?)",
                    (str(root), folder_label, _timestamp()),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("That watch folder is already registered.") from exc
        return self.folder(cursor.lastrowid)

    def folder(self, folder_id: int) -> dict:
        row = self.db.execute("SELECT * FROM watch_folders WHERE id = ?", (folder_id,)).fetchone()
        if row is None:
            raise KeyError("Watch folder was not found.")
        return self._folder_json(row)

    def list_folders(self, *, enabled_only: bool = False) -> list[dict]:
        where = " WHERE enabled = 1" if enabled_only else ""
        rows = self.db.execute(
            f"SELECT * FROM watch_folders{where} ORDER BY id"
        ).fetchall()
        return [self._folder_json(row) for row in rows]

    def set_enabled(self, folder_id: int, enabled: bool) -> dict:
        with self.db:
            changed = self.db.execute(
                "UPDATE watch_folders SET enabled = ? WHERE id = ?",
                (int(bool(enabled)), folder_id),
            ).rowcount
        if not changed:
            raise KeyError("Watch folder was not found.")
        return self.folder(folder_id)

    def remove_folder(self, folder_id: int) -> bool:
        with self.db:
            changed = self.db.execute("DELETE FROM watch_folders WHERE id = ?", (folder_id,)).rowcount
        if not changed:
            raise KeyError("Watch folder was not found.")
        return True

    def list_files(self, folder_id: int | None = None) -> list[dict]:
        query = (
            "SELECT f.*, w.label AS folder_label FROM watched_video_files f "
            "JOIN watch_folders w ON w.id = f.folder_id"
        )
        params: tuple[object, ...] = ()
        if folder_id is not None:
            query += " WHERE f.folder_id = ?"
            params = (folder_id,)
        query += " ORDER BY f.discovered_at DESC, f.id DESC"
        return [self._file_json(row) for row in self.db.execute(query, params).fetchall()]

    @staticmethod
    def _folder_json(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "path": row["path"],
            "label": row["label"],
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
        }

    @staticmethod
    def _file_json(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "folder_id": row["folder_id"],
            "folder_label": row["folder_label"],
            "path": row["path"],
            "relative_path": row["relative_path"],
            "name": row["name"],
            "extension": row["extension"],
            "size_bytes": row["size_bytes"],
            "modified_at": row["modified_at"],
            "discovered_at": row["discovered_at"],
        }


class WatchFolderScanner:
    """Stable-size scanner used explicitly by calling ``poll``."""

    def __init__(
        self,
        registry: WatchFolderRegistry,
        *,
        stable_checks: int = 2,
        extensions: Iterable[str] = VIDEO_EXTENSIONS,
    ):
        if stable_checks < 2:
            raise ValueError("stable_checks must be at least 2.")
        self.registry = registry
        self.stable_checks = stable_checks
        self.extensions = frozenset(
            extension.lower() if extension.startswith(".") else f".{extension.lower()}"
            for extension in extensions
        )

    def _candidates(self, folder: dict) -> tuple[list[tuple[Path, os.stat_result, str]], list[dict]]:
        root = Path(folder["path"]).resolve(strict=False)
        candidates: list[tuple[Path, os.stat_result, str]] = []
        errors: list[dict] = []
        try:
            entries = os.scandir(root)
        except OSError as exc:
            return candidates, [{"folder_id": folder["id"], "error": str(exc)}]

        with entries:
            stack = list(entries)
        while stack:
            entry = stack.pop()
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    with os.scandir(entry.path) as children:
                        stack.extend(list(children))
                    continue
                if Path(entry.name).suffix.lower() not in self.extensions:
                    continue
                path = Path(entry.path).resolve(strict=True)
                if not _inside(path, root):
                    continue
                stat = path.stat()
                if stat.st_size > 0:
                    candidates.append((path, stat, str(path.relative_to(root))))
            except (OSError, RuntimeError) as exc:
                errors.append({"folder_id": folder["id"], "path": entry.path, "error": str(exc)})
        return candidates, errors

    def poll(self) -> dict:
        """Observe every enabled folder and return a JSON-safe scan report."""
        added: list[dict] = []
        pending = 0
        scanned = 0
        errors: list[dict] = []
        live_paths: set[str] = set()
        now = _timestamp()

        with self.registry.db:
            for folder in self.registry.list_folders(enabled_only=True):
                root = Path(folder["path"])
                if not root.is_dir():
                    errors.append({"folder_id": folder["id"], "error": "Registered folder is unavailable."})
                    continue
                candidates, folder_errors = self._candidates(folder)
                errors.extend(folder_errors)
                scanned += len(candidates)
                for path, stat, relative in candidates:
                    path_text = str(path)
                    live_paths.add(path_text)
                    recorded = self.registry.db.execute(
                        "SELECT 1 FROM watched_video_files WHERE path = ?", (path_text,)
                    ).fetchone()
                    if recorded:
                        continue
                    previous = self.registry.db.execute(
                        "SELECT * FROM watched_file_observations WHERE path = ?", (path_text,)
                    ).fetchone()
                    checks = 1
                    if previous and (
                        previous["size_bytes"] == stat.st_size
                        and previous["modified_ns"] == stat.st_mtime_ns
                    ):
                        checks = previous["checks"] + 1
                    self.registry.db.execute(
                        """
                        INSERT INTO watched_file_observations
                            (path, folder_id, size_bytes, modified_ns, checks, observed_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        ON CONFLICT(path) DO UPDATE SET
                            folder_id = excluded.folder_id,
                            size_bytes = excluded.size_bytes,
                            modified_ns = excluded.modified_ns,
                            checks = excluded.checks,
                            observed_at = excluded.observed_at
                        """,
                        (path_text, folder["id"], stat.st_size, stat.st_mtime_ns, checks, now),
                    )
                    if checks < self.stable_checks:
                        pending += 1
                        continue
                    modified_at = datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat()
                    cursor = self.registry.db.execute(
                        """
                        INSERT INTO watched_video_files
                            (folder_id, path, relative_path, name, extension, size_bytes, modified_at, discovered_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            folder["id"], path_text, relative, path.name, path.suffix.lower(),
                            stat.st_size, modified_at, now,
                        ),
                    )
                    self.registry.db.execute(
                        "DELETE FROM watched_file_observations WHERE path = ?", (path_text,)
                    )
                    row = self.registry.db.execute(
                        """
                        SELECT f.*, w.label AS folder_label
                        FROM watched_video_files f
                        JOIN watch_folders w ON w.id = f.folder_id
                        WHERE f.id = ?
                        """,
                        (cursor.lastrowid,),
                    ).fetchone()
                    added.append(self.registry._file_json(row))

            if live_paths:
                placeholders = ",".join("?" for _ in live_paths)
                self.registry.db.execute(
                    f"DELETE FROM watched_file_observations WHERE path NOT IN ({placeholders})",
                    tuple(live_paths),
                )
            else:
                self.registry.db.execute("DELETE FROM watched_file_observations")

        return {
            "scanned": scanned,
            "pending": pending,
            "added": added,
            "errors": errors,
            "polled_at": now,
        }


WatchRegistry = WatchFolderRegistry
CompletedVideoScanner = WatchFolderScanner

