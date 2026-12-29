import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import baseline_eval
import shorts_agent


class BaselineEvaluationTests(unittest.TestCase):
    def snapshot(self):
        return {
            "schema_version": 1, "source": "game.mp4", "source_sha256": "abc",
            "duration_sec": 120, "words": [],
            "audio_peaks": [{"second": 30, "intensity_z": 2}],
            "annotations_complete": True,
            "highlights": [{"start_sec": 28, "end_sec": 38}, {"start_sec": 100, "end_sec": 110}],
        }

    def test_candidate_coverage_reports_hit_and_miss(self):
        report = baseline_eval.evaluate(self.snapshot(), max_clips=1)
        self.assertEqual(report["candidate_count"], 1)
        self.assertEqual(report["covered_moments"], 1)
        self.assertEqual(report["candidate_recall"], 0.5)
        self.assertEqual([item["covered"] for item in report["moments"]], [True, False])

    def test_candidate_coverage_threshold_is_inclusive(self):
        snapshot = self.snapshot()
        snapshot["highlights"] = [
            {"start_sec": 80, "end_sec": 92},
            {"start_sec": 80, "end_sec": 92.01},
        ]
        report = baseline_eval.evaluate(snapshot, max_clips=1)
        self.assertEqual([item["covered"] for item in report["moments"]], [True, False])

    def test_expanded_recall_compares_new_candidates_without_changing_baseline(self):
        snapshot = self.snapshot()
        snapshot["duration_sec"] = 400
        snapshot["words"] = [
            {"word": text, "start": 210 + index, "end": 210.5 + index}
            for index, text in enumerate(("look", "at", "this", "secret", "passage"))
        ]
        snapshot["highlights"] = [{"start_sec": 210, "end_sec": 215}]
        report = baseline_eval.evaluate(snapshot, max_clips=1)
        self.assertEqual(report["candidate_recall"], 0.0)
        self.assertEqual(report["expanded_candidate_recall"], 1.0)
        self.assertGreater(report["expanded_candidate_count"], report["candidate_count"])

    def test_requires_complete_valid_annotations_and_handles_empty_source(self):
        snapshot = self.snapshot()
        snapshot["annotations_complete"] = False
        with self.assertRaisesRegex(ValueError, "annotations_complete"):
            baseline_eval.evaluate(snapshot)
        snapshot["annotations_complete"] = True
        snapshot["highlights"] = [{"start_sec": 110, "end_sec": 121}]
        with self.assertRaisesRegex(ValueError, "within the source"):
            baseline_eval.evaluate(snapshot)
        snapshot["highlights"] = []
        self.assertIsNone(baseline_eval.evaluate(snapshot)["candidate_recall"])

    def test_capture_is_local_non_overwriting_and_restores_output_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            destination = Path(directory) / "snapshot.json"
            source.write_bytes(b"source video")
            original_output = shorts_agent.OUTPUT_DIR
            with (
                patch.object(shorts_agent, "get_video_duration", return_value=120.0),
                patch.object(shorts_agent, "_video_has_audio", return_value=False),
                patch.object(shorts_agent, "transcribe_video_words") as transcription,
            ):
                baseline_eval.capture(source, destination)
            transcription.assert_not_called()
            self.assertEqual(shorts_agent.OUTPUT_DIR, original_output)
            snapshot = json.loads(destination.read_text(encoding="utf-8"))
            self.assertFalse(snapshot["annotations_complete"])
            self.assertEqual(snapshot["audio_peaks"], [])
            self.assertEqual(len(snapshot["source_sha256"]), 64)
            with self.assertRaises(FileExistsError):
                baseline_eval.capture(source, destination)

    def test_batch_summary_uses_unique_sources_and_handles_empty_annotations(self):
        first = self.snapshot()
        first["source_sha256"] = "a" * 64
        second = self.snapshot()
        second["source_sha256"] = "b" * 64
        second["highlights"] = []
        report = baseline_eval.evaluate_batch([first, second], max_clips=1)
        self.assertEqual(report["sources"], 2)
        self.assertEqual(report["sources_with_no_marked_moments"], 1)
        self.assertEqual(report["candidate_recall_pooled"], 0.5)
        self.assertEqual(report["candidate_recall_mean_per_source"], 0.5)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            baseline_eval.evaluate_batch([first, first], max_clips=1)
        second["annotations_complete"] = False
        with self.assertRaisesRegex(ValueError, "annotations_complete"):
            baseline_eval.evaluate_batch([first, second], max_clips=1)

    def test_review_selection_metrics_use_approved_clips_and_verify_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "game.mp4"
            source.write_bytes(b"synthetic")
            snapshot = self.snapshot()
            snapshot["source_sha256"] = baseline_eval._sha256(source)
            review = {"version": 1, "source": str(source), "plan": {"clips": [
                {"clip_id": 1, "start_sec": 28, "end_sec": 38},
                {"clip_id": 2, "start_sec": 50, "end_sec": 70},
            ]}, "approved_ids": None}
            result = baseline_eval.evaluate_review(snapshot, review)
            self.assertEqual((result["selection_recall"], result["selection_match_rate"]), (0.5, 0.5))
            review["approved_ids"] = [2]
            result = baseline_eval.evaluate_review(snapshot, review)
            self.assertEqual(result["stage"], "approved")
            self.assertEqual((result["selection_recall"], result["selection_match_rate"]), (0.0, 0.0))
            review["source_duration"] = snapshot["duration_sec"]
            review["approved_edits"] = [{"clip_id": 2, "start_sec": 25, "end_sec": 45}]
            result = baseline_eval.evaluate_review(snapshot, review)
            self.assertEqual((result["selection_recall"], result["selection_match_rate"]), (0.5, 1.0))
            review["approved_variants"] = [{"clip_id": 2, "start_sec": 25, "end_sec": 110}]
            result = baseline_eval.evaluate_review(snapshot, review)
            self.assertEqual((result["selected_clips"], result["selection_recall"]), (2, 1.0))
            review["approved_ids"] = [3]
            with self.assertRaisesRegex(ValueError, "approval"):
                baseline_eval.evaluate_review(snapshot, review)
            source.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "does not match"):
                baseline_eval.evaluate_review(snapshot, review)


if __name__ == "__main__":
    unittest.main()
