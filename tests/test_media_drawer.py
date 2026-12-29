import tempfile
import unittest
from pathlib import Path

from media_drawer import AUDIO_EXTENSIONS, LicensedMediaDrawerIndexer


class MediaDrawerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.indexer = LicensedMediaDrawerIndexer(
            self.root / "media.sqlite3", duration_probe=lambda path: 12.5
        )
        self.addCleanup(self.indexer.close)
        self.music = self.root / "music"
        self.sfx = self.root / "sfx"
        self.music.mkdir()
        self.sfx.mkdir()

    def test_indexes_configured_kinds_and_formats_without_exposing_absolute_paths(self):
        music = self.indexer.add_folder(self.music, "music", "Licensed music")
        sfx = self.indexer.add_folder(self.sfx, "SFX")
        (self.music / "track.MP3").write_bytes(b"music")
        (self.sfx / "whoosh.wav").write_bytes(b"sfx")
        (self.music / "readme.txt").write_bytes(b"ignore")

        report = self.indexer.index()

        self.assertEqual(len(report["indexed"]), 2)
        assets = self.indexer.list_assets()
        self.assertEqual({asset["kind"] for asset in assets}, {"music", "sfx"})
        self.assertEqual(assets[0]["duration_seconds"], 12.5)
        self.assertNotIn("path", assets[0])
        self.assertIn(assets[0]["relative_path"], {"track.MP3", "whoosh.wav"})
        self.assertEqual(self.indexer.resolve_asset_path(assets[0]["id"]),
                         str((self.music / "track.MP3").resolve()) if assets[0]["kind"] == "music"
                         else str((self.sfx / "whoosh.wav").resolve()))
        self.assertEqual(music["kind"], "music")
        self.assertEqual(sfx["kind"], "sfx")
        self.assertEqual(AUDIO_EXTENSIONS, {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"})

    def test_rebuild_prunes_missing_and_unprobeable_assets(self):
        folder = self.indexer.add_folder(self.music, "music")
        track = self.music / "track.wav"
        track.write_bytes(b"audio")
        self.indexer.index()
        self.indexer.duration_probe = lambda path: None

        report = self.indexer.index(folder["id"])

        self.assertEqual(report["skipped"][0]["reason"], "duration_unavailable")
        self.assertEqual(self.indexer.list_assets(), [])

    def test_rejects_unsafe_path_and_kind_inputs_and_symlinks(self):
        with self.assertRaisesRegex(ValueError, "absolute"):
            self.indexer.add_folder("relative", "music")
        with self.assertRaisesRegex(ValueError, "kind"):
            self.indexer.add_folder(self.music, "video")
        self.indexer.add_folder(self.music, "music")
        outside = self.root / "outside.wav"
        outside.write_bytes(b"outside")
        try:
            (self.music / "linked.wav").symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        self.indexer.index()
        self.assertEqual(self.indexer.list_assets(), [])


if __name__ == "__main__":
    unittest.main()
