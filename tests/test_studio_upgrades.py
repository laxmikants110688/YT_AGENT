"""Comprehensive unit & integration tests for all 12 Creator OS upgrades."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

import brand_kit
import comment_miner
import debate_studio
import game_recommendations
import growth_pack
import job_checkpoints
import job_process
import jump_cut
import longform_studio
import ollama_server
import preflight_guard
import shorts_agent
import visual_cards
import web_app


class StudioUpgradesUnitTests(unittest.TestCase):
    def test_ollama_server_unloads_running_models_safely(self):
        ps_resp = Mock(ok=True)
        ps_resp.raise_for_status.return_value = None
        ps_resp.json.return_value = {"models": [{"name": "qwen3:4b"}, {"name": "qwen2.5vl:3b"}]}
        gen_resp = Mock(ok=True)
        with (
            patch.object(ollama_server, "_responding", return_value=True),
            patch.object(ollama_server.requests, "get", return_value=ps_resp),
            patch.object(ollama_server.requests, "post", return_value=gen_resp) as post_mock,
        ):
            unloaded = ollama_server.unload_all_models()
        self.assertEqual(unloaded, ["qwen3:4b", "qwen2.5vl:3b"])
        self.assertEqual(post_mock.call_count, 2)
        self.assertEqual(post_mock.call_args_list[0].kwargs["json"]["keep_alive"], 0)

    def test_steam_breakouts_detects_rank_climbers_and_patch_news(self):
        now_ts = int(datetime.now(timezone.utc).timestamp()) - 3600
        spy_payload = {
            "730": {"appid": 730, "name": "Counter-Strike 2", "ccu": 950000},
            "999": {"appid": 999, "name": "Breakout Indie RPG", "ccu": 42000},
        }
        chart_ranks = [{"appid": 730, "rank": 1, "last_week_rank": 1}]
        chart_ranks += [{"appid": 100 + i, "rank": i + 2, "last_week_rank": i + 2} for i in range(9)]
        chart_ranks.append({"appid": 999, "rank": 15, "last_week_rank": 40})

        def fake_get(url, **kwargs):
            resp = Mock()
            if "steamspy" in url:
                resp.json.return_value = spy_payload
            elif "GetMostPlayedGames" in url:
                resp.json.return_value = {"response": {"ranks": chart_ranks}}
            else:
                resp.json.return_value = {
                    "appnews": {
                        "newsitems": [
                            {"title": "Major Balance Patch 2.1", "date": now_ts, "contents": "<b>Buffed</b> rifles", "url": "https://steam.test/p"}
                        ]
                    }
                }
            return resp

        with patch.object(game_recommendations, "_get", side_effect=fake_get):
            result = game_recommendations.steam_breakouts(hours=72)

        self.assertEqual(result["top_games"][0]["title"], "Counter-Strike 2")
        self.assertEqual(len(result["breakout_games"]), 1)
        self.assertEqual(result["breakout_games"][0]["title"], "Breakout Indie RPG")
        self.assertEqual(result["breakout_games"][0]["rank_jump"], 25)
        self.assertEqual(result["breakout_games"][0]["patch_news"][0]["title"], "Major Balance Patch 2.1")

    def test_job_checkpoint_lifecycle_and_file_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            artifact = root / "blueprint.json"
            artifact.write_text("{}", encoding="utf-8")
            cp = job_checkpoints.JobCheckpoint(root, "longform")
            cp.mark_completed("analyze", {"sources": str(artifact)})
            cp.mark_completed("script_or_select", {"blueprint": str(artifact)})
            cp.mark_failed("audio", "TTS timeout")

            summary = cp.summary()
            self.assertTrue(summary["has_checkpoint"])
            self.assertEqual(summary["completed_stages"], ["analyze", "script_or_select"])
            self.assertEqual(summary["failed_stage"], "audio")
            self.assertEqual(summary["next_stage"], "download")
            self.assertTrue(cp.verify_files("script_or_select", ("blueprint",)))
            artifact.unlink()
            self.assertFalse(cp.verify_files("script_or_select", ("blueprint",)))

    def test_brand_kit_validation_layouts_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = brand_kit.BrandKitStore(Path(tmp) / "db.sqlite3")
            try:
                default = store.get()
                self.assertEqual(default["caption_preset"], "mrbeast-pop")

                saved = store.save({
                    **default,
                    "channel_name": "Cyber Arena",
                    "primary_color": "#00ff88",
                    "caption_preset": "gaming-neon",
                    "layout_mode": "split-screen-facecam",
                    "watermark_position": "top-right",
                    "banned_phrases": ["gone wrong", "CLICKBAIT"],
                })
                self.assertEqual(saved["primary_color"], "#00FF88")
                self.assertEqual(store.get()["channel_name"], "Cyber Arena")

                split_filter = brand_kit.build_vertical_layout_filter("[0:v]", saved)
                self.assertIn("vstack=inputs=2[canvas]", split_filter)
                self.assertEqual(brand_kit.watermark_overlay_expression("top-right"), "x=W-w-36:y=96")
                self.assertIsNone(brand_kit.watermark_overlay_expression("off"))
                self.assertIn("Cyber Arena", brand_kit.prompt_guidance(saved))

                with self.assertRaises(ValueError):
                    brand_kit.validate_brand_kit({"primary_color": "not-a-color"})
            finally:
                store.close()

    def test_visual_cards_render_all_five_card_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            specs = [
                {"type": "stat", "label": "Peak Players", "metric": "142,800", "delta": "+38% 24h", "source": "Steam"},
                {"type": "ccu-chart", "title": "Steam CCU Surge", "values": [1000, 2400, 5100, 9800], "labels": ["D1", "D2", "D3", "D4"]},
                {"type": "patch-notes", "heading": "Patch 1.4 Highlights", "bullets": ["Buffed sniper damage", "Fixed boss loop"]},
                {"type": "quote", "quote": "This changes the entire meta.", "author": "Game Director", "publisher": "IGN"},
                {"type": "comment-bubble", "author": "@ShadowPlayer", "comment_text": "How do you beat phase 2?", "likes": 420},
            ]
            for idx, spec in enumerate(specs):
                out = root / f"card_{idx}.png"
                visual_cards.render_card_from_spec(out, spec, canvas_size=(1080, 1920))
                self.assertTrue(out.is_file())
                with Image.open(out) as img:
                    self.assertEqual(img.size, (1080, 1920))

    def test_jump_cut_silence_inversion_and_pacing_heatmap(self):
        silences = [(2.0, 4.0), (8.5, 11.0)]
        keep = jump_cut.compute_keep_segments(15.0, silences, pad_sec=0.1)
        self.assertEqual(len(keep), 3)
        self.assertAlmostEqual(keep[0][0], 0.0)
        self.assertAlmostEqual(keep[0][1], 2.1)
        pacing = jump_cut.analyze_pacing(15.0, silences, words=[{"word": "hi"}] * 30)
        self.assertEqual(pacing["dead_air_seconds"], 4.5)
        self.assertEqual(pacing["silence_ratio_percent"], 30.0)
        self.assertEqual(pacing["words_per_min"], 120.0)

    def test_debate_dual_speaker_ass_and_prompt(self):
        prompt = debate_studio.build_debate_prompt(
            "Gears of War: E-Day",
            "myth-vs-fact",
            [{"id": 1, "title": "Preview", "excerpt": "Set 14 years before Gears 1."}],
        )
        self.assertIn("MYTH", prompt)
        self.assertIn("FACT", prompt)

        with tempfile.TemporaryDirectory() as tmp:
            ass = Path(tmp) / "debate.ass"
            debate_studio.build_dual_speaker_ass(
                [
                    {"speaker": "A", "line": "Is this really a prequel?", "start_sec": 0.0, "end_sec": 2.4},
                    {"speaker": "B", "line": "Yes, fourteen years before the original!", "start_sec": 2.6, "end_sec": 5.5},
                ],
                ass,
                speaker_a_label="MYTH",
                speaker_b_label="FACT",
            )
            text = ass.read_text(encoding="utf-8-sig")
            self.assertIn("Style: SpeakerA", text)
            self.assertIn("Style: SpeakerB", text)
            self.assertIn("MYTH", text)
            self.assertIn("FACT", text)

    def test_comment_miner_url_parsing_and_scoring(self):
        self.assertEqual(comment_miner.extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(comment_miner.extract_video_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(comment_miner.extract_video_id("https://youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        with self.assertRaises(ValueError):
            comment_miner.extract_video_id("https://example.com/invalid")

        mock_resp = Mock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.json.return_value = {
            "items": [
                {
                    "id": "c1",
                    "snippet": {
                        "totalReplyCount": 4,
                        "topLevelComment": {
                            "snippet": {
                                "authorDisplayName": "@ProGamer",
                                "textDisplay": "Can you explain the best boss loadout for phase 2?",
                                "likeCount": 85,
                                "publishedAt": "2026-12-28T10:00:00Z",
                            }
                        },
                    },
                },
                {
                    "id": "c2",
                    "snippet": {
                        "totalReplyCount": 0,
                        "topLevelComment": {
                            "snippet": {
                                "authorDisplayName": "@Short",
                                "textDisplay": "nice",
                                "likeCount": 1,
                                "publishedAt": "2026-12-28T10:00:00Z",
                            }
                        },
                    },
                },
            ]
        }
        client = Mock()
        client.get.return_value = mock_resp
        mined = comment_miner.mine_video_comments("dQw4w9WgXcQ", api_key="test-key", http_client=client)
        self.assertEqual(mined["total_scanned"], 2)
        self.assertEqual(mined["ideas"][0]["author"], "@ProGamer")
        self.assertTrue(mined["ideas"][0]["is_question"])
        self.assertGreater(mined["ideas"][0]["opportunity_score"], mined["ideas"][1]["opportunity_score"])

    def test_growth_pack_variants_chapters_polls_and_preflight_guard(self):
        manifest = {
            "format": "longform-16x9",
            "game": "Elden Ring",
            "title": "Hidden Boss Mechanics Explained",
            "narration": "Here is how the boss poise meter resets after five seconds.",
            "chapters": [
                {"title": "Intro Hook", "start_sec": 0},
                {"title": "Poise Break Math", "start_sec": 64},
                {"title": "Final Verdict", "start_sec": 185},
            ],
            "sources": [{"title": "Wiki", "url": "https://wiki.test"}],
            "music_used": True,
            "music_license_note": "Creator-licensed track",
        }
        pack = growth_pack.build_growth_pack(manifest, duration_sec=240.0)
        self.assertEqual(len(pack["title_variants"]), 5)
        self.assertIn("00:00 Intro Hook", pack["chapters_text"])
        self.assertIn("01:04 Poise Break Math", pack["chapters_text"])
        self.assertEqual(len(pack["community_poll"]["options"]), 4)
        self.assertGreaterEqual(len(pack["pinned_comments"]), 3)

        clean_pf = preflight_guard.inspect_preflight(manifest)
        self.assertEqual(clean_pf["status"], "pass")
        self.assertTrue(clean_pf["ready_to_publish"])

        risky_pf = preflight_guard.inspect_preflight(
            {**manifest, "narration": "This fucking boss is gone wrong", "sources": []},
            title="Test",
        )
        self.assertEqual(risky_pf["status"], "warn")
        categories = {item["category"] for item in risky_pf["findings"]}
        self.assertIn("advertiser_profanity", categories)
        self.assertIn("brand_kit_banned_phrase", categories)
        self.assertIn("unverified_claims", categories)

    def test_longform_chapters_text_and_thumbnail(self):
        chapters_txt = longform_studio.build_chapters_text([
            {"title": "Opening Hook", "start_sec": 1.2},
            {"title": "Core Reveal", "start_sec": 75.0},
        ])
        self.assertEqual(chapters_txt, "00:00 Opening Hook\n01:15 Core Reveal")
        with tempfile.TemporaryDirectory() as tmp:
            thumb = Path(tmp) / "thumb.jpg"
            longform_studio.create_longform_thumbnail(thumb, thumbnail_text="SECRET META SHIFT")
            self.assertTrue(thumb.is_file())
            with Image.open(thumb) as img:
                self.assertEqual(img.size, (1280, 720))

    def test_web_app_new_dashboard_endpoints_and_checkpoint_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            jobs_dir = output / "web_jobs"
            library = output / "shorts_ready"
            library.mkdir(parents=True)
            vid = library / "sample.mp4"
            vid.write_bytes(b"0123456789")
            vid.with_suffix(".sources.json").write_text(
                json.dumps({"format": "longform-16x9", "game": "Halo", "title": "Halo Secrets", "sources": [{"url": "https://a.test"}]}),
                encoding="utf-8",
            )
            with (
                patch.object(job_process, "_create_group", return_value=Mock()),
                patch.object(web_app, "OUTPUT", output),
                patch.object(web_app, "JOBS_DIR", jobs_dir),
                patch.object(web_app, "WEB_DIR", output / "web"),
            ):
                dash = web_app.Dashboard(output / "web" / "test.sqlite3", start_workers=False)
                try:
                    vid_id = web_app.video_id(vid)

                    # Brand Kit roundtrip
                    saved = dash.save_brand_kit({**brand_kit.DEFAULT_BRAND_KIT, "channel_name": "Neon Pro"})
                    self.assertEqual(saved["brand_kit"]["channel_name"], "Neon Pro")
                    self.assertEqual(dash.brand_kit()["brand_kit"]["channel_name"], "Neon Pro")

                    # Visual card preview
                    preview = dash.preview_visual_card({"type": "stat", "label": "Win Rate", "metric": "92%"})
                    self.assertTrue(preview["data_url"].startswith("data:image/png;base64,"))

                    # Growth Pack & Pre-Flight
                    pack = dash.video_growth_pack(vid_id)
                    self.assertEqual(len(pack["title_variants"]), 5)
                    pf = dash.video_preflight(vid_id)
                    self.assertEqual(pf["status"], "pass")

                    # Enqueue Longform, Flywheel, Debate, Reply Short
                    lf_id = dash.enqueue_longform({"game": "Halo", "chapter_count": 4, "b_roll": [vid_id]})
                    fw_id = dash.enqueue_flywheel(vid_id, {"max_shorts": 3})
                    db_id = dash.enqueue_debate({"game": "Halo", "mode": "myth-vs-fact", "b_roll": [vid_id]})
                    rp_id = dash.enqueue_reply_short({"game": "Halo", "author": "@Fan", "comment_text": "Best weapon?", "b_roll": [vid_id]})
                    self.assertEqual(len({lf_id, fw_id, db_id, rp_id}), 4)

                    # Checkpoint Resume flow
                    with dash.db:
                        dash.db.execute("UPDATE jobs SET state='failed' WHERE id=?", (lf_id,))
                    job_checkpoints.JobCheckpoint(jobs_dir / lf_id, "longform").mark_completed("script_or_select", {})
                    resumed = dash.resume_job(lf_id)
                    self.assertTrue(resumed["has_checkpoint"])
                    jobs_list = {j["id"]: j for j in dash.jobs()}
                    self.assertEqual(jobs_list[lf_id]["state"], "queued")
                    self.assertTrue(jobs_list[lf_id]["checkpoint"]["has_checkpoint"])
                finally:
                    dash.close()

    def test_select_viral_clips_keeps_valid_non_overlapping_clips_under_50_percent_spread(self):
        # Reproduces real failure: 1867s source with 2 valid region clips spanning 702s (<924s).
        c1 = {
            "clip_id": 1, "start_sec": 550.0, "end_sec": 608.0, "timeline_quartile": 2,
            "intensity_z": 2.1, "event": "Audio peak", "event_sec": 552.0,
            "speech_words_per_min": 90, "transcript": "Nice clutch play!", "proposal_type": "audio",
        }
        c2 = {
            "clip_id": 2, "start_sec": 1252.0, "end_sec": 1310.0, "timeline_quartile": 3,
            "intensity_z": 2.4, "event": "Audio peak", "event_sec": 1254.0,
            "speech_words_per_min": 95, "transcript": "Boss defeated!", "proposal_type": "audio",
        }

        def make_plan(item):
            return shorts_agent.ClipSelectionPlan(
                detected_game_or_topic="Gaming",
                clips=[shorts_agent.ShortClipCandidate(
                    clip_id=item["clip_id"], start_sec=item["start_sec"], end_sec=item["end_sec"],
                    virality_score=85, hook_banner_text="INSANE CLUTCH MOMENT",
                    focal_pointer_label="WATCH", cta_overlay_text="LIKE - SUBSCRIBE - SHARE",
                    raw_title="Clutch Play", two_emojis="🔥🎮",
                    niche_tags=["Gaming", "Clutch", "Shorts"], reasoning="Strong hook and payoff.",
                )],
            )

        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=[c1, c2]),
            patch.object(shorts_agent, "_expand_highlight_candidates", side_effect=lambda cands, *_: cands),
            patch.object(
                shorts_agent, "_request_ollama_region_choice",
                side_effect=[shorts_agent.RegionClipChoice(clip_id=1), shorts_agent.RegionClipChoice(clip_id=2)],
            ),
            patch.object(
                shorts_agent, "_request_ollama_clip_plan",
                side_effect=[make_plan(c1), make_plan(c2)],
            ),
        ):
            plan = shorts_agent.select_viral_clips(1867.0, [], [], "", max_clips=2, selector="ollama")
        self.assertEqual([c.start_sec for c in plan.clips], [550.0, 1252.0])

    def test_karaoke_ass_and_playbook_ass_never_overlap_dialogue_timestamps(self):
        # Overlapping / rapid Whisper word timings like the real Gears E-Day longform run
        rapid_words = [
            {"word": "E", "start": 1.78, "end": 1.86},
            {"word": "-day", "start": 1.86, "end": 1.94},
            {"word": "hit", "start": 1.92, "end": 2.18},
            {"word": "the", "start": 2.18, "end": 2.30},
            {"word": "headlines.", "start": 2.30, "end": 2.62},
            {"word": "Next", "start": 2.62, "end": 2.90},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ass_16 = Path(tmp) / "lf.ass"
            longform_studio._write_karaoke_ass_16x9(rapid_words, ass_16)
            lines = [line for line in ass_16.read_text(encoding="utf-8-sig").splitlines() if line.startswith("Dialogue:")]
            self.assertGreaterEqual(len(lines), 5)
            prev_end = ""
            for line in lines:
                parts = line.split(",", 3)
                start_ts, end_ts = parts[1], parts[2]
                self.assertGreater(end_ts, start_ts)
                if prev_end:
                    self.assertGreaterEqual(start_ts, prev_end, f"Overlap found: {prev_end} > {start_ts}")
                prev_end = end_ts

            ass_9 = Path(tmp) / "short.ass"
            clip = shorts_agent.ShortClipCandidate(
                clip_id=1, start_sec=0.0, end_sec=10.0, virality_score=80,
                hook_banner_text="TEST HOOK", focal_pointer_label="TEST",
                cta_overlay_text="CTA", raw_title="Title", two_emojis="🔥🎮",
                niche_tags=["A", "B", "C"], reasoning="Test",
            )
            shorts_agent.build_playbook_ass(clip, rapid_words, ass_9, "Arial", include_playbook_overlays=False)
            short_lines = [line for line in ass_9.read_text(encoding="utf-8").splitlines() if line.startswith("Dialogue:")]
            prev_end = ""
            for line in short_lines:
                parts = line.split(",", 3)
                start_ts, end_ts = parts[1], parts[2]
                self.assertGreater(end_ts, start_ts)
                if prev_end:
                    self.assertGreaterEqual(start_ts, prev_end)
                prev_end = end_ts

    def test_flywheel_uses_clean_master_and_disables_duplicate_watermark(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            job_dir = root / "lf_job"
            shorts_ready = job_dir / "shorts_ready"
            shorts_ready.mkdir(parents=True)
            lf_mp4 = shorts_ready / "longform_test.mp4"
            lf_mp4.write_bytes(b"captioned")
            clean_mp4 = job_dir / "raw_stitched_16x9.mp4"
            clean_mp4.write_bytes(b"clean")
            lf_mp4.with_suffix(".sources.json").write_text(
                json.dumps({
                    "format": "longform-16x9",
                    "game": "Gears",
                    "title": "Gears Breakdown",
                    "broll_has_watermark": True,
                    "captions_burned": True,
                    "chapters": [{"chapter": 1, "title": "Opening", "start_sec": 0.0, "end_sec": 30.0}],
                }),
                encoding="utf-8",
            )
            out_dir = root / "fw_job"
            rendered = out_dir / "shorts_ready" / "short_1.mp4"

            def fake_render(source, clip, words, *args, **kwargs):
                rendered.parent.mkdir(parents=True, exist_ok=True)
                rendered.write_bytes(b"mp4")
                return rendered

            with (
                patch.object(shorts_agent, "get_video_duration", return_value=60.0),
                patch.object(shorts_agent, "transcribe_video_words", return_value=[{"word": "hi", "start": 0.5, "end": 1.0}]),
                patch.object(shorts_agent, "ensure_assets", return_value=("Arial", root / "h.wav", root / "c.wav")),
                patch.object(shorts_agent, "render_vertical_short", side_effect=fake_render) as render_mock,
            ):
                longform_studio.extract_flywheel_shorts(lf_mp4, out_dir, max_shorts=1, include_captions=True)

            self.assertEqual(render_mock.call_args.args[0], clean_mp4)
            self.assertTrue(render_mock.call_args.kwargs["include_captions"])
            self.assertEqual(render_mock.call_args.kwargs["brand_kit_data"]["watermark_position"], "off")
            self.assertEqual(render_mock.call_args.kwargs["caption_margin_v"], 500)

    def test_ollama_region_choice_defaults_to_fast_mode_and_supports_thinking_opt_in(self):
        with (
            patch.dict("os.environ", {}, clear=False),
            patch.object(shorts_agent, "_request_ollama_json", return_value='{"clip_id": 2}') as req,
        ):
            import os
            os.environ.pop("OLLAMA_THINK", None)
            choice = shorts_agent._request_ollama_region_choice("pick best")
        self.assertEqual(choice.clip_id, 2)
        self.assertFalse(req.call_args.kwargs["think"])
        self.assertEqual(req.call_args.kwargs["num_ctx"], 4096)
        self.assertEqual(req.call_args.kwargs["num_predict"], 512)
        self.assertIs(req.call_args.kwargs["response_schema"], shorts_agent.RegionClipChoice)

        with (
            patch.dict("os.environ", {"OLLAMA_THINK": "true"}),
            patch.object(shorts_agent, "_request_ollama_json", return_value='{"clip_id": null}') as req_deep,
        ):
            choice_deep = shorts_agent._request_ollama_region_choice("pick best")
        self.assertIsNone(choice_deep.clip_id)
        self.assertTrue(req_deep.call_args.kwargs["think"])
        self.assertEqual(req_deep.call_args.kwargs["num_ctx"], 12288)

    def test_storage_cleanup_deletes_only_checked_selected_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            cache = output / "source_cache"
            cache.mkdir(parents=True)
            keep_file = cache / "keep.mp4"
            drop_file = cache / "drop.mp4"
            keep_file.write_bytes(b"1234")
            drop_file.write_bytes(b"12345678")
            with (
                patch.object(job_process, "_create_group", return_value=Mock()),
                patch.object(web_app, "OUTPUT", output),
                patch.object(web_app, "JOBS_DIR", output / "web_jobs"),
                patch.object(web_app, "WEB_DIR", output / "web"),
            ):
                dash = web_app.Dashboard(output / "web" / "test.sqlite3", start_workers=False)
                try:
                    preview = dash.cleanup_storage({
                        "targets": ["source_cache"], "older_than_days": 0, "dry_run": True,
                    })
                    self.assertEqual(preview["files"], 2)
                    result = dash.cleanup_storage({
                        "targets": ["source_cache"],
                        "older_than_days": 0,
                        "dry_run": False,
                        "selected_files": ["source_cache/drop.mp4"],
                    })
                    self.assertEqual(result["files"], 1)
                    self.assertTrue(keep_file.exists())
                    self.assertFalse(drop_file.exists())
                finally:
                    dash.close()


if __name__ == "__main__":
    unittest.main()
