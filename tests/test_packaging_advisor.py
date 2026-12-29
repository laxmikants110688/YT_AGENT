import json
from pathlib import Path
import unittest

import packaging_advisor as advisor


class PackagingAdvisorTests(unittest.TestCase):
    def test_advice_is_deterministic_and_uses_only_eligible_cohorts(self):
        summary = {
            "structure_summary": [
                {"structure": "payoff", "clips": 5, "sources": 3, "median_retention": 62},
                {"structure": "open-loop", "clips": 7, "sources": 4, "median_retention": 75},
                {"structure": "thin", "clips": 20, "sources": 2, "median_retention": 99},
            ],
            "game_summary": [
                {"game": "Gears", "clips": 6, "sources": 4, "median_retention": 68},
            ],
            "publishing_summary": [
                {"day_of_week": "Sunday", "hour_utc": 9, "clips": 2, "sources": 2,
                 "median_retention": 99, "median_views": 10000},
                {"day_of_week": "Friday", "hour_utc": 18, "clips": 8, "sources": 5,
                 "median_retention": 70, "median_views": 500},
                {"day_of_week": "Thursday", "hour_utc": 20, "clips": 6, "sources": 4,
                 "median_retention": 70, "median_views": 700},
            ],
        }
        first = advisor.build_packaging_advice(
            summary, video_title="Impossible Escape", game="Gears", max_time_suggestions=2
        )
        second = advisor.advise(
            summary, video_title="Impossible Escape", game="Gears", max_time_suggestions=2
        )
        self.assertEqual(first, second)
        self.assertEqual(first["evidence"]["eligible_structure_cohorts"], 2)
        self.assertIn("open-loop", first["pinned_comment_drafts"][2]["basis"])
        self.assertEqual(
            [item["label"] for item in first["best_time_suggestions"]],
            ["Thursday 20:00 UTC", "Friday 18:00 UTC"],
        )
        self.assertTrue(all("descriptive" in item["basis"].lower()
                            or "no performance claim" in item["basis"].lower()
                            for item in first["pinned_comment_drafts"]))
        json.dumps(first)

    def test_missing_publish_cohorts_gets_explicit_no_data_caveat(self):
        result = advisor.build_packaging_advice({
            "updated_at": "2026-12-19T14:00:00+00:00",
            "clips": 20,
            "sources": 10,
        })
        self.assertEqual(result["best_time_suggestions"], [])
        self.assertTrue(any("No best publish time is estimated" in caveat
                            for caveat in result["caveats"]))
        self.assertIn("neutral-question", [item["id"] for item in result["pinned_comment_drafts"]])

    def test_contract_report_is_valid_json(self):
        report_path = Path(__file__).resolve().parents[1] / "backend_service_contracts.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["contract_version"], "1.0")
        self.assertIn("migration_requirements", report)
        self.assertIn("packaging_experiments", report["services"])


if __name__ == "__main__":
    unittest.main()
