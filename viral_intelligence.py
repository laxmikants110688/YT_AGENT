"""Gaming-only viral intelligence using the public YouTube Data API."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import statistics
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import urlsplit

import requests


YOUTUBE_API_ROOT = "https://www.googleapis.com/youtube/v3"
GAMING_CATEGORY_ID = "20"
SEARCH_PAGE_COST = 100
LIST_PAGE_COST = 1
DEFAULT_QUOTA_UNITS = 500
MAX_API_PAGES = 5
DEFAULT_CAVEATS = (
    "This is a sampled Gaming-category cohort, not a complete or causal estimate of popularity.",
    "A ranking from public search results can reflect YouTube ranking and API availability.",
    "Shorts is inferred from search duration, duration metadata, and #shorts text; the API has no reliable Shorts identity field.",
    "Channel outlier ratios use the same sampled Gaming results as a baseline, not a complete channel history.",
    "Regional search controls affect availability and ranking, not necessarily creator or viewer nationality.",
)


class YouTubeAPIError(RuntimeError):
    """A public API failure with a stable machine-readable status."""

    def __init__(self, status_code: int, message: str, retry_after: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.retryable = status_code in {429, 500, 502, 503, 504}


class YouTubePayloadError(ValueError):
    """The API response was not shaped like a public YouTube list response."""


class QuotaBudgetError(RuntimeError):
    """The configured operation would exceed its explicit quota bound."""


class HttpClient(Protocol):
    def get(self, url: str, **kwargs: Any) -> Any: ...


@dataclass(frozen=True)
class ChannelMetrics:
    channel_id: str
    title: str
    subscriber_count: int | None
    video_count: int | None
    view_count: int | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ViralVideo:
    video_id: str
    title: str
    channel_id: str
    channel: ChannelMetrics
    published_at: str
    age_hours: float
    view_count: int | None
    like_count: int | None
    comment_count: int | None
    views_per_hour: float | None
    channel_baseline_views_per_hour: float | None
    channel_outlier_ratio: float | None
    duration_seconds: int | None
    shorts_inference: str
    region_code: str
    gaming_category_id: str = GAMING_CATEGORY_ID
    caveats: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["caveats"] = list(value["caveats"])
        return value


@dataclass(frozen=True)
class ViralSnapshot:
    generated_at: str
    query: str
    region_code: str
    relevance_language: str | None
    shorts_only: bool
    scope: str
    quota_units_used: int
    quota_units_limit: int
    pages_fetched: int
    next_page_token: str | None
    candidates_seen: int
    duplicate_candidates_removed: int
    videos: tuple[ViralVideo, ...]
    caveats: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["videos"] = [video.to_dict() for video in self.videos]
        value["caveats"] = list(value["caveats"])
        return value


def _nonnegative_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if 0 <= result else None


def _iso_duration_seconds(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value)
    if not match or not any(match.groups()):
        return None
    return sum(int(part or 0) * unit for part, unit in zip(match.groups(), (3600, 60, 1)))


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _validate_region(region_code: str) -> str:
    if not isinstance(region_code, str) or not re.fullmatch(r"[A-Za-z]{2}", region_code):
        raise ValueError("region_code must be an ISO 3166-1 alpha-2 code")
    return region_code.upper()


def _validate_language(relevance_language: str | None) -> str | None:
    if relevance_language is None:
        return None
    if not isinstance(relevance_language, str) or not re.fullmatch(
        r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", relevance_language
    ):
        raise ValueError("relevance_language must be an ISO 639 language code")
    return relevance_language.lower()


class GamingViralService:
    """Research bounded public Gaming-category YouTube search results.

    The service intentionally has no generic category or channel-scope option.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        client: HttpClient | None = None,
        api_root: str = YOUTUBE_API_ROOT,
        timeout: tuple[float, float] = (5, 20),
    ):
        self.api_key = api_key or os.getenv("YOUTUBE_API_KEY", "")
        self.client = client or requests.Session()
        self.api_root = api_root.rstrip("/")
        self.timeout = timeout
        root = urlsplit(self.api_root)
        if root.scheme != "https" or not root.netloc:
            raise ValueError("api_root must be an HTTPS URL")

    def _request(
        self,
        resource: str,
        params: Mapping[str, Any],
        quota: int,
        *,
        quota_used: int,
        quota_limit: int,
    ) -> tuple[dict[str, Any], int]:
        if quota_used + quota > quota_limit:
            raise QuotaBudgetError(
                f"YouTube request requires {quota} quota units; "
                f"{quota_limit - quota_used} remain"
            )
        if not self.api_key:
            raise YouTubeAPIError(401, "A YouTube Data API key is required")
        request_params = dict(params)
        request_params["key"] = self.api_key
        response = self.client.get(
            f"{self.api_root}/{resource}", params=request_params, timeout=self.timeout
        )
        if response.status_code != 200:
            try:
                payload = response.json()
                message = payload.get("error", {}).get("message") or response.reason
            except (AttributeError, TypeError, ValueError):
                message = getattr(response, "reason", "") or "YouTube API request failed"
            raise YouTubeAPIError(
                int(response.status_code), str(message), response.headers.get("Retry-After")
            )
        try:
            payload = response.json()
        except (AttributeError, TypeError, ValueError) as exc:
            raise YouTubePayloadError(f"YouTube {resource} response was not valid JSON") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("items", []), list):
            raise YouTubePayloadError(f"YouTube {resource} response has an invalid items list")
        return payload, quota_used + quota

    def research(
        self,
        query: str,
        *,
        region_code: str = "US",
        relevance_language: str | None = "en",
        shorts_only: bool = True,
        max_pages: int = 2,
        quota_units_limit: int = DEFAULT_QUOTA_UNITS,
        published_after: datetime | str | None = None,
        max_results: int = 25,
        now: datetime | None = None,
    ) -> ViralSnapshot:
        if not isinstance(query, str) or not query.strip() or len(query.strip()) > 300:
            raise ValueError("query must contain 1 to 300 characters")
        if type(max_pages) is not int or not 1 <= max_pages <= MAX_API_PAGES:
            raise ValueError(f"max_pages must be from 1 to {MAX_API_PAGES}")
        if type(quota_units_limit) is not int or quota_units_limit < 1:
            raise ValueError("quota_units_limit must be a positive integer")
        if type(max_results) is not int or not 1 <= max_results <= 50:
            raise ValueError("max_results must be from 1 to 50")
        region = _validate_region(region_code)
        language = _validate_language(relevance_language)
        after = (
            published_after
            if isinstance(published_after, datetime)
            else _parse_time(published_after)
            if published_after is not None
            else None
        )
        if published_after is not None and after is None:
            raise ValueError("published_after must be an aware datetime or RFC 3339 timestamp")
        if after and after.tzinfo is None:
            raise ValueError("published_after must be timezone-aware")
        current = now or datetime.now(timezone.utc)
        if current.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        current = current.astimezone(timezone.utc)

        quota_used = 0
        pages_fetched = 0
        video_ids: list[str] = []
        seen: set[str] = set()
        duplicates = 0
        candidates_seen = 0
        page_token: str | None = None
        while pages_fetched < max_pages and len(video_ids) < max_results:
            params: dict[str, Any] = {
                "part": "snippet",
                "type": "video",
                "videoCategoryId": GAMING_CATEGORY_ID,
                "q": query.strip(),
                "regionCode": region,
                "maxResults": min(50, max_results - len(video_ids)),
                "order": "relevance",
            }
            if language:
                params["relevanceLanguage"] = language
            if shorts_only:
                params["videoDuration"] = "short"
            if after:
                params["publishedAfter"] = after.astimezone(timezone.utc).isoformat()
            if page_token:
                params["pageToken"] = page_token
            payload, quota_used = self._request(
                "search", params, SEARCH_PAGE_COST,
                quota_used=quota_used, quota_limit=quota_units_limit,
            )
            pages_fetched += 1
            for item in payload["items"]:
                candidates_seen += 1
                if not isinstance(item, dict):
                    continue
                identifier = item.get("id")
                video_id = identifier.get("videoId") if isinstance(identifier, dict) else None
                if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
                    continue
                if video_id in seen:
                    duplicates += 1
                    continue
                seen.add(video_id)
                video_ids.append(video_id)
                if len(video_ids) == max_results:
                    break
            next_token = payload.get("nextPageToken")
            page_token = next_token if isinstance(next_token, str) and next_token else None
            if not page_token:
                break

        video_items: list[dict[str, Any]] = []
        for start in range(0, len(video_ids), 50):
            batch = video_ids[start:start + 50]
            payload, quota_used = self._request(
                "videos",
                {"part": "snippet,contentDetails,statistics", "id": ",".join(batch)},
                LIST_PAGE_COST,
                quota_used=quota_used,
                quota_limit=quota_units_limit,
            )
            for item in payload["items"]:
                if isinstance(item, dict):
                    video_items.append(item)

        channel_ids = list(dict.fromkeys(
            snippet.get("channelId")
            for item in video_items
            if isinstance((snippet := item.get("snippet")), dict)
            and isinstance(snippet.get("channelId"), str)
            and snippet.get("categoryId") == GAMING_CATEGORY_ID
        ))
        channel_items: dict[str, dict[str, Any]] = {}
        for start in range(0, len(channel_ids), 50):
            batch = channel_ids[start:start + 50]
            payload, quota_used = self._request(
                "channels",
                {"part": "snippet,statistics", "id": ",".join(batch)},
                LIST_PAGE_COST,
                quota_used=quota_used,
                quota_limit=quota_units_limit,
            )
            for item in payload["items"]:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    channel_items[item["id"]] = item

        rows = self._build_rows(video_items, channel_items, region, shorts_only, current)
        generated_at = current.isoformat()
        return ViralSnapshot(
            generated_at=generated_at,
            query=query.strip(),
            region_code=region,
            relevance_language=language,
            shorts_only=shorts_only,
            scope=f"youtube:gaming-category:{GAMING_CATEGORY_ID}",
            quota_units_used=quota_used,
            quota_units_limit=quota_units_limit,
            pages_fetched=pages_fetched,
            next_page_token=page_token,
            candidates_seen=candidates_seen,
            duplicate_candidates_removed=duplicates,
            videos=tuple(rows),
            caveats=DEFAULT_CAVEATS,
        )

    @staticmethod
    def _build_rows(
        video_items: Sequence[dict[str, Any]],
        channel_items: Mapping[str, dict[str, Any]],
        region: str,
        shorts_only: bool,
        now: datetime,
    ) -> list[ViralVideo]:
        prelim: list[dict[str, Any]] = []
        for item in video_items:
            identifier = item.get("id")
            snippet = item.get("snippet")
            if (
                not isinstance(identifier, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier)
                or not isinstance(snippet, dict)
                or snippet.get("categoryId") != GAMING_CATEGORY_ID
            ):
                continue
            title = snippet.get("title")
            channel_id = snippet.get("channelId")
            published = _parse_time(snippet.get("publishedAt"))
            if not isinstance(title, str) or not title.strip() or not isinstance(channel_id, str) or not published:
                continue
            channel_item = channel_items.get(channel_id, {})
            channel_snippet = channel_item.get("snippet") if isinstance(channel_item.get("snippet"), dict) else {}
            channel_stats = channel_item.get("statistics") if isinstance(channel_item.get("statistics"), dict) else {}
            content = item.get("contentDetails") if isinstance(item.get("contentDetails"), dict) else {}
            video_stats = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}
            duration = _iso_duration_seconds(content.get("duration"))
            if shorts_only and duration is not None and duration > 180:
                continue
            tags = snippet.get("tags")
            marker = bool(
                re.search(r"(?i)(?:^|\s)#shorts?\b", title)
                or re.search(
                    r"(?i)(?:^|\s)#shorts?\b",
                    snippet.get("description", "") if isinstance(snippet.get("description"), str) else "",
                )
                or (
                    isinstance(tags, list)
                    and any(
                        isinstance(tag, str) and tag.casefold() in {"short", "shorts"}
                        for tag in tags
                    )
                )
            )
            inference = (
                "duration_and_marker"
                if marker and duration is not None and duration <= 180
                else "explicit_marker"
                if marker
                else "duration_qualified"
                if duration is not None and duration <= 180
                else "search_filter_only"
            )
            age = max(0.0, (now - published).total_seconds() / 3600)
            views = _nonnegative_int(video_stats.get("viewCount"))
            velocity = views / max(age, 1.0) if views is not None else None
            row_caveats = []
            if age == 0:
                row_caveats.append("Age was zero or in the future; velocity uses a one-hour minimum denominator.")
            if views is None:
                row_caveats.append("Public view statistics were unavailable.")
            if shorts_only and inference == "search_filter_only":
                row_caveats.append("Shorts status is only inferred from the search short-duration filter.")
            channel = ChannelMetrics(
                channel_id=channel_id,
                title=(
                    channel_snippet.get("title")
                    if isinstance(channel_snippet.get("title"), str)
                    else snippet.get("channelTitle", "")
                ),
                subscriber_count=_nonnegative_int(channel_stats.get("subscriberCount")),
                video_count=_nonnegative_int(channel_stats.get("videoCount")),
                view_count=_nonnegative_int(channel_stats.get("viewCount")),
            )
            prelim.append({
                "id": identifier, "title": title, "channel": channel, "published": published,
                "age": age, "views": views, "likes": _nonnegative_int(video_stats.get("likeCount")),
                "comments": _nonnegative_int(video_stats.get("commentCount")),
                "velocity": velocity, "duration": duration, "inference": inference,
                "caveats": row_caveats,
            })

        by_channel: dict[str, list[float]] = {}
        for row in prelim:
            if row["velocity"] is not None:
                by_channel.setdefault(row["channel"].channel_id, []).append(row["velocity"])
        baselines = {
            key: statistics.median(values)
            for key, values in by_channel.items()
            if len(values) >= 2
        }
        results = []
        for row in prelim:
            baseline = baselines.get(row["channel"].channel_id)
            ratio = row["velocity"] / baseline if row["velocity"] is not None and baseline and baseline > 0 else None
            caveats = list(row["caveats"])
            if ratio is None and row["velocity"] is not None:
                caveats.append("A positive sampled channel baseline was unavailable.")
            results.append(ViralVideo(
                video_id=row["id"],
                title=row["title"],
                channel_id=row["channel"].channel_id,
                channel=row["channel"],
                published_at=row["published"].isoformat(),
                age_hours=round(row["age"], 6),
                view_count=row["views"],
                like_count=row["likes"],
                comment_count=row["comments"],
                views_per_hour=round(row["velocity"], 6) if row["velocity"] is not None else None,
                channel_baseline_views_per_hour=round(baseline, 6) if baseline is not None else None,
                channel_outlier_ratio=round(ratio, 6) if ratio is not None else None,
                duration_seconds=row["duration"],
                shorts_inference=row["inference"],
                region_code=region,
                caveats=tuple(caveats),
            ))
        return sorted(
            results,
            key=lambda item: (
                -(item.channel_outlier_ratio if item.channel_outlier_ratio is not None else -1.0),
                -(item.views_per_hour if item.views_per_hour is not None else -1.0),
                item.video_id,
            ),
        )


def ensure_snapshot_tables(connection: sqlite3.Connection) -> None:
    """Add immutable research tables without changing existing dashboard tables."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS viral_research_snapshots (
            snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
            generated_at TEXT NOT NULL,
            query TEXT NOT NULL,
            region_code TEXT NOT NULL,
            relevance_language TEXT,
            shorts_only INTEGER NOT NULL CHECK (shorts_only IN (0, 1)),
            scope TEXT NOT NULL,
            quota_units_used INTEGER NOT NULL,
            quota_units_limit INTEGER NOT NULL,
            pages_fetched INTEGER NOT NULL,
            candidates_seen INTEGER NOT NULL,
            duplicate_candidates_removed INTEGER NOT NULL,
            next_page_token TEXT,
            payload TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS viral_research_videos (
            snapshot_id INTEGER NOT NULL REFERENCES viral_research_snapshots(snapshot_id),
            rank INTEGER NOT NULL,
            video_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            published_at TEXT NOT NULL,
            age_hours REAL NOT NULL,
            view_count INTEGER,
            views_per_hour REAL,
            channel_outlier_ratio REAL,
            shorts_inference TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (snapshot_id, video_id)
        );
        CREATE INDEX IF NOT EXISTS viral_research_videos_channel
            ON viral_research_videos(channel_id, published_at);
        CREATE TRIGGER IF NOT EXISTS viral_research_snapshots_no_update
            BEFORE UPDATE ON viral_research_snapshots BEGIN
            SELECT RAISE(ABORT, 'viral research snapshots are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS viral_research_snapshots_no_delete
            BEFORE DELETE ON viral_research_snapshots BEGIN
            SELECT RAISE(ABORT, 'viral research snapshots are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS viral_research_videos_no_update
            BEFORE UPDATE ON viral_research_videos BEGIN
            SELECT RAISE(ABORT, 'viral research snapshots are append-only');
        END;
        CREATE TRIGGER IF NOT EXISTS viral_research_videos_no_delete
            BEFORE DELETE ON viral_research_videos BEGIN
            SELECT RAISE(ABORT, 'viral research snapshots are append-only');
        END;
        """
    )


def persist_snapshot(database: str | Path, snapshot: ViralSnapshot) -> int:
    """Append one complete snapshot and its ranked rows to an existing database."""
    if not isinstance(snapshot, ViralSnapshot) or snapshot.scope != f"youtube:gaming-category:{GAMING_CATEGORY_ID}":
        raise ValueError("only Gaming viral snapshots can be persisted")
    path = Path(database)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        ensure_snapshot_tables(connection)
        cursor = connection.execute(
            """
            INSERT INTO viral_research_snapshots
            (generated_at, query, region_code, relevance_language, shorts_only, scope,
             quota_units_used, quota_units_limit, pages_fetched, candidates_seen,
             duplicate_candidates_removed, next_page_token, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.generated_at, snapshot.query, snapshot.region_code,
                snapshot.relevance_language, int(snapshot.shorts_only), snapshot.scope,
                snapshot.quota_units_used, snapshot.quota_units_limit, snapshot.pages_fetched,
                snapshot.candidates_seen, snapshot.duplicate_candidates_removed,
                snapshot.next_page_token, json.dumps(snapshot.to_dict(), sort_keys=True),
            ),
        )
        snapshot_id = int(cursor.lastrowid)
        connection.executemany(
            """
            INSERT INTO viral_research_videos
            (snapshot_id, rank, video_id, channel_id, published_at, age_hours, view_count,
             views_per_hour, channel_outlier_ratio, shorts_inference, payload)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    snapshot_id, rank, video.video_id, video.channel_id, video.published_at,
                    video.age_hours, video.view_count, video.views_per_hour,
                    video.channel_outlier_ratio, video.shorts_inference,
                    json.dumps(video.to_dict(), sort_keys=True),
                )
                for rank, video in enumerate(snapshot.videos, 1)
            ],
        )
    return snapshot_id
