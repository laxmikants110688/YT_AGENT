import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import viral_scorecard


class ViralScorecardTests(unittest.TestCase):
    def test_scorecard_flags_hook_pacing_loop_and_packaging(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "short.mp4"
            video.write_bytes(b"video")
            words = [
                {"word": "secret", "start": 8, "end": 8.5},
                {"word": "ending", "start": 27, "end": 27.5},
            ]
            with (
                patch("viral_scorecard.shorts_agent.get_video_duration", return_value=30),
                patch("viral_scorecard.shorts_agent.transcribe_video_words", return_value=words),
                patch("viral_scorecard.shorts_agent.analyze_audio_energy_spikes", return_value=[]),
                patch("viral_scorecard.shorts_agent._video_has_audio", return_value=True),
            ):
                result = viral_scorecard.score_video(video, "")

        self.assertLess(result["score"], 75)
        self.assertEqual(len(result["fixes"]), 3)
        self.assertEqual(result["evidence"]["flat_stretches"], 2)


if __name__ == "__main__":
    unittest.main()
