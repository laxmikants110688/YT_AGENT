import base64
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import requests
import job_process
import shorts_agent
import web_app


class DashboardTests(unittest.TestCase):
    def setUp(self):
        group_patch = patch.object(job_process, "_create_group", return_value=Mock())
        group_patch.start()
        self.addCleanup(group_patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / "output"
        self.jobs_dir = self.output / "web_jobs"
        self.output_patch = patch.object(web_app, "OUTPUT", self.output)
        self.jobs_patch = patch.object(web_app, "JOBS_DIR", self.jobs_dir)
        self.output_patch.start()
        self.addCleanup(self.output_patch.stop)
        self.jobs_patch.start()
        self.addCleanup(self.jobs_patch.stop)
        self.library = self.output / "shorts_ready"
        self.library.mkdir(parents=True)
        self.video = self.library / "example.mp4"
        self.video.write_bytes(b"0123456789")

    def dashboard(self, workers=False):
        dashboard = web_app.Dashboard(self.output / "web" / "test.sqlite3", start_workers=workers)
        self.addCleanup(dashboard.close)
        return dashboard

    def wait_for(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.02)
        self.fail("Timed out waiting for dashboard state.")

    def test_storage_cleanup_previews_then_deletes_only_unused_stale_files(self):
        dashboard = self.dashboard()
        cache = self.output / "source_cache"
        cache.mkdir()
        stale, in_use, fresh = cache / "stale.mp4", cache / "used.mp4", cache / "fresh.mp4"
        for path in (stale, in_use, fresh):
            path.write_bytes(b"12345")
        manifest = self.video.with_suffix(".highlight.json")
        manifest.write_text("{}", encoding="utf-8")
        for path in (stale, in_use, self.video):
            os.utime(path, (1_000_000, 1_000_000))
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(in_use)))
        identifier = web_app.video_id(self.video)
        request = {"targets": ["source_cache", "uploaded_clips", "unuploaded_clips"], "older_than_days": 7}

        with patch.object(web_app, "file_timestamp", lambda stat: stat.st_mtime):
            preview = dashboard.cleanup_storage(request)
            self.assertEqual((preview["files"], preview["protected"]), (2, 1))
            self.assertEqual(preview["categories"]["unuploaded_clips"]["files"], 1)
            self.assertTrue(stale.exists() and self.video.exists())

            with dashboard.db:
                dashboard.db.execute(
                    "INSERT INTO jobs (id,kind,state,settings,created) VALUES ('a','highlights','queued','{}','')")
            with self.assertRaisesRegex(ValueError, "Wait for queued"):
                dashboard.cleanup_storage({**request, "dry_run": False})
            with dashboard.db:
                dashboard.db.execute("DELETE FROM jobs")
                dashboard.db.execute("INSERT INTO uploads VALUES (?,'uploaded','','')", (identifier,))

            result = dashboard.cleanup_storage({**request, "dry_run": False})

        self.assertEqual(result["categories"]["uploaded_clips"]["files"], 1)
        self.assertFalse(stale.exists() or self.video.exists())
        self.assertTrue(in_use.exists() and fresh.exists() and manifest.exists())
        with self.assertRaises(ValueError):
            web_app.video_path(identifier)
        self.assertEqual(web_app.video_path(identifier, allow_cleaned=True), self.video.resolve())

    def test_stop_running_jobs_cancels_and_blocks_new_starts(self):
        dashboard = self.dashboard()
        with dashboard.db:
            for job_id, state in (("a", "running"), ("b", "queued")):
                dashboard.db.execute(
                    "INSERT INTO jobs (id,kind,state,settings,created) VALUES (?,'highlights',?,'{}','')",
                    (job_id, state))

        self.assertEqual(dashboard.active_work(), (1, 0))
        self.assertTrue(dashboard.stop_running_jobs(timeout=1))

        states = dict(dashboard.db.execute("SELECT id,state FROM jobs").fetchall())
        self.assertEqual(states, {"a": "cancelled", "b": "queued"})
        self.assertTrue(dashboard.draining.is_set())

    def test_jobs_report_typical_duration_and_time_left_in_the_current_step(self):
        dashboard = self.dashboard()
        settings = json.dumps({"selector": "copilot"})
        rows = [("1" * 32, "completed", 100), ("2" * 32, "completed", 300),
                ("3" * 32, "completed", 200), ("4" * 32, "running", None)]
        with dashboard.db:
            for job_id, state, seconds in rows:
                dashboard.db.execute(
                    "INSERT INTO jobs (id,kind,state,settings,created,run_seconds) VALUES (?,'highlights',?,?,'',?)",
                    (job_id, state, settings, seconds))
        log = self.jobs_dir / ("4" * 32) / "job.log"
        log.parent.mkdir(parents=True)

        def running_job(segment, now):
            log.write_text(f"[3/6] Selecting\nScanning gameplay segment {segment}/10\n", encoding="utf-8")
            with patch.object(web_app.time, "time", return_value=now):
                return dashboard.jobs()[0]

        first = running_job(2, 1000.0)
        self.assertNotIn("step_remaining_seconds", first)
        self.assertEqual((first["typical_seconds"], first["typical_samples"]), (200, 3))
        self.assertEqual(first["progress"], "Scanning gameplay segment 2/10")
        # Two segments in 60s leaves segments 4-10 at 30s each.
        self.assertEqual(running_job(4, 1060.0)["step_remaining_seconds"], 210)

    def test_settings_validate_consent_and_store_without_credentials(self):
        dashboard = self.dashboard()
        settings = dict(web_app.DEFAULTS, selector="copilot", formats=["top-5"], game="Example")
        with self.assertRaisesRegex(ValueError, "Cloud providers require"):
            dashboard.save_settings(settings)
        settings.update(cloud_consent=True, narration_consent=True, b_roll=[web_app.video_id(self.video)])
        dashboard.save_settings(settings)
        self.assertEqual(dashboard.settings(), settings)
        self.assertNotIn("token", json.dumps(dashboard.settings()).lower())

    def test_content_factory_queues_all_formats_without_changing_preferences(self):
        dashboard = self.dashboard()
        settings = dict(
            web_app.DEFAULTS,
            source=str(self.video),
            game="Example Game",
            max_clips=2,
            formats=["highlights"],
            narration_consent=True,
        )
        dashboard.save_settings(settings)

        ids = dashboard.enqueue_content_factory()

        self.assertEqual(len(ids), len(web_app.FORMATS))
        self.assertEqual(dashboard.settings(), settings)
        queued = dashboard.jobs()
        self.assertEqual({job["kind"] for job in queued}, set(web_app.FORMATS))
        highlight = next(job for job in queued if job["kind"] == "highlights")
        self.assertEqual(highlight["state"], "queued")

    def test_clip_duration_validation_and_legacy_settings(self):
        dashboard = self.dashboard()
        for duration in (14, 181, 30.5, True):
            with self.subTest(duration=duration), self.assertRaisesRegex(ValueError, "clip_duration"):
                dashboard.save_settings(dict(web_app.DEFAULTS, clip_duration=duration))
        with dashboard.db:
            dashboard.db.execute("INSERT INTO settings(id,value) VALUES(1,?)", (json.dumps({"source": "old"}),))
        self.assertEqual(dashboard.settings()["clip_duration"], 58)
        self.assertEqual(dashboard.settings()["story_structure"], "automatic")

    def test_cinematic_queue_preserves_selected_order_and_music(self):
        dashboard = self.dashboard(workers=True)
        other = self.library / "second.mp4"
        other.write_bytes(b"synthetic")
        music = Path(self.temp.name) / "music.wav"
        music.write_bytes(b"music")
        clips = [web_app.video_id(other), web_app.video_id(self.video)]
        commands, configs = [], []

        def fake_run(command, **kwargs):
            commands.append(command)
            configs.append(json.loads(Path(command[command.index("--config") + 1]).read_text(encoding="utf-8")))
            return Mock(pid=1234, wait=lambda: 0)

        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            job_id = dashboard.enqueue_montage({"clips": clips, "duration": 180, "music": str(music), "title": "Test"})
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "completed")
        self.assertTrue(any(Path(item).name == "cinematic_edit.py" for item in commands[0]))
        self.assertEqual(configs[0]["clips"], clips)
        self.assertEqual(configs[0]["music"], str(music.resolve()))
        self.assertEqual(dashboard.jobs()[0]["id"], job_id)

    def test_cinematic_ai_order_validates_permutation(self):
        dashboard = self.dashboard()
        other = self.library / "second.mp4"
        other.write_bytes(b"synthetic")
        clips = [web_app.video_id(self.video), web_app.video_id(other)]
        data = {"clips": clips, "duration": 180}
        with patch.object(shorts_agent, "_request_ollama_json", return_value='{"order":[2,1]}') as request:
            self.assertEqual(dashboard.suggest_montage(data), list(reversed(clips)))
        self.assertIn("only their titles", request.call_args.args[0])
        with patch.object(shorts_agent, "_request_ollama_json", return_value='{"order":[1,1]}'):
            with self.assertRaisesRegex(RuntimeError, "exactly once"):
                dashboard.suggest_montage(data)

    def test_cinematic_cloud_order_needs_saved_consent_and_sends_only_titles(self):
        dashboard = self.dashboard()
        other = self.library / "second.mp4"
        other.write_bytes(b"synthetic")
        data = {"clips": [web_app.video_id(self.video), web_app.video_id(other)], "duration": 180}
        settings = dict(web_app.DEFAULTS, selector="openai", cloud_consent=False)
        with dashboard.db:
            dashboard.db.execute("INSERT OR REPLACE INTO settings VALUES (1, ?)", (json.dumps(settings),))
        with patch.object(shorts_agent, "_request_openai_json", return_value='{"order":[1,2]}') as request:
            with self.assertRaisesRegex(ValueError, "consent"):
                dashboard.suggest_montage(data)
            request.assert_not_called()
            settings["cloud_consent"] = True
            dashboard.save_settings(settings)
            dashboard.suggest_montage(data)
        prompt = request.call_args.args[0]
        self.assertIn("example", prompt)
        self.assertNotIn(str(self.video), prompt)
        self.assertNotIn(data["clips"][0], prompt)

    def test_gaming_viral_research_persists_bounded_service_snapshot(self):
        dashboard = self.dashboard()
        snapshot = Mock()
        snapshot.to_dict.return_value = {
            "scope": "youtube:gaming-category:20",
            "videos": [],
        }
        service = Mock()
        service.research.return_value = snapshot
        with (
            patch("viral_intelligence.GamingViralService", return_value=service) as factory,
            patch("viral_intelligence.persist_snapshot") as persist,
        ):
            result = dashboard.research_gaming_viral({
                "query": "Elden Ring",
                "region_code": "IN",
                "max_pages": 1,
                "shorts_only": True,
            })

        self.assertEqual(result["scope"], "youtube:gaming-category:20")
        service.research.assert_called_once()
        persist.assert_called_once_with(dashboard.database, snapshot)
        factory.assert_called_once_with()

    def test_cinematic_http_rejects_missing_token(self):
        dashboard = self.dashboard()
        server = web_app.DashboardServer(("127.0.0.1", 0), dashboard)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/montage"
        response = requests.post(url, json={"clips": [], "duration": 180}, timeout=3)
        self.assertEqual(response.status_code, 403)
        response = requests.post(url, json={"clips": [], "duration": 180},
                                 headers={"X-Shorts-Token": server.token}, timeout=3)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(dashboard.jobs(), [])

    def test_cloud_visual_analysis_requires_separate_frame_consent(self):
        dashboard = self.dashboard()
        settings = dict(web_app.DEFAULTS, visual_analysis="openai", cloud_consent=True)
        with self.assertRaisesRegex(ValueError, "sampled gameplay frames"):
            dashboard.save_settings(settings)
        settings["cloud_frame_consent"] = True
        dashboard.save_settings(settings)
        self.assertEqual(dashboard.settings()["visual_analysis"], "openai")

    def test_sequence_analysis_requires_visual_provider_and_cloud_frame_consent(self):
        dashboard = self.dashboard()
        settings = dict(web_app.DEFAULTS, sequence_analysis=True)
        with self.assertRaisesRegex(ValueError, "requires a visual analysis provider"):
            dashboard.save_settings(settings)
        settings["visual_analysis"] = "openai"
        with self.assertRaisesRegex(ValueError, "sampled gameplay frames"):
            dashboard.save_settings(settings)
        settings["cloud_frame_consent"] = True
        dashboard.save_settings(settings)
        self.assertTrue(dashboard.settings()["sequence_analysis"])

    def test_full_video_scan_is_opt_in_and_reaches_highlight_worker(self):
        dashboard = self.dashboard(workers=True)
        with self.assertRaisesRegex(ValueError, "full_video_scan"):
            dashboard.save_settings(dict(web_app.DEFAULTS, full_video_scan="yes"))
        with self.assertRaisesRegex(ValueError, "requires review"):
            dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), full_video_scan=True))
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), full_video_scan=True,
                                     review_highlights=True))
        commands = []
        def fake_run(command, **kwargs):
            commands.append(command)
            kwargs["stdout"].write("No Shorts selected; nothing was rendered or uploaded.\n")
            kwargs["stdout"].flush()
            return Mock(pid=1234, wait=lambda: 0)
        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.enqueue()
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "no_clips")
        self.assertIn("--full-video-scan", commands[0])
        self.assertIn("--review-before-render", commands[0])
        self.assertNotIn("--confirm-cloud-frames", commands[0])

    def test_story_proposals_require_review_and_variant_capacity(self):
        dashboard = self.dashboard()
        with self.assertRaisesRegex(ValueError, "require review"):
            dashboard.save_settings(dict(web_app.DEFAULTS, auto_story_plan=True))
        with self.assertRaisesRegex(ValueError, "at least two"):
            dashboard.save_settings(dict(web_app.DEFAULTS, auto_story_plan=True, review_highlights=True, max_clips=1))
        dashboard.save_settings(dict(web_app.DEFAULTS, auto_story_plan=True, review_highlights=True, max_clips=2))
        self.assertTrue(dashboard.settings()["auto_story_plan"])

    def test_story_proposal_is_exposed_in_review(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True))
        job_id = dashboard.enqueue()[0]
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        story = {"split_sec": 20.0, "setup": "Hallway", "payoff": "Doorway", "rationale": "Uncertain"}
        (job_dir / "highlight_review.json").write_text(json.dumps({
            "version": 1, "plan": {"clips": [{"clip_id": 1, "start_sec": 0, "end_sec": 30}]},
            "examples": [{"review_clip_id": 1, "story_proposal": story}],
        }), encoding="utf-8")
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='awaiting_review' WHERE id=?", (job_id,))
        self.assertEqual(dashboard.highlight_review(job_id)["clips"][0]["story_proposal"], story)

    def test_review_queue_approval_and_resume(self):
        dashboard = self.dashboard(workers=True)
        commands = []
        stat = self.video.stat()
        plan = {"clips": [
            {"clip_id": 1, "start_sec": 0, "end_sec": 30, "raw_title": "First"},
            {"clip_id": 2, "start_sec": 30, "end_sec": 60, "raw_title": "Second"},
        ]}

        def fake_run(command, **kwargs):
            commands.append(command)
            path = Path(kwargs["env"]["YT_AGENT_WEB_JOB_DIR"]) / "highlight_review.json"
            if "--review-before-render" in command:
                path.write_text(json.dumps({
                    "version": 1, "source": str(self.video), "source_size": stat.st_size,
                    "source_mtime_ns": stat.st_mtime_ns, "plan": plan, "examples": [],
                    "words": [], "approved_ids": None,
                }), encoding="utf-8")
            else:
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["approved_ids"], [2])
                output = path.parent / "shorts_ready"
                output.mkdir()
                (output / "approved.mp4").write_bytes(b"synthetic")
            return Mock(pid=1234, wait=lambda: 0)

        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True))
            job_id = dashboard.enqueue()[0]
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "awaiting_review")
            self.assertEqual(len(dashboard.highlight_review(job_id)["clips"]), 2)
            for selection in ([], [3], [1, 1], [True]):
                with self.subTest(selection=selection), self.assertRaises(ValueError):
                    dashboard.approve_highlights(job_id, selection)
            dashboard.approve_highlights(job_id, [2])
            with self.assertRaises(ValueError):
                dashboard.approve_highlights(job_id, [2])
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "completed")
        self.assertIn("--review-before-render", commands[0])
        self.assertIn("--resume-reviewed-highlights", commands[1])

    def test_review_state_survives_dashboard_restart(self):
        database = self.output / "web" / "restart.sqlite3"
        dashboard = web_app.Dashboard(database, start_workers=False)
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True))
        job_id = dashboard.enqueue()[0]
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='awaiting_review' WHERE id=?", (job_id,))
        dashboard.close()
        restarted = web_app.Dashboard(database, start_workers=False)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.jobs()[0]["state"], "awaiting_review")

    def test_review_edit_validation_and_saved_approval(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True))
        job_id = dashboard.enqueue()[0]
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        stat = self.video.stat()
        path = job_dir / "highlight_review.json"
        data = {
            "version": 1, "source": str(self.video), "source_size": stat.st_size,
            "source_mtime_ns": stat.st_mtime_ns, "source_duration": 120,
            "plan": {"clips": [{"clip_id": 1, "start_sec": 0, "end_sec": 30},
                               {"clip_id": 2, "start_sec": 60, "end_sec": 90}]},
            "max_clips": 2, "examples": [], "words": [], "approved_ids": None,
        }
        path.write_text(json.dumps(data), encoding="utf-8")
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='awaiting_review' WHERE id=?", (job_id,))
        self.assertEqual(dashboard.highlight_review(job_id)["source_duration"], 120)
        invalid = [
            [{"clip_id": 1, "start_sec": -1, "end_sec": 30}],
            [{"clip_id": 1, "start_sec": 0, "end_sec": 121}],
            [{"clip_id": 1, "start_sec": 0, "end_sec": 14}],
            [{"clip_id": 2, "start_sec": 0, "end_sec": 30}],
            [{"clip_id": 1, "start_sec": True, "end_sec": 30}],
        ]
        for edits in invalid:
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                dashboard.approve_highlights(job_id, [1], edits)
        with self.assertRaisesRegex(ValueError, "overlap"):
            dashboard.approve_highlights(job_id, [1, 2], [
                {"clip_id": 1, "start_sec": 10, "end_sec": 50},
                {"clip_id": 2, "start_sec": 40, "end_sec": 70},
            ])
        self.assertIsNone(json.loads(path.read_text(encoding="utf-8"))["approved_ids"])
        edits = [{"clip_id": 1, "start_sec": 10.5, "end_sec": 35.5}]
        dashboard.approve_highlights(job_id, [1], edits)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["approved_edits"], edits)
        self.assertEqual(saved["plan"]["clips"][0]["start_sec"], 0)

    def test_review_approval_http_token_and_changed_source(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True))
        job_id = dashboard.enqueue()[0]
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        stat = self.video.stat()
        (job_dir / "highlight_review.json").write_text(json.dumps({
            "version": 1, "source": str(self.video), "source_size": stat.st_size,
            "source_mtime_ns": stat.st_mtime_ns, "plan": {"clips": [{"clip_id": 1}]}, "examples": [],
        }), encoding="utf-8")
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='awaiting_review' WHERE id=?", (job_id,))
        server = web_app.DashboardServer(("127.0.0.1", 0), dashboard)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/jobs/{job_id}/review"
        self.assertEqual(requests.post(url, json={"selected": [1]}, timeout=3).status_code, 403)
        self.assertEqual(requests.get(url + "-source", headers={"Range": "bytes=0-3"}, timeout=3).content, b"0123")
        self.video.write_bytes(b"changed")
        response = requests.post(url, json={"selected": [1]}, headers={"X-Shorts-Token": server.token}, timeout=3)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(dashboard.jobs()[0]["state"], "awaiting_review")
        dashboard.cancel_job(job_id)
        self.assertEqual(dashboard.jobs()[0]["state"], "cancelled")

    def test_review_variant_is_bounded_distinct_and_counts_toward_limit(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), review_highlights=True, max_clips=2))
        job_id = dashboard.enqueue()[0]
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        stat = self.video.stat()
        path = job_dir / "highlight_review.json"
        data = {"version": 1, "source": str(self.video), "source_size": stat.st_size,
                "source_mtime_ns": stat.st_mtime_ns, "source_duration": 120, "max_clips": 2,
                "plan": {"clips": [{"clip_id": 1, "start_sec": 0, "end_sec": 30},
                                   {"clip_id": 2, "start_sec": 60, "end_sec": 90}]},
                "examples": [], "words": [], "approved_ids": None}
        path.write_text(json.dumps(data), encoding="utf-8")
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='awaiting_review' WHERE id=?", (job_id,))
        invalid = [
            ([1], [{"clip_id": 1, "start_sec": 0, "end_sec": 30}]),
            ([1], [{"clip_id": 2, "start_sec": 10, "end_sec": 30}]),
            ([1], [{"clip_id": 1, "start_sec": 10, "end_sec": 121}]),
            ([1], [{"clip_id": 1, "start_sec": 10, "end_sec": 20}]),
            ([1], [{"clip_id": 1, "start_sec": 70, "end_sec": 90}]),
            ([1, 2], [{"clip_id": 1, "start_sec": 10, "end_sec": 30}]),
        ]
        for selected, variants in invalid:
            with self.subTest(variants=variants), self.assertRaises(ValueError):
                dashboard.approve_highlights(job_id, selected, variants=variants)
        data["max_clips"] = 3
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "overlap"):
            dashboard.approve_highlights(job_id, [1, 2], variants=[
                {"clip_id": 1, "start_sec": 15, "end_sec": 75}])
        variants = [{"clip_id": 1, "start_sec": 10, "end_sec": 30}]
        dashboard.approve_highlights(job_id, [1], variants=variants)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["approved_variants"], variants)

    def test_story_structure_validation_and_both_job_commands(self):
        dashboard = self.dashboard(workers=True)
        for invalid in ("unknown", None, []):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "story structure"):
                dashboard.save_settings(dict(web_app.DEFAULTS, story_structure=invalid))
        commands = []

        def fake_run(command, **kwargs):
            commands.append(command)
            if "--source" in command:
                kwargs["stdout"].write("No Shorts selected; nothing was rendered or uploaded.\n")
                kwargs["stdout"].flush()
            return Mock(pid=1234, wait=lambda: 0)

        settings = dict(
            web_app.DEFAULTS, source=str(self.video), game="Example",
            formats=["highlights", "lore"], narration_consent=True,
            b_roll=[web_app.video_id(self.video)], story_structure="open-loop",
        )
        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.save_settings(settings)
            dashboard.enqueue()
            self.wait_for(lambda: len(dashboard.jobs()) == 2 and all(j["state"] in ("completed", "no_clips") for j in dashboard.jobs()))
        self.assertEqual(len(commands), 2)
        for command in commands:
            self.assertEqual(command[command.index("--story-structure") + 1], "open-loop")

    def test_nondefault_clip_duration_reaches_highlight_worker(self):
        dashboard = self.dashboard(workers=True)
        commands = []

        def fake_run(command, **kwargs):
            commands.append(command)
            kwargs["stdout"].write("No Shorts selected; nothing was rendered or uploaded.\n")
            kwargs["stdout"].flush()
            return Mock(pid=1234, wait=lambda: 0)

        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video), clip_duration=30))
            dashboard.enqueue()
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "no_clips")
        command = commands[0]
        self.assertEqual(command[command.index("--clip-duration") + 1], "30")

    def test_library_exposes_saved_and_legacy_selection_evidence(self):
        dashboard = self.dashboard()
        candidate = {"event": "Headshot", "intensity_z": 1.5, "start_sec": 1, "end_sec": 31}
        example = {
            "selection_prompt": "selection", "selection_response": "{}",
            "metadata_prompt": "SELECTED CANDIDATE: " + json.dumps(candidate), "metadata_response": "{}",
        }
        manifest_path = self.video.with_suffix(".highlight.json")
        manifest_path.write_text(json.dumps({"clip": {"raw_title": "Test"}, "selection_example": example}),
                                 encoding="utf-8")
        self.assertEqual(dashboard.videos()[0]["selection_evidence"], candidate)
        newer = dict(candidate, event="Audio peak")
        manifest_path.write_text(json.dumps({"clip": {"raw_title": "Test"}, "selection_evidence": newer}),
                                 encoding="utf-8")
        self.assertEqual(dashboard.videos()[0]["selection_evidence"], newer)

    def test_analytics_model_status_exposes_progress_without_weights(self):
        dashboard = self.dashboard()
        self.assertIn("Not run", dashboard.analytics_model_status()["reason"])
        path = dashboard.database.parent / "analytics_poc.json"
        path.write_text(json.dumps({
            "usable": True, "clips": 30, "sources": 10,
            "source_held_out_balanced_accuracy": 0.7, "weights": [1.0],
        }), encoding="utf-8")
        status = dashboard.analytics_model_status()
        self.assertTrue(status["usable"])
        self.assertEqual(status["clips"], 30)
        self.assertNotIn("weights", status)

    def test_analytics_learning_starts_and_stops_real_worker(self):
        project = Path(self.temp.name) / "analytics-project"
        project.mkdir()
        (project / "analytics_poc.py").write_text(
            "import time\nprint('collecting', flush=True)\ntime.sleep(30)\n", encoding="utf-8"
        )
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, game="Unchanged"))
        with patch.object(web_app, "ROOT", project):
            dashboard.start_analytics_learning()
            self.wait_for(lambda: dashboard.analytics_learning_status()["state"] == "collecting")
            self.wait_for(lambda: "collecting" in dashboard.analytics_learning_status()["log"])
            process = dashboard.analytics_process
            self.assertIsNone(process.poll())
            self.assertTrue(dashboard.settings()["use_analytics_model"])
            self.assertEqual(dashboard.settings()["game"], "Unchanged")
            with self.assertRaisesRegex(ValueError, "already running"):
                dashboard.start_analytics_learning()
            dashboard.stop_analytics_learning()
        self.assertIsNotNone(process.poll())
        self.assertEqual(dashboard.analytics_learning_status()["state"], "stopped")
        self.assertFalse(dashboard.settings()["use_analytics_model"])

    def test_analytics_learning_exposes_failures_and_can_retry(self):
        project = Path(self.temp.name) / "analytics-project"
        project.mkdir()
        (project / "analytics_poc.py").write_text(
            "import sys\nprint('authorization required', flush=True)\nsys.exit(4)\n", encoding="utf-8"
        )
        dashboard = self.dashboard()
        with patch.object(web_app, "ROOT", project):
            dashboard.start_analytics_learning()
            self.wait_for(lambda: dashboard.analytics_learning_status()["state"] == "failed")
            status = dashboard.analytics_learning_status()
            self.assertIn("code 4", status["error"])
            self.assertIn("authorization required", status["log"])
            dashboard.stop_analytics_learning()
            dashboard.start_analytics_learning()
            self.wait_for(lambda: dashboard.analytics_learning_status()["state"] == "failed")
            dashboard.stop_analytics_learning()

    def test_analytics_learning_http_requires_token_and_valid_action(self):
        dashboard = self.dashboard()
        server = web_app.DashboardServer(("127.0.0.1", 0), dashboard)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/api/analytics-learning"
        self.assertEqual(requests.post(url, json={"action": "start"}, timeout=3).status_code, 403)
        headers = {"X-Shorts-Token": server.token}
        self.assertEqual(requests.post(url, json={"action": "invalid"}, headers=headers, timeout=3).status_code, 400)
        self.assertEqual(requests.get(url, timeout=3).json()["state"], "stopped")
        with patch.object(dashboard, "start_analytics_learning") as start:
            response = requests.post(url, json={"action": "start"}, headers=headers, timeout=3)
        self.assertEqual(response.status_code, 200)
        start.assert_called_once_with()

    def test_generate_all_uses_dependency_without_broll(self):
        dashboard = self.dashboard()
        settings = dict(
            web_app.DEFAULTS, formats=list(web_app.FORMATS), source=str(self.video),
            game="Example", narration_consent=True,
        )
        dashboard.save_settings(settings)
        ids = dashboard.enqueue()
        self.assertEqual(len(ids), 5)
        rows = dashboard.db.execute("SELECT kind,dependency FROM jobs").fetchall()
        highlight = next(row for row in rows if row["kind"] == "highlights")
        self.assertIsNone(highlight["dependency"])
        self.assertTrue(all(row["dependency"] == ids[0] for row in rows if row["kind"] != "highlights"))

    def test_running_jobs_expose_latest_generation_phase(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video)))
        job_id = dashboard.enqueue()[0]
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='running' WHERE id=?", (job_id,))
        job_log = self.jobs_dir / job_id / "job.log"
        job_log.parent.mkdir(parents=True)
        job_log.write_text("[1/6] Downloading source\n[3/6] Selecting Shorts\n", encoding="utf-8")
        job = next(item for item in dashboard.jobs() if item["id"] == job_id)
        self.assertEqual(job["progress"], "3/6 · Selecting Shorts")

    def test_parallel_jobs_are_isolated_and_same_game_explainers_serialized(self):
        dashboard = self.dashboard(workers=True)
        guard = threading.Lock()
        active = {"all": 0, "explainer": 0, "max_all": 0, "max_explainer": 0}
        commands = []

        def fake_run(command, **kwargs):
            is_explainer = "--mode" in command
            def wait():
                with guard:
                    active["all"] += 1
                    active["explainer"] += int(is_explainer)
                    active["max_all"] = max(active["max_all"], active["all"])
                    active["max_explainer"] = max(active["max_explainer"], active["explainer"])
                    commands.append((command, kwargs["env"]["YT_AGENT_WEB_JOB_DIR"]))
                time.sleep(0.08)
                job_dir = Path(kwargs["env"]["YT_AGENT_WEB_JOB_DIR"])
                directory = job_dir / "shorts_ready"
                directory.mkdir(parents=True)
                (directory / "result.mp4").write_bytes(b"video")
                with guard:
                    active["all"] -= 1
                    active["explainer"] -= int(is_explainer)
                return 0
            return Mock(pid=1234, wait=wait)

        settings = dict(
            web_app.DEFAULTS, formats=list(web_app.FORMATS), source=str(self.video),
            game="Example", narration_consent=True, b_roll=[web_app.video_id(self.video)],
        )
        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.save_settings(settings)
            dashboard.enqueue()
            self.wait_for(lambda: len(dashboard.jobs()) == 5 and all(j["state"] == "completed" for j in dashboard.jobs()))
        self.assertEqual(active["max_all"], 2)
        self.assertEqual(active["max_explainer"], 1)
        self.assertEqual(len({directory for _, directory in commands}), 5)
        self.assertEqual(sum("--confirm-tts" in command for command, _ in commands), 4)

    def test_explainer_uses_highlights_after_dependency_finishes(self):
        dashboard = self.dashboard(workers=True)
        commands = []

        def fake_run(command, **kwargs):
            def wait():
                commands.append(command)
                directory = Path(kwargs["env"]["YT_AGENT_WEB_JOB_DIR"]) / "shorts_ready"
                directory.mkdir(parents=True)
                (directory / "result.mp4").write_bytes(b"video")
                return 0
            return Mock(pid=1234, wait=wait)

        settings = dict(
            web_app.DEFAULTS, formats=["highlights", "top-5"], source=str(self.video),
            game="Example", narration_consent=True, selector="copilot", cloud_consent=True,
        )
        with patch.object(web_app.subprocess, "Popen", side_effect=fake_run):
            dashboard.save_settings(settings)
            ids = dashboard.enqueue()
            self.wait_for(lambda: len(dashboard.jobs()) == 2 and all(j["state"] == "completed" for j in dashboard.jobs()))
        self.assertEqual(len(commands), 2)
        explainer = commands[1]
        self.assertIn("--confirm-cloud-research", explainer)
        self.assertEqual(Path(explainer[explainer.index("--b-roll") + 1]), self.jobs_dir / ids[0] / "shorts_ready" / "result.mp4")

    def test_real_worker_processes_receive_isolated_paths_and_broll(self):
        project = Path(self.temp.name) / "project"
        project.mkdir()
        (project / "shorts_agent.py").write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            "args = sys.argv\n"
            "if '--b-roll' in args:\n"
            "    assert Path(args[args.index('--b-roll') + 1]).is_file()\n"
            "out = Path(os.environ['YT_AGENT_WEB_JOB_DIR']) / 'shorts_ready'\n"
            "out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'result.mp4').write_bytes(b'synthetic')\n"
            "print('synthetic worker complete', flush=True)\n",
            encoding="utf-8",
        )
        dashboard = self.dashboard(workers=True)
        settings = dict(
            web_app.DEFAULTS, formats=["highlights", "top-5"], source=str(self.video),
            game="Example", narration_consent=True,
        )
        with patch.object(web_app, "ROOT", project):
            dashboard.save_settings(settings)
            ids = dashboard.enqueue()
            self.wait_for(lambda: len(dashboard.jobs()) == 2 and all(j["state"] == "completed" for j in dashboard.jobs()))
        self.assertTrue(all((self.jobs_dir / job / "shorts_ready" / "result.mp4").is_file() for job in ids))
        self.assertIn("synthetic worker complete", dashboard.log(ids[1]))

    def test_manual_clipping_inspects_source_and_bypasses_review(self):
        dashboard = self.dashboard()
        with (
            patch.object(shorts_agent, "resolve_source_video", return_value=self.video) as resolve,
            patch.object(shorts_agent, "get_video_duration", return_value=120.0),
        ):
            inspected = dashboard.inspect_manual_source({"source": str(self.video)})
        resolve.assert_called_once_with(str(self.video))
        self.assertEqual(inspected["duration"], 120.0)
        self.assertEqual(dashboard.manual_source(inspected["token"]), self.video)

        job_id = dashboard.enqueue_manual_clips({
            "source": str(self.video),
            "clips": [
                {"start_sec": 5, "end_sec": 35, "title": "Manual One", "hook": "WATCH NOW"},
                {"start_sec": 50, "end_sec": 80, "title": "Manual Two", "hook": "BIG MOMENT"},
            ],
            "settings": {"captions": True, "review_highlights": True},
        })
        row = dashboard.db.execute(
            "SELECT settings,state,kind FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        settings = json.loads(row["settings"])
        self.assertEqual(row["kind"], "highlights")
        self.assertEqual(row["state"], "queued")
        self.assertTrue(settings["captions"])
        self.assertTrue(Path(settings["manual_clips"]).is_file())

    def test_manual_clipping_ignores_saved_full_video_scan_and_auto_story_plan(self):
        dashboard = self.dashboard()
        dashboard.save_settings({
            **web_app.DEFAULTS,
            "full_video_scan": True,
            "auto_story_plan": True,
            "review_highlights": True,
            "visual_analysis": "ollama",
            "sequence_analysis": True,
            "max_clips": 2,
        })
        job_id = dashboard.enqueue_manual_clips({
            "source": str(self.video),
            "clips": [
                {"start_sec": 0, "end_sec": 30, "title": "Manual Clip", "hook": "WATCH THIS MOMENT"},
            ],
            "settings": {"captions": True, "review_highlights": False, "auto_retry": False},
        })
        row = dashboard.db.execute(
            "SELECT settings,state,kind FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        settings = json.loads(row["settings"])
        self.assertEqual(row["kind"], "highlights")
        self.assertEqual(row["state"], "queued")
        self.assertFalse(settings["full_video_scan"])
        self.assertFalse(settings["auto_story_plan"])
        self.assertFalse(settings["review_highlights"])
        self.assertEqual(settings["visual_analysis"], "off")
        self.assertFalse(settings["sequence_analysis"])
        self.assertEqual(settings["max_clips"], 1)

    def test_manual_clipping_accepts_twitch_url_through_source_cache(self):
        dashboard = self.dashboard()
        cached = self.output / "source_cache" / "twitch_video.mp4"
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b"cached source")
        with (
            patch.object(shorts_agent, "resolve_source_video", return_value=cached) as resolve,
            patch.object(shorts_agent, "get_video_duration", return_value=1800.0),
        ):
            result = dashboard.inspect_manual_source({
                "source": "https://www.twitch.tv/videos/2962939233"
            })
        resolve.assert_called_once_with("https://www.twitch.tv/videos/2962939233")
        self.assertEqual(result["source"], str(cached))
        self.assertEqual(result["duration"], 1800.0)

    def test_manual_clipping_worker_command_has_manual_plan_without_review_flags(self):
        dashboard = self.dashboard(workers=True)
        captured = []

        def fake_popen(command, **kwargs):
            captured.append(command)
            return Mock(pid=1234, wait=lambda: 0)

        with (
            patch.object(web_app.subprocess, "Popen", side_effect=fake_popen),
            patch.object(web_app.subprocess, "run", return_value=Mock()),
        ):
            job_id = dashboard.enqueue_manual_clips({
                "source": str(self.video),
                "clips": [
                    {"start_sec": 0, "end_sec": 30, "title": "Manual", "hook": "WATCH"},
                ],
                "settings": {"captions": True, "review_highlights": True},
                "auto_retry": False,
            })
            self.wait_for(lambda: next(
                job for job in dashboard.jobs() if job["id"] == job_id
            )["state"] == "failed")

        command = captured[0]
        self.assertIn("--manual-clips", command)
        self.assertNotIn("--review-before-render", command)
        self.assertNotIn("--motion-discovery", command)
        self.assertIn("--captions", command)

    def test_cancelled_parent_blocks_dependent_explainer(self):
        dashboard = self.dashboard()
        settings = dict(
            web_app.DEFAULTS, formats=["highlights", "top-5"], source=str(self.video),
            game="Example", narration_consent=True,
        )
        dashboard.save_settings(settings)
        parent, child = dashboard.enqueue()
        dashboard.cancel_job(parent)
        dashboard.scheduler = threading.Thread(target=dashboard._schedule, daemon=True)
        dashboard.scheduler.start()
        self.wait_for(lambda: any(job["id"] == child and job["state"] == "blocked" for job in dashboard.jobs()))
        with self.assertRaisesRegex(ValueError, "Only queued"):
            dashboard.cancel_job(parent)

    def test_running_cancellation_stops_owned_worker_and_blocks_dependents(self):
        dashboard = self.dashboard(workers=True)
        settings = dict(web_app.DEFAULTS, formats=["highlights", "top-5"], source=str(self.video),
                        game="Example", narration_consent=True)
        started = threading.Event()
        stopped = threading.Event()
        process = Mock(pid=1234)
        process.poll.return_value = None

        def wait():
            started.set()
            if not stopped.wait(5):
                raise RuntimeError("Test worker was not stopped.")
            return 1

        process.wait.side_effect = wait
        group = Mock()
        group.terminate.side_effect = stopped.set
        with (patch.object(web_app.subprocess, "Popen", return_value=process),
              patch.object(job_process, "_create_group", return_value=group)):
            dashboard.save_settings(settings)
            parent, child = dashboard.enqueue()
            self.assertTrue(started.wait(5))
            dashboard.cancel_job(parent)
            self.wait_for(lambda: {j["id"]: j["state"] for j in dashboard.jobs()} ==
                          {parent: "cancelled", child: "blocked"})
        group.terminate.assert_called_once()
        group.close.assert_called_once()

    def test_failed_termination_and_finished_worker_do_not_claim_cancellation(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video)))
        job = dashboard.enqueue()[0]
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        process = Mock()
        process.poll.return_value = None
        group = Mock()
        group.terminate.side_effect = OSError("denied")
        dashboard.processes[job] = (process, group)
        with self.assertRaisesRegex(RuntimeError, "denied"):
            dashboard.cancel_job(job)
        self.assertEqual(dashboard.jobs()[0]["state"], "running")
        process.poll.return_value = 0
        with self.assertRaisesRegex(ValueError, "just finished"):
            dashboard.cancel_job(job)
        self.assertEqual(dashboard.jobs()[0]["state"], "running")
        dashboard.processes.pop(job)

    def test_running_job_cancelled_before_worker_launch(self):
        dashboard = self.dashboard()
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video)))
        job = dashboard.enqueue()[0]
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='running' WHERE id=?", (job,))
        dashboard.cancel_job(job)
        self.assertEqual(dashboard.jobs()[0]["state"], "cancelled")

    def test_unexpected_missing_highlight_output_is_failure(self):
        dashboard = self.dashboard(workers=True)
        with patch.object(web_app.subprocess, "Popen", return_value=Mock(pid=1234, wait=lambda: 0)):
            dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video)))
            dashboard.enqueue()
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "failed")
        self.assertIn("without creating a video", dashboard.jobs()[0]["detail"])

    def test_failed_job_retries_once_with_recommended_local_settings(self):
        dashboard = self.dashboard(workers=True)
        process = Mock(pid=1234)
        process.wait.return_value = 2
        settings = dict(
            web_app.DEFAULTS,
            source=str(self.video),
            selector="gemini",
            max_clips=6,
            clip_duration=120,
            visual_analysis="openai",
            cloud_consent=True,
            cloud_frame_consent=True,
            sequence_analysis=True,
            semantic_discovery=True,
        )
        with patch.object(web_app.subprocess, "Popen", return_value=process) as popen:
            dashboard.save_settings(settings)
            job_id = dashboard.enqueue()[0]
            self.wait_for(
                lambda: dashboard.jobs()[0]["state"] == "failed"
                and dashboard.jobs()[0]["auto_retries"] == 1
            )

        self.assertEqual(popen.call_count, 2)
        row = dashboard.db.execute(
            "SELECT settings,auto_retries FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        retry = json.loads(row["settings"])
        self.assertEqual(row["auto_retries"], 1)
        self.assertEqual(retry["selector"], "ollama")
        self.assertEqual(retry["max_clips"], 2)
        self.assertEqual(retry["clip_duration"], 30)
        self.assertEqual(retry["visual_analysis"], "off")
        self.assertFalse(retry["semantic_discovery"])
        self.assertEqual(retry["concurrency"], 1)
        self.assertTrue(retry["review_highlights"])

    def test_auto_retry_can_be_disabled(self):
        dashboard = self.dashboard(workers=True)
        process = Mock(pid=1234)
        process.wait.return_value = 2
        with patch.object(web_app.subprocess, "Popen", return_value=process) as popen:
            dashboard.save_settings(dict(
                web_app.DEFAULTS,
                source=str(self.video),
                auto_retry=False,
            ))
            dashboard.enqueue()
            self.wait_for(lambda: dashboard.jobs()[0]["state"] == "failed")
        self.assertEqual(popen.call_count, 1)
        self.assertEqual(dashboard.jobs()[0]["auto_retries"], 0)

    def test_cancellation_interrupted_by_restart_pauses_queue(self):
        database = self.output / "web" / "cancellation.sqlite3"
        dashboard = web_app.Dashboard(database, start_workers=False)
        dashboard.save_settings(dict(web_app.DEFAULTS, source=str(self.video)))
        job = dashboard.enqueue()[0]
        with dashboard.db:
            dashboard.db.execute("UPDATE jobs SET state='cancelling' WHERE id=?", (job,))
        dashboard.close()
        restarted = web_app.Dashboard(database, start_workers=False)
        self.addCleanup(restarted.close)
        self.assertEqual(restarted.jobs()[0]["state"], "interrupted")
        self.assertIn("during cancellation", restarted.jobs()[0]["detail"])

    def test_restart_pauses_queue_until_interrupted_worker_is_resolved(self):
        database = self.output / "web" / "restart.sqlite3"
        first = web_app.Dashboard(database, start_workers=False)
        settings = dict(web_app.DEFAULTS, source=str(self.video))
        first.save_settings(settings)
        with first.db:
            first.db.execute(
                "INSERT INTO jobs(id,kind,state,settings,created,detail) VALUES(?,?,?,?,?,?)",
                ("a" * 32, "highlights", "running", json.dumps(settings), web_app.utc_now(), "Worker process ID: 1234."),
            )
        queued_id = first.enqueue()[0]
        first.close()

        def fake_process(command, **kwargs):
            def wait():
                directory = Path(kwargs["env"]["YT_AGENT_WEB_JOB_DIR"]) / "shorts_ready"
                directory.mkdir(parents=True)
                (directory / "result.mp4").write_bytes(b"video")
                return 0
            return Mock(pid=5678, wait=wait)

        with patch.object(web_app.subprocess, "Popen", side_effect=fake_process) as process:
            second = web_app.Dashboard(database, start_workers=True)
            self.addCleanup(second.close)
            self.assertEqual(next(job for job in second.jobs() if job["id"] == "a" * 32)["state"], "interrupted")
            time.sleep(0.1)
            process.assert_not_called()
            second.resolve_interrupted("a" * 32)
            self.wait_for(lambda: next(job for job in second.jobs() if job["id"] == queued_id)["state"] == "completed")

    def test_feedback_export_and_path_restriction(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        dashboard.rate(identifier, "keep")
        dashboard.rate(identifier, "reject")
        records = [json.loads(line) for line in dashboard.export_feedback().splitlines()]
        self.assertEqual([item["rating"] for item in records], ["keep", "reject"])
        self.assertEqual(dashboard.videos()[0]["rating"], "reject")
        traversal = base64.urlsafe_b64encode(b"../secret.mp4").decode().rstrip("=")
        with self.assertRaisesRegex(ValueError, "not available"):
            web_app.video_path(traversal)

    def test_creator_tools_integrate_thumbnail_watch_media_and_experiments(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        candidate = {
            "index": 0,
            "id": "candidate-1",
            "path": str(self.video),
            "url": "file:///private",
            "timestamp_seconds": 1.0,
            "width": 1280,
            "height": 720,
            "sharpness": 10.0,
            "contrast": 8.0,
        }
        with patch(
            "thumbnail_studio.extract_candidates",
            return_value={
                "id": "job-1",
                "video_path": str(self.video),
                "video_url": "file:///private",
                "duration_seconds": 10.0,
                "candidates": [candidate],
            },
        ):
            payload = dashboard.thumbnail_candidates(identifier)
        self.assertNotIn("file://", json.dumps(payload))
        self.assertIn("/thumbnail-candidates/0/file", payload["candidates"][0]["url"])

        folder = Path(self.temp.name) / "recordings"
        folder.mkdir()
        recording = folder / "gameplay.mp4"
        recording.write_bytes(b"recording")
        dashboard.add_watch_folder({"path": str(folder), "label": "OBS"})
        first = dashboard.poll_watch_folders()
        second = dashboard.poll_watch_folders()
        self.assertEqual(first["pending"], 1)
        self.assertEqual(second["added"][0]["name"], recording.name)
        self.assertEqual(dashboard.watch_folders()["folders"][0]["label"], "OBS")

        audio = Path(self.temp.name) / "licensed"
        audio.mkdir()
        (audio / "track.mp3").write_bytes(b"audio")
        with patch("media_drawer.probe_duration", return_value=3.5):
            drawer = dashboard.add_media_folder(
                {"path": str(audio), "kind": "music", "label": "Licensed Music"}
            )
            refreshed = dashboard.refresh_media_drawer()
        self.assertEqual(drawer["kind"], "music")
        self.assertEqual(refreshed["indexed"][0]["duration_seconds"], 3.5)
        self.assertIn("assets", dashboard.media_drawer())

        experiment = dashboard.create_packaging_experiment({
            "name": "Title test",
            "video_id": identifier,
            "hypothesis": "Question titles improve interest.",
            "variants": [
                {"label": "control", "title": "Control title"},
                {"label": "question", "title": "Can you survive this?"},
            ],
        })
        snapshot = dashboard.append_packaging_snapshot(
            experiment["experiment_id"],
            {
                "variant_id": experiment["variants"][0]["variant_id"],
                "source": "manual",
                "metrics": {"impressions": 100, "views": 10},
            },
        )
        self.assertEqual(snapshot["metrics"]["views"], 10)
        self.assertEqual(len(dashboard.packaging_experiments()), 1)

    def test_upload_is_explicit_persistent_and_does_not_repeat(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        request = Mock()
        request.next_chunk.return_value = (None, {"id": "abc", "status": {"privacyStatus": "private"}})
        youtube = Mock()
        youtube.videos.return_value.insert.return_value = request
        with (
            patch.object(shorts_agent, "_get_youtube_credentials", return_value=Mock()) as creds,
            patch.object(shorts_agent, "build", return_value=youtube),
            patch.object(shorts_agent, "MediaFileUpload", return_value=Mock()),
            patch.object(shorts_agent, "get_or_create_master_playlist", return_value="playlist"),
        ):
            dashboard.upload(identifier, "Test title", "#shorts", "private", False)
            self.wait_for(lambda: dashboard.videos()[0]["upload"]["state"] == "uploaded")
            creds.assert_called_once_with(interactive=False)
            self.assertEqual(youtube.videos.return_value.insert.call_args.kwargs["body"]["status"]["privacyStatus"], "private")
            self.assertTrue(youtube.playlistItems.return_value.insert.called)
            with self.assertRaisesRegex(ValueError, "already uploaded"):
                dashboard.upload(identifier, "Test title", "#shorts", "private", False)

    def test_upload_preflight_failure_can_be_retried(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        with patch.object(shorts_agent, "_get_youtube_credentials", side_effect=RuntimeError("authorize first")):
            dashboard.upload(identifier, "Test title", "", "private", False)
            self.wait_for(lambda: dashboard.videos()[0]["upload"]["state"] == "failed")
        self.assertIn("authorize first", dashboard.videos()[0]["upload"]["detail"])

    def test_scheduled_upload_uses_full_metadata_and_private_publication_gate(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        request = Mock()
        request.next_chunk.return_value = (
            None,
            {"id": "scheduled-id", "status": {"privacyStatus": "private"}},
        )
        youtube = Mock()
        youtube.videos.return_value.insert.return_value = request
        publish_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        with (
            patch.object(shorts_agent, "_get_youtube_credentials", return_value=Mock()),
            patch.object(shorts_agent, "build", return_value=youtube),
            patch.object(shorts_agent, "MediaFileUpload", return_value=Mock()),
            patch.object(shorts_agent, "get_or_create_master_playlist", return_value="playlist"),
        ):
            dashboard.upload(
                identifier,
                "Scheduled gaming Short",
                "SEO description #shorts",
                "public",
                False,
                tags=["gaming", "Elden Ring"],
                default_language="en-IN",
                publish_at=publish_at,
                add_to_master_playlist=True,
                attach_thumbnail=False,
            )
            self.wait_for(
                lambda: dashboard.videos()[0]["upload"]["state"] == "uploaded"
            )

        body = youtube.videos.return_value.insert.call_args.kwargs["body"]
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertIn("publishAt", body["status"])
        self.assertEqual(body["snippet"]["tags"], ["gaming", "Elden Ring"])
        self.assertEqual(body["snippet"]["defaultLanguage"], "en-IN")

    def test_uncertain_upload_requires_user_resolution_before_retry(self):
        dashboard = self.dashboard()
        identifier = web_app.video_id(self.video)
        request = Mock()
        request.next_chunk.side_effect = RuntimeError("connection lost")
        youtube = Mock()
        youtube.videos.return_value.insert.return_value = request
        with (
            patch.object(shorts_agent, "_get_youtube_credentials", return_value=Mock()),
            patch.object(shorts_agent, "build", return_value=youtube),
            patch.object(shorts_agent, "MediaFileUpload", return_value=Mock()),
        ):
            dashboard.upload(identifier, "Test title", "", "private", True)
            self.wait_for(lambda: dashboard.videos()[0]["upload"]["state"] == "unknown")
            self.assertTrue(youtube.videos.return_value.insert.call_args.kwargs["body"]["status"]["selfDeclaredMadeForKids"])
            with self.assertRaisesRegex(ValueError, "uncertain"):
                dashboard.upload(identifier, "Test title", "", "private", True)
            dashboard.resolve_upload(identifier)
            self.assertEqual(dashboard.videos()[0]["upload"]["state"], "failed")

    def test_http_token_origin_and_video_range(self):
        dashboard = self.dashboard()
        server = web_app.DashboardServer(("127.0.0.1", 0), dashboard)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        self.assertEqual(requests.post(url + "/api/jobs", json={}, timeout=3).status_code, 403)
        headers = {"X-Shorts-Token": server.token, "Origin": "https://example.com"}
        self.assertEqual(requests.post(url + "/api/jobs", json={}, headers=headers, timeout=3).status_code, 403)
        identifier = web_app.video_id(self.video)
        response = requests.get(url + f"/api/videos/{identifier}/file", headers={"Range": "bytes=2-5"}, timeout=3)
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b"2345")
        self.assertEqual(response.headers["Content-Range"], "bytes 2-5/10")
        response = requests.get(url + "/", timeout=3)
        self.assertIn(server.token, response.text)

    def test_react_build_is_served_with_runtime_csrf_token_and_hashed_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            dist = Path(directory)
            assets = dist / "assets"
            assets.mkdir()
            (dist / "index.html").write_text(
                '<meta name="shorts-token" content="__CSRF_TOKEN__">'
                '<script src="/assets/app-test.js"></script>',
                encoding="utf-8",
            )
            (assets / "app-test.js").write_text("export default 1;", encoding="utf-8")
            (dist / "studio-workflow.gif").write_bytes(b"GIF89a")
            dashboard = self.dashboard()
            server = web_app.DashboardServer(("127.0.0.1", 0), dashboard)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.server_close)
            self.addCleanup(thread.join, 3)
            self.addCleanup(server.shutdown)
            with patch.object(web_app, "REACT_DIST_DIR", dist):
                url = f"http://127.0.0.1:{server.server_port}"
                response = requests.get(url + "/", timeout=3)
                asset = requests.get(url + "/assets/app-test.js", timeout=3)
                guide = requests.get(url + "/studio-workflow.gif", timeout=3)
            self.assertIn(server.token, response.text)
            self.assertNotIn("__CSRF_TOKEN__", response.text)
            self.assertEqual(asset.status_code, 200)
            self.assertIn("text/javascript", asset.headers["Content-Type"])
            self.assertEqual(guide.status_code, 200)
            self.assertEqual(guide.headers["Content-Type"], "image/gif")


if __name__ == "__main__":
    unittest.main()
