import shutil
import sqlite3
import unittest
from pathlib import Path
import uuid

import packaging_experiments as experiments


class PackagingExperimentTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(__file__).resolve().parent / f".packaging-tests-{uuid.uuid4().hex}"
        self.work.mkdir()
        self.database = self.work / "dashboard.sqlite3"
        self.store = experiments.PackagingExperimentStore(self.database)

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def variants(self):
        return [
            {"variant_id": "a", "label": "A", "title": "Control title",
             "thumbnail_ref": "thumb-a.jpg"},
            {"variant_id": "b", "label": "B", "title": "Question title",
             "thumbnail_ref": "thumb-b.jpg"},
        ]

    def test_creates_experiment_and_appends_metric_history(self):
        created = self.store.create_experiment(
            experiment_id="exp-1",
            name="Question title test",
            video_id="video-1",
            hypothesis="Question framing improves click-through.",
            created_at="2026-12-19T10:00:00Z",
            variants=self.variants(),
        )
        self.assertEqual(created["created_at"], "2026-12-19T10:00:00+00:00")
        self.assertEqual([item["variant_id"] for item in created["variants"]], ["a", "b"])

        first = self.store.append_metric_snapshot(
            experiment_id="exp-1",
            variant_id="a",
            captured_at="2026-12-19T11:00:00Z",
            source="manual",
            metrics={"impressions": 100, "views": 12, "average_view_percentage": 71.5},
        )
        second = self.store.append_metric_snapshot(
            experiment_id="exp-1",
            variant_id="a",
            captured_at="2026-12-20T11:00:00Z",
            source="manual",
            metrics={"impressions": 200, "views": 30},
        )
        history = self.store.list_metric_snapshots("exp-1", variant_id="a")
        self.assertEqual([item["snapshot_id"] for item in history],
                         [first["snapshot_id"], second["snapshot_id"]])
        self.assertEqual(history[0]["metrics"]["average_view_percentage"], 71.5)
        self.assertEqual(history[1]["metrics"]["average_view_percentage"], None)

    def test_metric_snapshots_are_database_enforced_append_only(self):
        self.store.create_experiment(
            experiment_id="exp-1",
            name="Test",
            video_id="video-1",
            created_at="2026-12-19T10:00:00+00:00",
            variants=self.variants(),
        )
        snapshot = self.store.append_metric_snapshot(
            experiment_id="exp-1",
            variant_id="a",
            captured_at="2026-12-19T11:00:00+00:00",
            source="manual",
            metrics={"views": 1},
        )
        with sqlite3.connect(self.database) as connection:
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                connection.execute(
                    "UPDATE packaging_metric_snapshots SET views = 2 WHERE snapshot_id = ?",
                    (snapshot["snapshot_id"],),
                )
            with self.assertRaisesRegex(sqlite3.IntegrityError, "append-only"):
                connection.execute(
                    "DELETE FROM packaging_metric_snapshots WHERE snapshot_id = ?",
                    (snapshot["snapshot_id"],),
                )

    def test_invalid_snapshot_and_foreign_variant_are_rejected(self):
        self.store.create_experiment(
            experiment_id="exp-1",
            name="Test",
            video_id="video-1",
            created_at="2026-12-19T10:00:00+00:00",
            variants=self.variants(),
        )
        with self.assertRaisesRegex(experiments.PackagingExperimentError, "unknown metric"):
            self.store.append_metric_snapshot(
                experiment_id="exp-1",
                variant_id="a",
                captured_at="2026-12-19T11:00:00+00:00",
                source="manual",
                metrics={"click_through_rate": 0.2},
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.append_metric_snapshot(
                experiment_id="exp-1",
                variant_id="missing",
                captured_at="2026-12-19T11:00:00+00:00",
                source="manual",
                metrics={},
            )

    def test_migration_preserves_existing_dashboard_table(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as connection:
            connection.execute("CREATE TABLE uploads (video TEXT PRIMARY KEY, state TEXT)")
            connection.execute("INSERT INTO uploads VALUES ('video-1', 'uploaded')")
        self.store.create_experiment(
            experiment_id="exp-1",
            name="Test",
            video_id="video-1",
            created_at="2026-12-19T10:00:00+00:00",
            variants=self.variants(),
        )
        with sqlite3.connect(self.database) as connection:
            row = connection.execute("SELECT state FROM uploads WHERE video='video-1'").fetchone()
            tables = {item[0] for item in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertEqual(row[0], "uploaded")
        self.assertTrue({"packaging_experiments", "packaging_variants",
                         "packaging_metric_snapshots"} <= tables)


if __name__ == "__main__":
    unittest.main()
