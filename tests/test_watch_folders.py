import tempfile
import unittest
from pathlib import Path

from watch_folders import WatchFolderRegistry, WatchFolderScanner


class WatchFolderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.registry = WatchFolderRegistry(self.root / "watch.sqlite3")
        self.addCleanup(self.registry.close)
        self.watch = self.root / "incoming"
        self.watch.mkdir()

    def test_poll_requires_stable_size_and_mtime_before_recording(self):
        folder = self.registry.add_folder(self.watch, "Incoming")
        scanner = WatchFolderScanner(self.registry)
        video = self.watch / "clip.MP4"
        video.write_bytes(b"first")

        first = scanner.poll()
        self.assertEqual(first["pending"], 1)
        self.assertEqual(first["added"], [])

        video.write_bytes(b"larger file")
        second = scanner.poll()
        self.assertEqual(second["pending"], 1)
        self.assertEqual(second["added"], [])

        third = scanner.poll()
        self.assertEqual(len(third["added"]), 1)
        self.assertEqual(third["added"][0]["folder_id"], folder["id"])
        self.assertEqual(third["added"][0]["relative_path"], "clip.MP4")
        self.assertEqual(scanner.poll()["added"], [])

    def test_scan_is_recursive_but_ignores_symlinks_and_non_video_files(self):
        nested = self.watch / "nested"
        nested.mkdir()
        (nested / "sound.wav").write_bytes(b"audio")
        (nested / "scene.mov").write_bytes(b"video")
        outside = self.root / "outside.mp4"
        outside.write_bytes(b"outside")
        try:
            (self.watch / "linked.mp4").symlink_to(outside)
        except (OSError, NotImplementedError):
            pass
        self.registry.add_folder(self.watch)

        scanner = WatchFolderScanner(self.registry, stable_checks=2)
        scanner.poll()
        report = scanner.poll()

        self.assertEqual([item["name"] for item in report["added"]], ["scene.mov"])
        self.assertEqual(self.registry.list_files()[0]["relative_path"], r"nested\scene.mov")

    def test_registry_rejects_relative_and_duplicate_folders(self):
        with self.assertRaisesRegex(ValueError, "absolute"):
            self.registry.add_folder("relative")
        first = self.registry.add_folder(self.watch)
        with self.assertRaisesRegex(ValueError, "already"):
            self.registry.add_folder(self.watch)
        self.assertFalse(self.registry.set_enabled(first["id"], False)["enabled"])
        self.assertTrue(self.registry.remove_folder(first["id"]))


if __name__ == "__main__":
    unittest.main()

