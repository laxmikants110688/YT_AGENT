import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from viral_intelligence import (
    GAMING_CATEGORY_ID,
    GamingViralService,
    QuotaBudgetError,
    YouTubeAPIError,
    YouTubePayloadError,
    persist_snapshot,
)


class Response:
    def __init__(self, status=200, payload=None, reason=""):
        self.status_code = status
        self.payload = payload
        self.reason = reason
        self.headers = {}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Client:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def search_item(video_id):
    return {"id": {"videoId": video_id}, "snippet": {"title": "game"}}


def video_item(video_id, *, channel="channel-1", category=GAMING_CATEGORY_ID,
               duration="PT1M", views="100", published="2026-01-01T00:00:00Z"):
    return {
        "id": video_id,
        "snippet": {
            "title": f"#shorts gaming {video_id}",
            "channelId": channel,
            "channelTitle": "Gaming channel",
            "categoryId": category,
            "publishedAt": published,
        },
        "contentDetails": {"duration": duration},
        "statistics": {"viewCount": views, "likeCount": "5", "commentCount": "2"},
    }


def channel_item(channel_id="channel-1"):
    return {
        "id": channel_id,
        "snippet": {"title": "Gaming channel"},
        "statistics": {"subscriberCount": "1000", "videoCount": "50", "viewCount": "90000"},
    }


class GamingViralIntelligenceTests(unittest.TestCase):
    NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)

    def test_gaming_scope_region_shorts_and_metrics_are_bounded(self):
        client = Client([
            Response(payload={"items": [search_item("aaaaaaaaaaa"), search_item("bbbbbbbbbbb")],
                              "nextPageToken": "later"}),
            Response(payload={"items": [video_item("aaaaaaaaaaa", views="2400"),
                                       video_item("bbbbbbbbbbb", views="120")]}),
            Response(payload={"items": [channel_item()]}),
        ])
        snapshot = GamingViralService("public-key", client=client).research(
            "launch", region_code="gb", relevance_language="EN-us",
            max_pages=1, max_results=10, quota_units_limit=102, now=self.NOW,
        )

        self.assertEqual(snapshot.scope, "youtube:gaming-category:20")
        self.assertEqual(snapshot.region_code, "GB")
        self.assertEqual(snapshot.relevance_language, "en-us")
        self.assertEqual(snapshot.quota_units_used, 102)
        self.assertEqual(snapshot.next_page_token, "later")
        params = client.calls[0][1]["params"]
        self.assertEqual(params["videoCategoryId"], "20")
        self.assertEqual(params["videoDuration"], "short")
        self.assertEqual(params["type"], "video")
        self.assertEqual(snapshot.videos[0].video_id, "aaaaaaaaaaa")
        self.assertEqual(snapshot.videos[0].views_per_hour, 100.0)
        self.assertEqual(snapshot.videos[0].channel_outlier_ratio, 1.904762)
        self.assertEqual(snapshot.videos[0].channel.subscriber_count, 1000)

    def test_duplicates_are_removed_and_non_gaming_or_long_items_are_excluded(self):
        duplicate = search_item("aaaaaaaaaaa")
        client = Client([
            Response(payload={"items": [duplicate, duplicate], "nextPageToken": "two"}),
            Response(payload={"items": [search_item("bbbbbbbbbbb"), search_item("ccccccccccc")]}),
            Response(payload={"items": [
                video_item("aaaaaaaaaaa"),
                video_item("bbbbbbbbbbb", category="22"),
                video_item("ccccccccccc", duration="PT4M"),
            ]}),
            Response(payload={"items": [channel_item()]}),
        ])
        snapshot = GamingViralService("key", client=client).research(
            "fps", max_pages=2, max_results=3, now=self.NOW,
        )
        self.assertEqual(snapshot.duplicate_candidates_removed, 1)
        self.assertEqual([video.video_id for video in snapshot.videos], ["aaaaaaaaaaa"])
        self.assertTrue(all(call[1]["params"].get("videoCategoryId") == "20"
                            for call in client.calls[:2]))

    def test_missing_stats_and_zero_or_future_age_have_explicit_caveats(self):
        item = video_item("aaaaaaaaaaa", published="2026-01-03T00:00:00Z", views=None)
        item["statistics"] = {}
        client = Client([
            Response(payload={"items": [search_item("aaaaaaaaaaa")]}),
            Response(payload={"items": [item]}),
            Response(payload={"items": []}),
        ])
        video = GamingViralService("key", client=client).research(
            "future game", now=self.NOW,
        ).videos[0]
        self.assertEqual(video.age_hours, 0.0)
        self.assertIsNone(video.view_count)
        self.assertIsNone(video.views_per_hour)
        self.assertIn("Public view statistics were unavailable.", video.caveats)
        self.assertTrue(any("one-hour minimum" in caveat for caveat in video.caveats))

    def test_invalid_payload_is_rejected_but_malformed_items_are_skipped(self):
        client = Client([Response(payload={"items": "not-a-list"})])
        with self.assertRaises(YouTubePayloadError):
            GamingViralService("key", client=client).research("game", now=self.NOW)
        invalid_items = Client([
            Response(payload={"items": [None, {"id": {"videoId": "bad"}}]}),
            Response(payload={"items": []}),
        ])
        result = GamingViralService("key", client=invalid_items).research("game", now=self.NOW)
        self.assertEqual(result.videos, ())

    def test_rate_limit_has_stable_retryable_contract_and_bad_json_is_typed(self):
        limited = Client([Response(
            status=429, payload={"error": {"message": "quota temporarily limited"}},
            reason="Too Many Requests",
        )])
        with self.assertRaises(YouTubeAPIError) as caught:
            GamingViralService("key", client=limited).research("game", now=self.NOW)
        self.assertEqual(caught.exception.status_code, 429)
        self.assertTrue(caught.exception.retryable)

        forbidden = Client([Response(
            status=403, payload={"error": {"message": "forbidden"}},
            reason="Forbidden",
        )])
        with self.assertRaises(YouTubeAPIError) as caught:
            GamingViralService("key", client=forbidden).research("game", now=self.NOW)
        self.assertEqual(caught.exception.status_code, 403)
        self.assertFalse(caught.exception.retryable)

        invalid = Client([Response(payload=ValueError("bad json"))])
        with self.assertRaises(YouTubePayloadError):
            GamingViralService("key", client=invalid).research("game", now=self.NOW)

    def test_quota_limit_prevents_requests_and_pagination_is_capped(self):
        with self.assertRaises(QuotaBudgetError):
            GamingViralService("key", client=Client([])).research(
                "game", quota_units_limit=99, now=self.NOW,
            )
        with self.assertRaises(ValueError):
            GamingViralService("key", client=Client([])).research(
                "game", max_pages=6, now=self.NOW,
            )

    def test_snapshot_schema_is_json_serializable_deterministic_and_append_only(self):
        client = Client([
            Response(payload={"items": [search_item("aaaaaaaaaaa"), search_item("bbbbbbbbbbb")]}),
            Response(payload={"items": [video_item("bbbbbbbbbbb"), video_item("aaaaaaaaaaa")]}),
            Response(payload={"items": [channel_item()]}),
        ])
        snapshot = GamingViralService("key", client=client).research(
            "game", now=self.NOW,
        )
        encoded = json.dumps(snapshot.to_dict(), sort_keys=True)
        self.assertEqual(json.loads(encoded)["scope"], "youtube:gaming-category:20")
        self.assertEqual(
            [video.video_id for video in snapshot.videos],
            ["aaaaaaaaaaa", "bbbbbbbbbbb"],
        )

        with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
            database = Path(directory) / "dashboard.sqlite3"
            with closing(sqlite3.connect(database)) as connection, connection:
                connection.execute("CREATE TABLE existing (id INTEGER)")
            snapshot_id = persist_snapshot(database, snapshot)
            with closing(sqlite3.connect(database)) as connection, connection:
                self.assertEqual(connection.execute(
                    "SELECT COUNT(*) FROM viral_research_snapshots"
                ).fetchone()[0], 1)
                self.assertEqual(connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='existing'"
                ).fetchone()[0], "existing")
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        "UPDATE viral_research_snapshots SET query='changed' WHERE snapshot_id=?",
                        (snapshot_id,),
                    )


if __name__ == "__main__":
    unittest.main()
