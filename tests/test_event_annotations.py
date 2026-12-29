import unittest

import event_annotations as events


class EventAnnotationTests(unittest.TestCase):
    def test_precision_recall_and_negative_source(self):
        labels = {"version": 1, "source_sha256": "a" * 64, "duration_sec": 60,
                  "annotations_complete": True, "events": [
                      {"type": "rescue", "start_sec": 10, "end_sec": 20},
                      {"type": "boss", "start_sec": 30, "end_sec": 40}]}
        scan = {"version": 1, "source_sha256": "a" * 64, "duration_sec": 60, "events": [
            {"type": "rescue", "start_sec": 9, "end_sec": 21},
            {"type": "failure", "start_sec": 45, "end_sec": 50}]}
        result = events.evaluate(labels, scan)
        self.assertEqual((result["matched_events"], result["false_positives"], result["missed_events"]), (1, 1, 1))
        self.assertEqual((result["precision"], result["recall"]), (0.5, 0.5))
        labels["events"] = []
        result = events.evaluate(labels, scan)
        self.assertEqual(result["false_positives"], 2)
        self.assertIsNone(result["recall"])

    def test_rejects_unreviewed_or_mismatched_sources(self):
        labels = {"version": 1, "source_sha256": "a" * 64, "duration_sec": 60,
                  "annotations_complete": False, "events": []}
        with self.assertRaisesRegex(ValueError, "entire video"):
            events.evaluate(labels, {})
        labels["annotations_complete"] = True
        with self.assertRaisesRegex(ValueError, "same source"):
            events.evaluate(labels, {"version": 1, "source_sha256": "b" * 64, "duration_sec": 60, "events": []})
