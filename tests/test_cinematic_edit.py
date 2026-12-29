import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import subprocess

import numpy as np
import cinematic_edit
import web_app


class CinematicEditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.output = root / "output"
        self.jobs = self.output / "web_jobs"
        self.library = self.output / "shorts_ready"
        self.library.mkdir(parents=True)
        self.first = self.library / "first.mp4"
        self.second = self.library / "second.mp4"
        self.first.write_bytes(b"first")
        self.second.write_bytes(b"second")
        output = patch.object(web_app, "OUTPUT", self.output)
        jobs = patch.object(web_app, "JOBS_DIR", self.jobs)
        output.start()
        jobs.start()
        self.addCleanup(output.stop)
        self.addCleanup(jobs.stop)
        self.clips = [web_app.video_id(self.first), web_app.video_id(self.second)]

    def test_settings_validate_library_order_duration_and_music(self):
        valid = cinematic_edit.validate_config({"clips": self.clips, "duration": 180, "title": "Game"})
        self.assertEqual(valid["clips"], self.clips)
        for invalid in (
            {"clips": [self.clips[0], self.clips[0]], "duration": 180},
            {"clips": self.clips, "duration": 181},
            {"clips": self.clips, "duration": True},
            {"clips": self.clips, "duration": 15, "music": "https://example.com/song.mp3"},
            {"clips": self.clips, "duration": 15, "title": "Bad\nTitle"},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                cinematic_edit.validate_config(invalid)

    def test_allocation_honors_maximum_and_retains_short_clip(self):
        lengths = cinematic_edit._allocate_durations([2, 100, 100], 60, 0.4)
        self.assertEqual(lengths[0], 2)
        self.assertAlmostEqual(sum(lengths) - 0.8, 60)
        self.assertAlmostEqual(lengths[1], lengths[2])
        self.assertEqual(cinematic_edit._allocate_durations([2, 3], 180, 0.4), [2, 3])

    def test_onset_alignment_shortens_outgoing_clip_without_exceeding_limit(self):
        result, aligned = cinematic_edit._align_transitions([10, 10, 10], 0.4, [9.5, 19.0])
        self.assertEqual(aligned, 2)
        self.assertAlmostEqual(result[0], 9.7)
        self.assertAlmostEqual(result[1], 9.9)
        self.assertLessEqual(sum(result), 30)
        unchanged, aligned = cinematic_edit._align_transitions([1, 2], 0.4, [0.5])
        self.assertEqual(unchanged, [1, 2])
        self.assertEqual(aligned, 0)

    def test_music_analysis_detects_synthetic_onset(self):
        samples = np.zeros(22050 * 2, dtype="<f4")
        samples[11020:12122] = 0.8
        with patch.object(cinematic_edit.subprocess, "run", return_value=Mock(stdout=samples.tobytes())):
            onsets = cinematic_edit._music_onsets(Path("synthetic.wav"), 2)
        self.assertTrue(any(0.45 <= point <= 0.55 for point in onsets))

    def test_failed_render_does_not_publish_partial_video(self):
        job = self.jobs / "job"
        job.mkdir(parents=True)

        def fail(command, **kwargs):
            Path(command[-1]).write_bytes(b"partial")
            raise subprocess.CalledProcessError(1, command)

        with (
            patch.object(cinematic_edit.shorts_agent, "get_video_duration", return_value=5),
            patch.object(cinematic_edit.shorts_agent, "_video_has_audio", return_value=False),
            patch.object(cinematic_edit.subprocess, "run", side_effect=fail),
            self.assertRaisesRegex(RuntimeError, "Montage rendering failed"),
        ):
            cinematic_edit.render({"clips": self.clips, "duration": 15}, job)
        self.assertEqual(list((job / "shorts_ready").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
