import io
import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import thumbnail_studio


class ThumbnailStudioTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(__file__).parent / "_thumbnail_studio_scratch"
        self.work.mkdir(exist_ok=True)
        self.video = self.work / "sample.mp4"
        self.video.write_bytes(b"local test mp4")
        self.jpeg = io.BytesIO()
        Image.new("RGB", (1280, 720), "navy").save(self.jpeg, format="JPEG")

    def tearDown(self):
        for path in sorted(self.work.rglob("*"), reverse=True):
            if path.is_file():
                path.unlink()
            else:
                path.rmdir()
        self.work.rmdir()

    def probe_result(self):
        return Mock(
            stdout=json.dumps(
                {
                    "format": {"duration": "70"},
                    "streams": [{"codec_name": "h264", "width": 1920, "height": 1080}],
                }
            )
        )

    def test_extracts_six_even_candidates_with_metrics_and_deterministic_payload(self):
        with patch.object(
            thumbnail_studio.subprocess,
            "run",
            side_effect=[
                self.probe_result(),
                *([Mock(stdout=self.jpeg.getvalue())] * 6),
                self.probe_result(),
                *([Mock(stdout=self.jpeg.getvalue())] * 6),
            ],
        ) as run:
            first = thumbnail_studio.extract_candidates(self.video, url_prefix="/media")
            second = thumbnail_studio.extract_candidates(self.video, url_prefix="/media")

        self.assertEqual(len(first["candidates"]), 6)
        self.assertEqual(
            [item["timestamp_seconds"] for item in first["candidates"]],
            [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        )
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(all("sharpness" in item and "contrast" in item for item in first["candidates"]))
        self.assertTrue(all(item["url"].startswith("/media/") for item in first["candidates"]))
        self.assertEqual(run.call_count, 14)
        ffmpeg_commands = [call.args[0] for call in run.call_args_list if call.args[0][0] == "ffmpeg"]
        self.assertTrue(all("scale=1280:720" in command[command.index("-vf") + 1] for command in ffmpeg_commands))

    def test_selects_candidate_overlays_title_and_writes_beside_video(self):
        with patch.object(
            thumbnail_studio.subprocess,
            "run",
            side_effect=[self.probe_result(), *([Mock(stdout=self.jpeg.getvalue())] * 6)],
        ):
            payload = thumbnail_studio.select_thumbnail(
                self.video, 3, "A safe: title (draft)\nline 2", url_prefix="/media"
            )

        output = Path(payload["path"])
        self.assertEqual(output, self.video.with_name("sample_thumbnail.jpg"))
        self.assertTrue(output.is_file())
        self.assertEqual((payload["width"], payload["height"]), (1280, 720))
        self.assertEqual(payload["selected_index"], 3)
        self.assertEqual(payload["timestamp_seconds"], 40.0)
        self.assertNotIn("\n", payload["title"])
        with Image.open(output) as image:
            self.assertEqual(image.size, (1280, 720))
        json.dumps(payload)

    def test_select_can_reuse_candidate_payload(self):
        with patch.object(
            thumbnail_studio.subprocess,
            "run",
            side_effect=[self.probe_result(), *([Mock(stdout=self.jpeg.getvalue())] * 6)],
        ):
            candidates = thumbnail_studio.generate_candidates(self.video)

        with patch.object(thumbnail_studio.subprocess, "run") as run:
            result = thumbnail_studio.select_frame(
                self.video, 1, candidate_payload=candidates
            )
        run.assert_not_called()
        self.assertEqual(result["selected_candidate_id"], candidates["candidates"][1]["id"])

    def test_rejects_non_local_or_invalid_video_and_bad_index(self):
        with self.assertRaisesRegex(ValueError, "MP4"):
            thumbnail_studio.extract_candidates(self.work / "clip.webm")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            thumbnail_studio.extract_candidates(self.work / "missing.mp4")
        with self.assertRaisesRegex(ValueError, "Frame index"):
            thumbnail_studio.select_frame(self.video, 6)
        with self.assertRaisesRegex(ValueError, "title"):
            thumbnail_studio.select_frame(self.video, 0, title=123)


if __name__ == "__main__":
    unittest.main()
