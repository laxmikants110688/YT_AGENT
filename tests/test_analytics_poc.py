import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import analytics_poc as poc
import feedback_learning
import web_app


def candidate(index, good):
    return {
        "clip_id": index, "start_sec": 100, "end_sec": 158,
        "timeline_quartile": 1, "intensity_z": 4 if good else 0,
        "event": "clutch" if good else "", "event_sec": 102,
        "transcript": "clutch victory amazing!" if good else "walking quietly around the map",
    }


class AnalyticsPocTests(unittest.TestCase):
    def test_game_summary_requires_independent_sources_and_eligible_clips(self):
        records = [{"game": "Gears", "source": f"source-{i % 3}", "retention": 50 + i * 10}
                   for i in range(5)]
        self.assertEqual(poc.summarize_games(records)[0]["median_retention"], 70)
        self.assertEqual(poc.summarize_games(records[:4]), [])
        self.assertEqual(poc.summarize_games([{**item, "source": "same"} for item in records]), [])

    def test_collector_lock_rejects_an_overlapping_process(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analytics.json"
            code = (
                "from pathlib import Path\n"
                "import analytics_poc as poc\n"
                f"poc.MODEL_PATH = Path({str(path)!r})\n"
                "with poc.collector_lock():\n"
                "    pass\n"
            )
            with patch.object(poc, "MODEL_PATH", path), poc.collector_lock():
                result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Another analytics collection is already running", result.stderr)

    def test_links_uploaded_highlight_to_selection_context(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            library = output / "shorts_ready"
            library.mkdir(parents=True)
            video = library / "clip.mp4"
            video.write_bytes(b"video")
            example = {
                "selection_prompt": "selection", "selection_response": "{}",
                "metadata_prompt": "SELECTED CANDIDATE: " + json.dumps(candidate(1, True)),
                "metadata_response": "{}",
            }
            video.with_suffix(".highlight.json").write_text(json.dumps({
                "source_file": "game.mp4", "selection_example": example,
            }), encoding="utf-8")
            database = output / "dashboard.sqlite3"
            with patch.object(web_app, "OUTPUT", output), patch.object(web_app, "JOBS_DIR", output / "web_jobs"):
                with closing(sqlite3.connect(database)) as db, db:
                    db.execute("CREATE TABLE uploads(video TEXT, state TEXT, detail TEXT, updated TEXT)")
                    db.execute("INSERT INTO uploads VALUES(?,?,?,?)", (
                        web_app.video_id(video), "uploaded",
                        "https://youtube.com/shorts/abcdefghijk (visibility: private)",
                        "2026-01-01T10:00:00+00:00",
                    ))
                uploads, skipped = poc.load_uploads(database, date(2026, 1, 15))
            self.assertEqual(len(uploads), 1)
            self.assertEqual(uploads[0]["candidate"], candidate(1, True))
            self.assertEqual(skipped["missing_video_or_context"], 0)

    def test_metrics_use_fixed_first_week_and_exclude_low_views(self):
        analytics = Mock()
        analytics.reports.return_value.query.return_value.execute.return_value = {
            "columnHeaders": [{"name": "views"}, {"name": "averageViewPercentage"}],
            "rows": [[49, 80]],
        }
        uploads = [{"youtube_id": "abcdefghijk", "uploaded": date(2026, 1, 1),
                    "candidate": candidate(1, True), "source": "game.mp4"}]
        records, unavailable = poc.collect_metrics(analytics, uploads)
        self.assertEqual((records, unavailable), ([], 1))
        query = analytics.reports.return_value.query.call_args.kwargs
        self.assertEqual((query["startDate"], query["endDate"]), ("2026-01-01", "2026-01-07"))
        self.assertEqual(query["filters"], "video==abcdefghijk")

    def test_training_requires_independent_sources_and_validates_by_source(self):
        records = [
            {"source": f"source-{i:02}", "candidate": candidate(i, i % 2 == 0),
             "retention": 90 if i % 2 == 0 else 30}
            for i in range(30)
        ]
        thin = poc.train(records[:10])
        self.assertFalse(thin["usable"])
        same_source = poc.train([{**item, "source": "same"} for item in records])
        self.assertFalse(same_source["usable"])
        result = poc.train(records)
        self.assertTrue(result["usable"])
        self.assertGreaterEqual(result["source_held_out_balanced_accuracy"], 0.6)
        model = feedback_learning.TasteModel(result)
        self.assertGreater(model.score(candidate(1, True)), model.score(candidate(2, False)))
        self.assertIn("EXPERIMENTAL HISTORICAL RETENTION SCORES", feedback_learning.build_analytics_block(model, [candidate(1, True)]))

    def test_structure_summary_requires_enough_clips_and_source_names(self):
        records = [{"story_structure": "open-loop", "source": f"source-{i % 3}",
                    "retention": 50 + i * 10} for i in range(5)]
        records.extend([{"story_structure": "automatic", "source": "same", "retention": 200}
                        for _ in range(5)])
        records.append({"story_structure": None, "source": "unknown", "retention": 999})
        summary = {item["structure"]: item for item in poc.summarize_structures(records)}
        self.assertEqual(summary["open-loop"]["median_retention"], 70)
        self.assertEqual(summary["open-loop"]["sources"], 3)
        self.assertIsNone(summary["automatic"]["median_retention"])
        self.assertEqual(set(summary), {"open-loop", "automatic"})

    def test_malformed_metrics_fail_instead_of_training(self):
        analytics = Mock()
        analytics.reports.return_value.query.return_value.execute.return_value = {
            "columnHeaders": [{"name": "views"}], "rows": [[100]],
        }
        with self.assertRaisesRegex(RuntimeError, "unexpected report shape"):
            poc.collect_metrics(analytics, [{"youtube_id": "abcdefghijk", "uploaded": date(2026, 1, 1)}])

    def test_collection_writes_usable_model_after_grouped_validation(self):
        uploads = [
            {"youtube_id": f"{i:011}", "uploaded": date(2026, 1, 1),
             "source": f"source-{i:02}", "candidate": candidate(i, i % 2 == 0)}
            for i in range(30)
        ]
        analytics = Mock()
        analytics.reports.return_value.query.return_value.execute.side_effect = [
            {"columnHeaders": [{"name": "views"}, {"name": "averageViewPercentage"}],
             "rows": [[100, 90 if i % 2 == 0 else 30]]}
            for i in range(30)
        ]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "analytics.json"
            with (
                patch.object(poc, "MODEL_PATH", output),
                patch.object(poc, "load_uploads", return_value=(uploads, {})),
                patch.object(poc.shorts_agent, "_get_youtube_credentials", return_value=Mock()),
                patch.object(poc.shorts_agent, "build", return_value=analytics),
            ):
                status = poc.run_once()
            self.assertTrue(status["usable"])
            self.assertNotIn("weights", status)
            self.assertIsNotNone(feedback_learning.TasteModel.load(output))
        self.assertEqual(analytics.reports.return_value.query.call_count, 30)


if __name__ == "__main__":
    unittest.main()
