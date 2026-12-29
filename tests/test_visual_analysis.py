import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

import visual_analysis


class VisualAnalysisTests(unittest.TestCase):
    def test_contact_sheet_samples_three_frames_per_candidate(self):
        image = io.BytesIO()
        Image.new("RGB", (640, 360), "blue").save(image, format="JPEG")
        with patch.object(visual_analysis.subprocess, "run",
                          return_value=Mock(stdout=image.getvalue() * 3)) as ffmpeg:
            data = visual_analysis.build_contact_sheet(
                Path("video.mp4"), [{"clip_id": 1, "start_sec": 10, "end_sec": 30}],
            )
        self.assertEqual(ffmpeg.call_count, 1)
        with Image.open(io.BytesIO(data)) as sheet:
            self.assertEqual(sheet.size, (960, 210))

    def test_local_vision_requires_meaningful_observation(self):
        candidate = {"clip_id": 1}
        response = Mock()
        response.json.return_value = {"response": '{"observation":"Blue frame"}'}
        with (
            patch.object(visual_analysis, "build_contact_sheet", return_value=b"synthetic"),
            patch.object(visual_analysis.requests, "post", return_value=response) as post,
        ):
            result = visual_analysis.analyze(Path("video.mp4"), [candidate], "ollama")
            self.assertEqual(result, {1: "Blue frame"})
            self.assertEqual(post.call_args.kwargs["json"]["images"], ["c3ludGhldGlj"])
            response.json.return_value = {"response": '{"observation":"..."}'}
            with self.assertRaisesRegex(RuntimeError, "meaningful observation"):
                visual_analysis.analyze(Path("video.mp4"), [candidate], "ollama")

    def test_cloud_key_checked_before_extracting_frames(self):
        with patch.object(visual_analysis, "build_contact_sheet") as frames:
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                visual_analysis.analyze(Path("video.mp4"), [{"clip_id": 1}], "openai")
        frames.assert_not_called()

    def test_sequence_samples_nine_ordered_frames_and_validates_response(self):
        image = io.BytesIO()
        Image.new("RGB", (640, 360), "blue").save(image, format="JPEG")
        observed = {"beginning": "A doorway", "middle": "A character", "end": "A wall",
                    "possible_format": "uncertain", "evidence": "The outcome is unclear."}
        response = Mock()
        response.json.return_value = {"response": json.dumps(observed)}
        with (
            patch.object(visual_analysis.subprocess, "run", return_value=Mock(stdout=image.getvalue() * 9)) as ffmpeg,
            patch.object(visual_analysis.requests, "post", return_value=response) as post,
        ):
            result = visual_analysis.analyze_sequence(
                Path("video.mp4"), [{"clip_id": 1, "start_sec": 0, "end_sec": 90}], "ollama")
            command = ffmpeg.call_args.args[0]
            times = [
                float(command[index + 1])
                for index, value in enumerate(command)
                if value == "-ss"
            ]
            self.assertEqual(len(times), 9)
            self.assertEqual(times, sorted(times))
            self.assertGreater(times[0], 0)
            self.assertLess(times[-1], 90)
            self.assertEqual(ffmpeg.call_count, 1)
            self.assertEqual(result[1], observed)
            self.assertIn("events and outcomes between them are unknown", post.call_args.kwargs["json"]["prompt"])
            observed["possible_format"] = "confirmed_kill"
            response.json.return_value = {"response": json.dumps(observed)}
            with self.assertRaisesRegex(RuntimeError, "invalid sequence"):
                visual_analysis.analyze_sequence(
                    Path("video.mp4"), [{"clip_id": 1, "start_sec": 0, "end_sec": 90}], "ollama")

    def test_cloud_sequence_requires_key_before_extracting_frames(self):
        with patch.object(visual_analysis, "build_contact_sheet") as frames:
            with self.assertRaisesRegex(RuntimeError, "OPENAI_API_KEY"):
                visual_analysis.analyze_sequence(Path("video.mp4"), [{"clip_id": 1}], "openai")
        frames.assert_not_called()

    def test_story_proposal_uses_valid_sampled_frame_or_abstains(self):
        candidate = {"clip_id": 1, "start_sec": 0, "end_sec": 60}
        proposal = {"payoff_frame": 8, "setup": "A doorway", "payoff": "A character",
                    "rationale": "A later frame differs; outcome uncertain."}
        with (patch.object(visual_analysis, "build_contact_sheet", return_value=b"synthetic"),
              patch.object(visual_analysis, "_request_image", return_value=json.dumps(proposal))):
            result = visual_analysis.plan_story(Path("video.mp4"), candidate)
        self.assertEqual(result["split_sec"], 50)
        proposal["payoff_frame"] = 1
        with (patch.object(visual_analysis, "build_contact_sheet", return_value=b"synthetic"),
              patch.object(visual_analysis, "_request_image", return_value=json.dumps(proposal))):
            self.assertIsNone(visual_analysis.plan_story(Path("video.mp4"), candidate)["split_sec"])

    def test_full_video_scan_covers_all_segments_without_confirming_events(self):
        frame = bytes(320 * 180 * 3)
        observation = {"beginning": "Character", "middle": "Doorway", "end": "Room",
                       "possible_format": "rescue", "evidence": "Two characters are visible."}
        with (
            patch.object(visual_analysis.subprocess, "run", return_value=Mock(stdout=frame * 8)) as ffmpeg,
            patch.object(visual_analysis, "_request_image", return_value=json.dumps(observation)) as request,
        ):
            result = visual_analysis.scan_full_video(Path("synthetic.mp4"), 25)
        self.assertEqual(len(result), 3)
        self.assertEqual((result[0]["start_sec"], result[-1]["end_sec"]), (0, 25))
        self.assertEqual(result[0]["end_sec"], result[1]["start_sec"])
        self.assertEqual(ffmpeg.call_count, 3)
        self.assertTrue(all(call.args[1] == "ollama" for call in request.call_args_list))
        self.assertIn("Events between frames are unknown", request.call_args.args[3])
        self.assertEqual(result[0]["observation"]["possible_format"], "rescue")
        with self.assertRaisesRegex(ValueError, "72 minutes"):
            visual_analysis.scan_full_video(Path("synthetic.mp4"), 4321)

    def test_quick_scan_checks_busiest_segments_and_resumes_from_saved_results(self):
        frame = bytes(320 * 180 * 3)
        observation = {"beginning": "Character", "middle": "Doorway", "end": "Room",
                       "possible_format": "boss", "evidence": "A large enemy is visible."}
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder) / "scan.json"
            with (
                patch.object(visual_analysis, "_activity_scores", return_value=[0, 2, 0, 1]),
                patch.object(visual_analysis.subprocess, "run", return_value=Mock(stdout=frame * 12)),
                patch.object(visual_analysis, "_request_image",
                             side_effect=[json.dumps(observation), RuntimeError("stopped")]) as request,
            ):
                with self.assertRaisesRegex(RuntimeError, "stopped"):
                    visual_analysis.scan_full_video(Path("synthetic.mp4"), 48, limit=2, cache_path=cache)
                request.side_effect = [json.dumps(observation)]
                result = visual_analysis.scan_full_video(
                    Path("synthetic.mp4"), 48, limit=2, cache_path=cache)

        self.assertEqual([item["start_sec"] for item in result], [12, 36])
        self.assertEqual(request.call_count, 3)

    def test_activity_scores_rank_loud_and_changing_segments(self):
        audio = np.zeros(8000 * 36, dtype=np.int16)
        audio[8000 * 14:8000 * 15] = 20000
        video = np.zeros((36, 96 * 54), dtype=np.uint8)
        video[30:] = 200
        with patch.object(visual_analysis.subprocess, "run", side_effect=[
            Mock(stdout=audio.tobytes()), Mock(stdout=video.tobytes()),
        ]):
            scores = visual_analysis._activity_scores(Path("synthetic.mp4"), 36, 3)
        self.assertEqual(scores, [0, 1, 1])

    def test_full_video_scan_rejects_truncated_frames_and_invalid_model_response(self):
        with patch.object(visual_analysis.subprocess, "run", return_value=Mock(stdout=b"incomplete")):
            with self.assertRaisesRegex(RuntimeError, "incomplete frame data"):
                visual_analysis.scan_full_video(Path("synthetic.mp4"), 15)
        frame = bytes(320 * 180 * 3)
        with (
            patch.object(visual_analysis.subprocess, "run", return_value=Mock(stdout=frame * 8)),
            patch.object(visual_analysis, "_request_image", return_value="not JSON"),
        ):
            with self.assertRaisesRegex(RuntimeError, "invalid sequence"):
                visual_analysis.scan_full_video(Path("synthetic.mp4"), 15)

    def test_contact_sheet_falls_back_when_single_pass_returns_fewer_frames(self):
        image = io.BytesIO()
        Image.new("RGB", (320, 180), "green").save(image, format="JPEG")
        jpg = image.getvalue()
        # Simulate single-pass returning only 6 of 9 frames (Twitch VFR seek drop), then fallback succeeds per frame.
        side_effects = [Mock(stdout=jpg * 6)] + [Mock(stdout=jpg) for _ in range(9)]
        windows = [{"clip_id": 1, "start_sec": i * 10, "end_sec": (i + 1) * 10} for i in range(3)]
        with patch.object(visual_analysis.subprocess, "run", side_effect=side_effects) as ffmpeg:
            data = visual_analysis.build_contact_sheet(Path("twitch_vod.mp4"), windows)
        self.assertEqual(ffmpeg.call_count, 10)
        with Image.open(io.BytesIO(data)) as sheet:
            self.assertEqual(sheet.size, (960, 630))


if __name__ == "__main__":
    unittest.main()
