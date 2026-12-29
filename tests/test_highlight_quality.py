import unittest
import sys
import json
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import shorts_agent
from review_validation import example_for_clip, validate_approval
from PIL import Image, ImageFont


def candidate(clip_id, start):
    return {
        "clip_id": clip_id, "start_sec": start, "end_sec": start + 58,
        "timeline_quartile": clip_id, "intensity_z": 1.0, "event": "audio peak",
        "event_sec": start + 2, "transcript": "The gears of war battle continues.",
    }


def clip(item):
    return shorts_agent.ShortClipCandidate(
        clip_id=item["clip_id"], start_sec=item["start_sec"], end_sec=item["end_sec"],
        virality_score=80, hook_banner_text="WATCH THIS MOMENT", focal_pointer_label="MOMENT",
        cta_overlay_text="LIKE", raw_title="Gaming Moment", two_emojis="🔥🎮",
        niche_tags=["gaming", "battle", "action"], reasoning="A tense moment.",
    )


class HighlightQualityTests(unittest.TestCase):
    def setUp(self):
        self.candidates = [candidate(i + 1, start) for i, start in enumerate((50, 280, 530, 800))]

    def test_transcript_cache_is_shared_by_file_content_across_job_folders(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "job-a" / "gameplay.mp4"
            second = root / "job-b" / "renamed.mp4"
            first.parent.mkdir()
            second.parent.mkdir()
            first.write_bytes(b"same-source-video")
            second.write_bytes(b"same-source-video")
            word = Mock(word="hello")
            word.start = 1.0
            word.end = 1.5
            segment = Mock(text="hello", words=[word])
            model = Mock()
            model.transcribe.return_value = ([segment], None)
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch.object(shorts_agent, "WhisperModel", return_value=model),
            ):
                initial = shorts_agent.transcribe_video_words(first, "tiny")
                reused = shorts_agent.transcribe_video_words(second, "tiny")

            self.assertEqual(initial, reused)
            model.transcribe.assert_called_once()
            cache_files = list((root / "output" / "analysis_cache").rglob("transcript-words-*.json"))
            self.assertEqual(len(cache_files), 1)

    def test_audio_peak_cache_reuses_analysis_and_validates_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            source.write_bytes(b"source")
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch.object(shorts_agent, "_video_has_audio", return_value=True),
                patch.object(
                    shorts_agent.subprocess,
                    "check_output",
                    return_value=(np.ones(8000 * 12, dtype=np.int16) * 1000).tobytes(),
                ) as ffmpeg,
            ):
                peaks = shorts_agent.analyze_audio_energy_spikes(source, 2)
                cache_path = shorts_agent._analysis_cache_path(
                    source, "audio-peaks", "v1:top_k=2"
                )
                cache_path.write_text("{}", encoding="utf-8")
                reread = shorts_agent.analyze_audio_energy_spikes(source, 2)

            self.assertEqual(peaks, reread)
            self.assertEqual(ffmpeg.call_count, 2)

    def test_candidate_windows_honor_requested_duration_and_source_bounds(self):
        for duration in (15, 30, 180):
            with self.subTest(duration=duration):
                windows = shorts_agent._build_candidate_windows(
                    360, [], [{"second": 359, "intensity_z": 3}], 8, duration,
                )
                self.assertTrue(windows)
                for window in windows:
                    self.assertAlmostEqual(window["end_sec"] - window["start_sec"], duration)
                    self.assertGreaterEqual(window["start_sec"], 0)
                    self.assertLessEqual(window["end_sec"], 360)
        with self.assertRaisesRegex(RuntimeError, "too short"):
            shorts_agent._build_candidate_windows(29, [], [], 4, 30)
        with self.assertRaises(ValueError):
            shorts_agent._build_candidate_windows(100, [], [], 4, 14)

    def test_custom_duration_survives_selection_and_records_evidence(self):
        windows = shorts_agent._build_candidate_windows(
            180, [], [{"second": 20, "intensity_z": 2}], 4, 30,
        )
        selected = windows[0]
        metadata = clip(selected)
        metadata.end_sec = selected["end_sec"]
        examples = []
        with (
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=selected["clip_id"])) as picker,
            patch.object(shorts_agent, "_request_ollama_clip_plan",
                         return_value=shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[metadata])),
        ):
            result = shorts_agent.select_viral_clips(180, [], [{"second": 20, "intensity_z": 2}], "",
                                                     max_clips=1, training_examples=examples, clip_duration=30)
        self.assertAlmostEqual(result.clips[0].end_sec - result.clips[0].start_sec, 30)
        self.assertEqual(
            {key: examples[0]["candidate"][key] for key in selected}, selected,
        )
        self.assertNotIn("52-68", picker.call_args.args[0])

    def test_story_structure_guides_candidate_selection_without_inventing_visuals(self):
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates[:1]),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as picker,
        ):
            result = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1,
                                                     story_structure="seamless-loop")
        self.assertEqual(result.clips, [])
        prompt = picker.call_args.args[0]
        self.assertIn("STORY STRUCTURE (seamless-loop)", prompt)
        self.assertIn("not visually inspected", prompt)
        self.assertIn("return null", prompt)

    def test_dialogue_candidate_can_be_proposed_away_from_audio_peaks(self):
        words = [{"word": word, "start": 210 + index, "end": 210.5 + index}
                 for index, word in enumerate(("look", "at", "this", "secret", "passage"))]
        peaks = [{"second": 30, "intensity_z": 4.0}]
        initial = shorts_agent._build_candidate_windows(400, words, peaks, max_candidates=2)
        candidates = shorts_agent._expand_highlight_candidates(initial, 400, words, peaks, None, 12)
        dialogue = [item for item in candidates if item["proposal_type"] == "dialogue"]
        self.assertTrue(any(item["start_sec"] <= 210 <= item["end_sec"] for item in dialogue))
        self.assertTrue(any(item["intensity_z"] == 0 for item in dialogue))
        self.assertEqual(len({item["clip_id"] for item in candidates}), len(candidates))

    def test_audio_alone_is_not_presented_as_proof_of_action(self):
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates[:1]),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as picker,
        ):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1)
        prompt = picker.call_args.args[0]
        self.assertIn("not evidence that an action", prompt)
        self.assertNotIn("is valid evidence of an action peak", prompt)

    def test_visual_observation_reaches_selector_and_saved_evidence(self):
        selected = self.candidates[0]
        examples = []
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=[selected]),
            patch("visual_analysis.analyze", return_value={1: "Character near a doorway"}),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=1)) as picker,
            patch.object(shorts_agent, "_request_ollama_clip_plan",
                         return_value=shorts_agent.ClipSelectionPlan(detected_game_or_topic="Game", clips=[clip(selected)])),
        ):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1, visual_provider="ollama",
                                            source_video=Path("video.mp4"), training_examples=examples)
        self.assertIn("Character near a doorway", picker.call_args.args[0])
        self.assertEqual(examples[0]["candidate"]["visual_observation"], "Character near a doorway")

    def test_visual_budget_keeps_unsampled_candidates_and_evidence(self):
        windows = [dict(candidate(i + 1, i * 70), proposal_type="timeline") for i in range(5)]
        rejected = []
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=windows),
            patch("visual_analysis.analyze", return_value={1: "A doorway"}) as analyze,
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as picker,
        ):
            result = shorts_agent.select_viral_clips(
                1000, [], [], "", max_clips=1, visual_provider="ollama",
                visual_candidate_limit=2, source_video=Path("synthetic.mp4"), rejected_candidates=rejected,
            )
        self.assertEqual(result.clips, [])
        self.assertEqual(len(analyze.call_args.args[1]), 2)
        choices = json.loads(picker.call_args.args[0].split("CANDIDATES: ", 1)[1].splitlines()[0])
        self.assertEqual(len(choices), 5)
        self.assertEqual(choices[0]["visual_observation"], "A doorway")
        self.assertIsNone(choices[-1]["visual_observation"])
        self.assertEqual(len(rejected), 5)

    def test_sequence_evidence_reaches_selection_and_saved_review_context(self):
        selected = self.candidates[0]
        sequence = {"beginning": "A doorway", "middle": "A character", "end": "A wall",
                    "possible_format": "uncertain", "evidence": "Outcome unclear"}
        examples = []
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=[selected]),
            patch("visual_analysis.analyze_sequence", return_value={1: sequence}) as analyze,
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=1)) as picker,
            patch.object(shorts_agent, "_request_ollama_clip_plan",
                         return_value=shorts_agent.ClipSelectionPlan(detected_game_or_topic="Game", clips=[clip(selected)])),
        ):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1, visual_provider="ollama",
                                            source_video=Path("video.mp4"), training_examples=examples,
                                            sequence_analysis=True)
        analyze.assert_called_once()
        self.assertIn("Outcome unclear", picker.call_args.args[0])
        self.assertEqual(examples[0]["candidate"]["sequence_observation"], sequence)
        with self.assertRaisesRegex(ValueError, "requires a visual analysis provider"):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1, sequence_analysis=True)

    def test_full_video_scan_proposals_reach_selection_and_review(self):
        observation = {"beginning": "Characters", "middle": "Room", "end": "Door",
                       "possible_format": "rescue", "evidence": "Two characters are visible"}
        suggestion = {"start_sec": 90, "end_sec": 100, "observation": observation}
        rejected = []
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates[:1]),
            patch("visual_analysis.scan_full_video", return_value=[suggestion]) as scan,
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as picker,
        ):
            shorts_agent.select_viral_clips(
                1000, [], [], "", max_clips=1, source_video=Path("video.mp4"),
                full_video_scan=True, rejected_candidates=rejected)
        scan.assert_called_once()
        self.assertIn("Two characters are visible", picker.call_args.args[0])
        self.assertIn("not confirmed actions or outcomes", picker.call_args.args[0])
        self.assertTrue(any(item.get("event_scan_observation") == suggestion for item in rejected))
        with self.assertRaisesRegex(ValueError, "requires a source video"):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1, full_video_scan=True)

    def test_motion_changes_are_bounded_and_not_described_as_action(self):
        frame = np.zeros(96 * 54, dtype=np.uint8)
        frames = np.concatenate((frame, frame + 255, frame + 255, frame + 128))
        with patch.object(shorts_agent.subprocess, "run", return_value=Mock(stdout=frames.tobytes())):
            peaks = shorts_agent._detect_motion_peaks(Path("synthetic.mp4"), 8, 2, 4)
        self.assertEqual([item["second"] for item in peaks], [2, 6])
        proposals = shorts_agent._motion_highlight_candidates(8, [], [], 2, peaks, 1)
        self.assertTrue(all(0 <= item["start_sec"] < item["end_sec"] <= 8 for item in proposals))
        self.assertTrue(all(item["proposal_type"] == "motion" and not item["event"] for item in proposals))
        with patch.object(shorts_agent.subprocess, "run",
                          return_value=Mock(stdout=np.tile(frame, 4).tobytes())):
            self.assertEqual(shorts_agent._detect_motion_peaks(Path("static.mp4"), 8, 2, 4), [])

    def test_rejected_windows_require_explicit_review_and_preserve_distinct_evidence(self):
        windows = [dict(candidate(1, 50), proposal_type="motion", motion_strength=0.4)]
        rejected = []
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=windows),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)),
        ):
            automatic = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1)
            review = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=1,
                                                     rejected_candidates=rejected)
        self.assertEqual(automatic.clips, [])
        self.assertEqual(review.clips, [])
        examples = []
        shorts_agent._add_rejected_review_candidates(review, rejected, examples, 1000)
        self.assertTrue(examples[0]["manual_review"])
        self.assertEqual(examples[0]["candidate"]["motion_strength"], 0.4)
        self.assertEqual(review.clips[0].raw_title, "Gameplay Moment")
        competing = [{"start_sec": 50, "candidate": {"event": "AI"}}] + examples
        self.assertIs(example_for_clip(competing, review.clips[0].clip_id, 50), examples[0])
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source.mp4"
            source.write_bytes(b"synthetic")
            with patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir):
                shorts_agent._save_highlight_review(source, [], review, examples, 1, 1000)
                with self.assertRaisesRegex(RuntimeError, "Select at least one"):
                    shorts_agent._load_highlight_review()
                path = Path(temp_dir) / "highlight_review.json"
                data = json.loads(path.read_text(encoding="utf-8"))
                data["approved_ids"] = [review.clips[0].clip_id]
                path.write_text(json.dumps(data), encoding="utf-8")
                _, _, approved, _ = shorts_agent._load_highlight_review()
                self.assertEqual([item.clip_id for item in approved.clips], data["approved_ids"])

    def test_review_approval_rejects_overlap_limits_and_out_of_bounds(self):
        clips = [
            {"clip_id": 1, "start_sec": 0, "end_sec": 30},
            {"clip_id": 2, "start_sec": 20, "end_sec": 50},
            {"clip_id": 3, "start_sec": 60, "end_sec": 90},
        ]
        data = {"plan": {"clips": clips}, "max_clips": 2, "source_duration": 90}
        validate_approval(data, [1, 3])
        for selected in ([1, 2], [1, 2, 3], [4], [1, 1], [True], []):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                validate_approval(data, selected)
        data["source_duration"] = 89
        with self.assertRaisesRegex(ValueError, "timestamps"):
            validate_approval(data, [3])
        clips[0].pop("end_sec")
        with self.assertRaisesRegex(ValueError, "timestamps"):
            validate_approval(data, [1])
        clips[0]["end_sec"] = 30
        legacy = {"plan": {"clips": clips[:2]}}
        validate_approval(legacy, [1])

    def test_all_rejected_review_resumes_only_explicitly_approved_candidate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            output = root / "clip.mp4"
            with (
                patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir),
                patch.object(shorts_agent, "verify_system_tools"),
                patch.object(shorts_agent, "ensure_assets", return_value=("font", None, None)),
                patch.object(shorts_agent, "fetch_live_internet_trends", return_value=""),
                patch.object(shorts_agent, "fetch_channel_analytics_context", return_value=""),
                patch.object(shorts_agent, "resolve_source_video", return_value=source),
                patch.object(shorts_agent, "get_video_duration", return_value=1000),
                patch.object(shorts_agent, "analyze_audio_energy_spikes", return_value=[]),
                patch.object(shorts_agent, "transcribe_video_words", return_value=[]),
                patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates[:2]),
                patch.object(shorts_agent, "_request_ollama_region_choice",
                             return_value=shorts_agent.RegionClipChoice(clip_id=None)),
                patch.object(shorts_agent, "render_vertical_short", return_value=output) as render,
                patch.object(shorts_agent, "print_playbook_checklist"),
            ):
                argv = ["shorts_agent.py", "--source", str(source), "--max-clips", "1",
                        "--review-before-render"]
                with patch.object(sys, "argv", argv):
                    shorts_agent.main()
                render.assert_not_called()
                path = root / "highlight_review.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                self.assertIsNone(record["approved_ids"])
                self.assertTrue(all(item["manual_review"] for item in record["examples"]))
                self.assertEqual(len(record["plan"]["clips"]), 2)
                record["approved_ids"] = [2]
                path.write_text(json.dumps(record), encoding="utf-8")
                with patch.object(sys, "argv", ["shorts_agent.py", "--source", str(source),
                                               "--resume-reviewed-highlights"]):
                    shorts_agent.main()
                self.assertEqual(render.call_count, 1)
                self.assertEqual(render.call_args.args[1].clip_id, 2)
                manifest = json.loads(output.with_suffix(".highlight.json").read_text(encoding="utf-8"))
                self.assertTrue(manifest["selection_example"]["manual_review"])
                self.assertEqual(manifest["selection_evidence"]["clip_id"], 2)

    def test_semantic_discovery_proposes_transcript_moments_and_checks_timestamps(self):
        words = [{"word": word, "start": 210 + index, "end": 210.5 + index}
                 for index, word in enumerate(("look", "at", "this", "secret", "passage"))]
        payload = '{"moments":[{"start_sec":210,"end_sec":214,"reason":"A discovery"}]}'
        with patch.object(shorts_agent, "_request_ollama_json", return_value=payload) as model:
            found = shorts_agent._discover_transcript_candidates(400, words, [], "ollama", 30, 7)
        self.assertEqual(found[0]["clip_id"], 7)
        self.assertEqual(found[0]["proposal_type"], "semantic")
        self.assertEqual(found[0]["start_sec"], 210)
        self.assertEqual(found[0]["end_sec"], 240)
        self.assertIn("secret", model.call_args.args[0])
        payload = '{"moments":[{"start_sec":350,"end_sec":360,"reason":"invented"}]}'
        with patch.object(shorts_agent, "_request_ollama_json", return_value=payload):
            found = shorts_agent._discover_transcript_candidates(
                400, words, [], "ollama", 30, 7
            )
        self.assertEqual(found, [])

    def test_semantic_discovery_clamps_small_chunk_boundary_errors(self):
        words = [
            {"word": "Look.", "start": 1, "end": 2},
            {"word": "secret", "start": 299, "end": 299.5},
        ]
        payload = json.dumps({"moments": [
            {"start_sec": -1, "end_sec": 5, "reason": "Opening setup"},
            {"start_sec": 299, "end_sec": 301, "reason": "Boundary payoff"},
        ]})
        with patch.object(shorts_agent, "_request_ollama_json", return_value=payload):
            found = shorts_agent._discover_transcript_candidates(
                360, words, [], "ollama", 30, 1
            )
        self.assertEqual(len(found), 2)
        self.assertEqual([item["start_sec"] for item in found], [0, 299])

    def test_semantic_moments_fit_and_prefer_a_natural_speech_boundary(self):
        words = [
            {"word": "Before.", "start": 80, "end": 81},
            {"word": "Setup", "start": 82, "end": 83},
            {"word": "payoff", "start": 105, "end": 106},
        ]
        payload = json.dumps({"moments": [
            {"start_sec": 90, "end_sec": 106, "reason": "A story"},
            {"start_sec": 80, "end_sec": 115, "reason": "Too long"},
        ]})
        with patch.object(shorts_agent, "_request_ollama_json", return_value=payload):
            found = shorts_agent._discover_transcript_candidates(300, words, [], "ollama", 30, 1)
        self.assertEqual(len(found), 1)
        self.assertEqual((found[0]["start_sec"], found[0]["end_sec"]), (82, 112))
        self.assertLessEqual(found[0]["start_sec"], 90)
        self.assertGreaterEqual(found[0]["end_sec"], 106)

    def test_candidate_limit_samples_both_types_across_region_and_keeps_edge(self):
        ordinary = [dict(candidate(i + 1, i * 5), proposal_type="timeline") for i in range(10)]
        ordinary.append(dict(candidate(11, 920), proposal_type="timeline"))
        semantic = [dict(candidate(i + 20, i * 5), proposal_type="semantic") for i in range(10)]
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=ordinary),
            patch.object(shorts_agent, "_discover_transcript_candidates", return_value=semantic),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as picker,
        ):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=2, semantic_discovery=True)
        prompts = [call.args[0] for call in picker.call_args_list]
        self.assertEqual(len(prompts), 2)
        first = json.loads(prompts[0].split("CANDIDATES: ", 1)[1].splitlines()[0])
        self.assertEqual(len(first), 8)
        self.assertEqual({item["clip_id"] for item in first} & {1, 10, 20, 29}, {1, 10, 20, 29})
        second = json.loads(prompts[1].split("CANDIDATES: ", 1)[1].splitlines()[0])
        self.assertEqual([item["clip_id"] for item in second], [11])

    def test_cli_cloud_vision_requires_explicit_frame_consent(self):
        with (
            patch.object(sys, "argv", ["shorts_agent.py", "--source", "test.mp4", "--visual-analysis", "openai"]),
            patch.object(shorts_agent, "verify_system_tools") as tools,
            self.assertRaises(SystemExit) as error,
        ):
            shorts_agent.main()
        self.assertEqual(error.exception.code, 2)
        tools.assert_not_called()

    def test_cli_full_video_scan_requires_review(self):
        with (
            patch.object(sys, "argv", ["shorts_agent.py", "--source", "test.mp4", "--full-video-scan"]),
            patch.object(shorts_agent, "verify_system_tools") as tools,
            self.assertRaises(SystemExit) as error,
        ):
            shorts_agent.main()
        self.assertEqual(error.exception.code, 2)
        tools.assert_not_called()

    def test_antigravity_connectivity_cli_sends_only_generic_probe(self):
        with (
            patch.object(sys, "argv", ["shorts_agent.py", "--antigravity-test"]),
            patch.object(shorts_agent, "_request_agent_model",
                         return_value=shorts_agent.ProviderProbeResult(status="ok")) as request,
            patch.object(shorts_agent, "verify_system_tools") as tools,
        ):
            shorts_agent.main()
        self.assertEqual(request.call_args.args[1], "antigravity")
        self.assertEqual(request.call_args.args[0], 'Return exactly this JSON object: {"status":"ok"}.')
        tools.assert_not_called()

    def test_review_resume_renders_only_approved_clips_without_reanalysis(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            plan = shorts_agent.ClipSelectionPlan(
                detected_game_or_topic="Game", clips=[clip(self.candidates[0]), clip(self.candidates[1])]
            )
            with patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir):
                shorts_agent._save_highlight_review(source, [], plan, [])
                path = root / "highlight_review.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["approved_ids"] = [2]
                path.write_text(json.dumps(record), encoding="utf-8")
                argv = ["shorts_agent.py", "--source", str(source), "--selector", "ollama",
                        "--resume-reviewed-highlights"]
                with (
                    patch.object(sys, "argv", argv),
                    patch.object(shorts_agent, "verify_system_tools"),
                    patch.object(shorts_agent, "ensure_assets", return_value=("font", None, None)),
                    patch.object(shorts_agent, "fetch_live_internet_trends") as trends,
                    patch.object(shorts_agent, "select_viral_clips") as select,
                    patch.object(shorts_agent, "render_vertical_short", return_value=root / "clip.mp4") as render,
                    patch.object(shorts_agent, "print_playbook_checklist"),
                ):
                    shorts_agent.main()
                trends.assert_not_called()
                select.assert_not_called()
                self.assertEqual(render.call_count, 1)
                self.assertEqual(render.call_args.args[1].clip_id, 2)
                source.write_bytes(b"changed source")
                with self.assertRaisesRegex(RuntimeError, "source video changed"):
                    shorts_agent._load_highlight_review()

    def test_review_resume_uses_edited_bounds_and_discards_stale_claims(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            selected = clip(self.candidates[0])
            selected.raw_title = "Specific Claim"
            evidence = {"clip_id": 1, "start_sec": 50, "end_sec": 108, "event": "original cue"}
            examples = [{"start_sec": 50, "candidate": evidence, "selection_prompt": "old prompt",
                         "metadata_prompt": "old metadata", "selection_response": "{}", "metadata_response": "{}"}]
            with patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir):
                shorts_agent._save_highlight_review(source, [], shorts_agent.ClipSelectionPlan(
                    detected_game_or_topic="Game", clips=[selected]), examples, 1, 1000)
                path = root / "highlight_review.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["approved_ids"] = [1]
                record["approved_edits"] = [{"clip_id": 1, "start_sec": 60, "end_sec": 90}]
                path.write_text(json.dumps(record), encoding="utf-8")
                _, _, plan, saved_examples = shorts_agent._load_highlight_review()
                self.assertEqual((plan.clips[0].start_sec, plan.clips[0].end_sec), (60, 90))
                self.assertEqual(plan.clips[0].raw_title, "Gameplay Moment")
                example = example_for_clip(saved_examples, 1, 60)
                self.assertTrue(example["manual_edit"])
                self.assertTrue(example["candidate"]["creator_adjusted"])
                self.assertNotIn("selection_prompt", example)
                record["approved_edits"][0]["end_sec"] = 1001
                path.write_text(json.dumps(record), encoding="utf-8")
                with self.assertRaisesRegex(RuntimeError, "timestamps"):
                    shorts_agent._load_highlight_review()

    def test_review_resume_creates_variant_without_reusing_stale_metadata(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            selected = clip(self.candidates[0])
            examples = [{"start_sec": 50, "candidate": {"event": "old cue"},
                         "selection_prompt": "old prompt", "selection_response": "{}",
                         "metadata_prompt": "old metadata", "metadata_response": "{}"}]
            with patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir):
                shorts_agent._save_highlight_review(source, [], shorts_agent.ClipSelectionPlan(
                    detected_game_or_topic="Game", clips=[selected]), examples, 2, 1000)
                path = root / "highlight_review.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["approved_ids"] = [1]
                record["approved_variants"] = [{"clip_id": 1, "start_sec": 65, "end_sec": 100}]
                path.write_text(json.dumps(record), encoding="utf-8")
                _, _, plan, saved_examples = shorts_agent._load_highlight_review()
                self.assertEqual([(item.clip_id, item.start_sec, item.end_sec) for item in plan.clips],
                                 [(1, 50, 108), (2, 65, 100)])
                variant = plan.clips[1]
                self.assertEqual(variant.raw_title, "Gameplay Moment")
                example = example_for_clip(saved_examples, 2, 65)
                self.assertEqual(example["variant_of"], 1)
                self.assertTrue(example["candidate"]["creator_adjusted"])
                self.assertNotIn("selection_prompt", example)

    def test_result_first_variant_requires_valid_split_and_survives_review(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            with patch.object(shorts_agent, "WEB_JOB_DIR", directory):
                shorts_agent._save_highlight_review(source, [], shorts_agent.ClipSelectionPlan(
                    detected_game_or_topic="Game", clips=[clip(self.candidates[0])]), [], 2, 1000)
                path = root / "highlight_review.json"
                record = json.loads(path.read_text(encoding="utf-8"))
                record["approved_ids"] = [1]
                variant = {"clip_id": 1, "start_sec": 50, "end_sec": 108,
                           "mode": "result-first", "split_sec": 95}
                record["approved_variants"] = [variant]
                for bad_split in (50, 107, True, float("nan")):
                    variant["split_sec"] = bad_split
                    with self.assertRaisesRegex(ValueError, "split"):
                        validate_approval(record, [1])
                variant["split_sec"] = 95
                path.write_text(json.dumps(record), encoding="utf-8")
                _, _, plan, examples = shorts_agent._load_highlight_review()
                example = example_for_clip(examples, plan.clips[1].clip_id, 50)
                self.assertEqual(example["story_edit"], {"mode": "result-first", "split_sec": 95})
                self.assertEqual(plan.clips[1].raw_title, "Gameplay Moment")

    def test_result_first_render_builds_ordered_audio_video_and_caption_filters(self):
        for has_audio in (False, True):
            with self.subTest(has_audio=has_audio), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                captured = []
                def fake_run(command, **kwargs):
                    captured.append(command)
                    if "-frames:v" in command:
                        Image.new("RGB", (1280, 720)).save(command[-1])
                    else:
                        Path(command[-1]).write_bytes(b"video")
                with (
                    patch.object(shorts_agent, "ASSETS_DIR", root),
                    patch.object(shorts_agent, "OUTPUT_DIR", root),
                    patch.object(shorts_agent, "SHORTS_DIR", root),
                    patch.object(shorts_agent, "_video_has_audio", return_value=has_audio),
                    patch.object(shorts_agent, "validate_short_export"),
                    patch.object(shorts_agent.subprocess, "run", side_effect=fake_run),
                ):
                    item = clip(candidate(1, 0))
                    shorts_agent.render_vertical_short(
                        root / "source.mp4", item,
                        [{"word": "first", "start": 2, "end": 3},
                         {"word": "later", "start": 32, "end": 33}],
                        "Arial", root / "hook.wav", root / "cta.wav",
                        include_captions=True, result_first_at=30)
                command = captured[-1]
                filters = command[command.index("-filter_complex") + 1]
                self.assertIn("[vlater][vearlier]concat", filters)
                self.assertEqual("[alater][aearlier]concat" in filters, has_audio)
                self.assertEqual("apad,asplit=2" in filters, has_audio)
                self.assertIn("subtitles=filename=", filters)
                self.assertIn("loudnorm=I=-14:LRA=7:TP=-1.5", filters)
                self.assertIn("scale=270:480", filters)
                self.assertIn("boxblur=6:1", filters)
                self.assertNotIn("gblur=sigma=18", filters)

    def test_video_encoder_prefers_working_qsv_and_falls_back_to_cpu(self):
        encoders = Mock(stdout=" V..... h264_qsv Intel Quick Sync", returncode=0)
        success = Mock(returncode=0)
        with (
            patch.object(shorts_agent, "VIDEO_ENCODER", "libx264"),
            patch.object(shorts_agent.subprocess, "run", side_effect=[encoders, success]),
        ):
            self.assertEqual(shorts_agent.detect_video_encoder(), "h264_qsv")
            self.assertIn("-c:v", shorts_agent._video_encoder_args())
            self.assertIn("h264_qsv", shorts_agent._video_encoder_args())

        unavailable = Mock(stdout=" V..... libx264 H.264", returncode=0)
        with (
            patch.object(shorts_agent, "VIDEO_ENCODER", "libx264"),
            patch.object(shorts_agent.subprocess, "run", return_value=unavailable),
        ):
            self.assertEqual(shorts_agent.detect_video_encoder(), "libx264")

    def test_result_first_caption_timings_follow_the_reordered_footage(self):
        item = clip(candidate(1, 0))
        words = [{"word": "first", "start": 2, "end": 3},
                 {"word": "cut", "start": 29.5, "end": 30.5},
                 {"word": "later", "start": 32, "end": 33}]
        result = shorts_agent._caption_words(words, item, 58, 30)
        self.assertEqual([(word["word"], word["start"], word["end"]) for word in result],
                         [("CUT", 0, 0.5), ("LATER", 2, 3),
                          ("FIRST", 30, 31), ("CUT", 57.5, 58)])

    def test_unknown_story_structure_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown story structure"):
            shorts_agent.select_viral_clips(100, [], [], "", story_structure="unknown")

    def test_export_validation_checks_streams_profile_and_duration(self):
        data = {
            "format": {"duration": "58.04"},
            "streams": [
                {"codec_type": "video", "codec_name": "h264", "width": 1080,
                 "height": 1920, "pix_fmt": "yuv420p"},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        }
        with patch.object(shorts_agent.subprocess, "run") as probe:
            probe.return_value.stdout = json.dumps(data)
            shorts_agent.validate_short_export(Path("clip.partial.mp4"), 58.0)
            for change in ("missing_audio", "wrong_size", "short_duration", "over_limit", "bad_json"):
                with self.subTest(change=change):
                    modified = json.loads(json.dumps(data))
                    if change == "missing_audio":
                        modified["streams"].pop()
                    elif change == "wrong_size":
                        modified["streams"][0]["width"] = 720
                    elif change == "short_duration":
                        modified["format"]["duration"] = "55"
                    elif change == "over_limit":
                        modified["format"]["duration"] = "180.01"
                    probe.return_value.stdout = "{" if change == "bad_json" else json.dumps(modified)
                    with self.assertRaises(RuntimeError):
                        shorts_agent.validate_short_export(
                            Path("clip.partial.mp4"), 180.0 if change == "over_limit" else 58.0,
                        )

    def test_invalid_highlight_is_not_published(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            assets, output = root / "assets", root / "output"
            assets.mkdir()
            output.mkdir()

            def fake_run(command, **kwargs):
                if "-frames:v" in command:
                    Image.new("RGB", (1280, 720)).save(command[-1])
                else:
                    Path(command[-1]).write_bytes(b"x" * 100_001)

            with (
                patch.object(shorts_agent, "ASSETS_DIR", assets),
                patch.object(shorts_agent, "OUTPUT_DIR", output),
                patch.object(shorts_agent, "SHORTS_DIR", output),
                patch.object(shorts_agent, "_video_has_audio", return_value=True),
                patch.object(shorts_agent, "validate_short_export", side_effect=RuntimeError("invalid export")),
                patch.object(shorts_agent.subprocess, "run", side_effect=fake_run),
            ):
                with self.assertRaisesRegex(RuntimeError, "invalid export"):
                    shorts_agent.render_vertical_short(
                        root / "source.mp4", clip(candidate(1, 0)), [], "Arial",
                        assets / "hook.wav", assets / "cta.wav",
                    )
            self.assertEqual(list(output.glob("*.mp4")), [])

    def test_text_overlay_fits_long_labels_inside_safe_width(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "overlay.png"
            shorts_agent._make_text_overlay(
                path, "A VERY LONG MODEL GENERATED HOOK THAT SHOULD NOT BE CUT OFF",
                ImageFont.load_default(), 74, (255, 240, 0, 255), 240, width=400,
            )
            with Image.open(path) as image:
                bounds = image.getchannel("A").getbbox()
            self.assertIsNotNone(bounds)
            self.assertLessEqual(bounds[2] - bounds[0], 400)
            self.assertGreater(bounds[0], 0)
            self.assertLess(bounds[2], 1080)

    def test_cta_asset_is_regenerated_with_readable_separators(self):
        with tempfile.TemporaryDirectory() as directory:
            assets = Path(directory)
            for name in ("sfx_hook.wav", "sfx_cta.wav"):
                (assets / name).touch()
            overlay = assets / "overlay_cta.png"
            overlay.write_bytes(b"old broken overlay")
            with (
                patch.object(shorts_agent, "ASSETS_DIR", assets),
                patch.object(shorts_agent.requests, "get", return_value=Mock(status_code=404)),
                patch.object(shorts_agent, "_make_text_overlay", wraps=shorts_agent._make_text_overlay) as make_overlay,
            ):
                shorts_agent.ensure_assets()
            self.assertEqual(make_overlay.call_args.args[1], "LIKE - SUBSCRIBE - SHARE")
            with Image.open(overlay) as image:
                self.assertIsNotNone(image.getchannel("A").getbbox())

    def test_clip_metadata_and_legacy_cta_do_not_contain_mojibake(self):
        item = clip(candidate(1, 0))
        plan = shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[item])
        result = shorts_agent._sanitize_clip_plan(plan, 100, max_clips=1)
        self.assertEqual(result.clips[0].cta_overlay_text, "LIKE - SUBSCRIBE - SHARE")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.ass"
            shorts_agent.build_playbook_ass(result.clips[0], [], path, "Arial")
            mid_cta = next(line for line in path.read_text(encoding="utf-8").splitlines()
                           if line.startswith("Dialogue:") and "MidCTA" in line)
            self.assertIn("LIKE", mid_cta)
            self.assertIn("SUBSCRIBE", mid_cta)
            self.assertIn("COMMENT", mid_cta)
            self.assertNotIn("â€¢", mid_cta)

    def test_silent_source_skips_audio_energy_analysis(self):
        with (
            patch.object(shorts_agent, "_video_has_audio", return_value=False),
            patch.object(shorts_agent.subprocess, "check_output") as check_output,
        ):
            self.assertEqual(shorts_agent.analyze_audio_energy_spikes(Path("silent.mp4")), [])
        check_output.assert_not_called()

    def test_highlight_render_omits_hook_and_pointer_with_or_without_captions_or_audio(self):
        for captions in (False, True):
            for has_audio in (False, True):
                with self.subTest(captions=captions, has_audio=has_audio), tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    assets, output = root / "assets", root / "output"
                    assets.mkdir()
                    output.mkdir()
                    commands = []

                    def fake_run(command, **kwargs):
                        commands.append(command)
                        if "-frames:v" in command:
                            Image.new("RGB", (1280, 720)).save(command[-1])
                        else:
                            Path(command[-1]).write_bytes(b"x" * 100_001)

                    item = clip(candidate(1, 0))
                    words = [{"word": "hello", "start": 1.0, "end": 1.5}]
                    with (
                        patch.object(shorts_agent, "ASSETS_DIR", assets),
                        patch.object(shorts_agent, "OUTPUT_DIR", output),
                        patch.object(shorts_agent, "SHORTS_DIR", output),
                        patch.object(shorts_agent, "_video_has_audio", return_value=has_audio),
                        patch.object(shorts_agent, "validate_short_export"),
                        patch.object(shorts_agent.subprocess, "run", side_effect=fake_run),
                    ):
                        shorts_agent.render_vertical_short(
                            root / "source.mp4", item, words, "Arial",
                            assets / "hook.wav", assets / "cta.wav", include_captions=captions,
                        )

                    command = commands[-1]
                    inputs = [command[i + 1] for i, value in enumerate(command[:-1]) if value == "-i"]
                    self.assertFalse(any(path.endswith(("_hook.png", "_pointer.png")) for path in inputs))
                    filters = command[command.index("-filter_complex") + 1]
                    self.assertNotIn("[hook]", filters)
                    self.assertNotIn("[pointer]", filters)
                    if captions:
                        self.assertIn("[watermark]subtitles", filters)
                    else:
                        self.assertNotIn("subtitles=filename=", filters)
                    self.assertIn("[0:a]" if has_audio else "[5:a]", filters)

    def test_partial_rejection_retains_non_overlapping_middle_regions(self):
        choices = [shorts_agent.RegionClipChoice(clip_id=value) for value in (None, 2, 3, None)]
        metadata = [
            shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[clip(item)])
            for item in self.candidates[1:3]
        ]
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates),
            patch.object(shorts_agent, "_request_ollama_region_choice", side_effect=choices) as selector,
            patch.object(shorts_agent, "_request_ollama_clip_plan", side_effect=metadata) as writer,
        ):
            result = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=4)
        self.assertEqual([item.start_sec for item in result.clips], [280, 530])
        self.assertEqual(writer.call_count, 2)
        self.assertIn('"start_sec": 280', selector.call_args_list[1].args[0])

    def test_all_rejected_produces_no_clips_or_metadata(self):
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates),
            patch.object(shorts_agent, "_request_ollama_region_choice", return_value=shorts_agent.RegionClipChoice(clip_id=None)),
            patch.object(shorts_agent, "_request_ollama_clip_plan") as writer,
        ):
            result = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=4)
        self.assertEqual(result.clips, [])
        writer.assert_not_called()

    def test_analytics_scores_are_only_sent_when_opted_in(self):
        class Model:
            def score(self, candidate):
                return 70

        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates),
            patch.object(shorts_agent, "_request_ollama_region_choice",
                         return_value=shorts_agent.RegionClipChoice(clip_id=None)) as selector,
        ):
            shorts_agent.select_viral_clips(1000, [], [], "", max_clips=4, analytics_model=Model())
        self.assertIn("EXPERIMENTAL HISTORICAL RETENTION SCORES", selector.call_args.args[0])
        self.assertIn("never select unsupported moments", selector.call_args.args[0])

    def test_invalid_candidate_id_is_an_error(self):
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates),
            patch.object(shorts_agent, "_request_ollama_region_choice", return_value=shorts_agent.RegionClipChoice(clip_id=99)),
        ):
            with self.assertRaisesRegex(RuntimeError, "not in timeline region"):
                shorts_agent.select_viral_clips(1000, [], [], "", max_clips=4)

    def test_empty_regions_do_not_force_full_timeline_coverage(self):
        middle = [candidate(i + 1, start) for i, start in enumerate((280, 300, 530, 550))]
        for item, quartile in zip(middle, (2, 2, 3, 3)):
            item["timeline_quartile"] = quartile
        metadata = [
            shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[clip(item)])
            for item in (middle[0], middle[2])
        ]
        with (
            patch.object(shorts_agent, "_build_candidate_windows", return_value=middle),
            patch.object(
                shorts_agent, "_request_ollama_region_choice",
                side_effect=[shorts_agent.RegionClipChoice(clip_id=1), shorts_agent.RegionClipChoice(clip_id=3)],
            ),
            patch.object(shorts_agent, "_request_ollama_clip_plan", side_effect=metadata),
        ):
            result = shorts_agent.select_viral_clips(1000, [], [], "", max_clips=4)
        self.assertEqual([item.start_sec for item in result.clips], [280, 530])

    def test_no_selection_skips_render_and_explicit_upload(self):
        argv = ["shorts_agent.py", "--source", "synthetic.mp4", "--max-clips", "4", "--selector", "ollama", "--upload"]
        with (
            patch.object(sys, "argv", argv),
            patch.object(shorts_agent, "verify_system_tools"),
            patch.object(shorts_agent, "ensure_assets", return_value=("font", None, None)),
            patch.object(shorts_agent, "fetch_live_internet_trends", return_value=""),
            patch.object(shorts_agent, "fetch_channel_analytics_context", return_value=""),
            patch.object(shorts_agent, "resolve_source_video", return_value=Path("synthetic.mp4")),
            patch.object(shorts_agent, "get_video_duration", return_value=1000),
            patch.object(shorts_agent, "analyze_audio_energy_spikes", return_value=[]),
            patch.object(shorts_agent, "transcribe_video_words", return_value=[]),
            patch.object(shorts_agent, "_build_candidate_windows", return_value=self.candidates),
            patch.object(shorts_agent, "_request_ollama_region_choice", return_value=shorts_agent.RegionClipChoice(clip_id=None)),
            patch.object(shorts_agent, "render_vertical_short") as render,
            patch.object(shorts_agent, "upload_short_to_youtube") as upload,
        ):
            shorts_agent.main()
        render.assert_not_called()
        upload.assert_not_called()

    def test_web_highlights_save_context_for_later_feedback(self):
        argv = ["shorts_agent.py", "--source", "synthetic.mp4", "--selector", "ollama",
                "--story-structure", "before-after"]
        selected = clip(self.candidates[0])

        def select(*args, **kwargs):
            self.assertEqual(kwargs["story_structure"], "before-after")
            kwargs["training_examples"].append({
                "start_sec": selected.start_sec, "selection_prompt": "sample transcript",
                "selection_response": '{"clip_id": 1}', "metadata_prompt": "metadata",
                "metadata_response": "{}",
            })
            return shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[selected])

        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "short.mp4"
            with (
                patch.object(sys, "argv", argv),
                patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir),
                patch.object(shorts_agent, "verify_system_tools"),
                patch.object(shorts_agent, "ensure_assets", return_value=("font", None, None)),
                patch.object(shorts_agent, "fetch_live_internet_trends", return_value=""),
                patch.object(shorts_agent, "fetch_channel_analytics_context", return_value=""),
                patch.object(shorts_agent, "resolve_source_video", return_value=Path("synthetic.mp4")),
                patch.object(shorts_agent, "get_video_duration", return_value=1000),
                patch.object(shorts_agent, "analyze_audio_energy_spikes", return_value=[]),
                patch.object(shorts_agent, "transcribe_video_words", return_value=[]),
                patch.object(shorts_agent, "select_viral_clips", side_effect=select),
                patch.object(shorts_agent, "render_vertical_short", return_value=output),
                patch.object(shorts_agent, "print_playbook_checklist"),
            ):
                shorts_agent.main()
            manifest = json.loads(output.with_suffix(".highlight.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["selection_example"]["selection_prompt"], "sample transcript")
            self.assertEqual(manifest["source_file"], "synthetic.mp4")
            self.assertEqual(manifest["story_structure"], "before-after")

    def test_auto_story_is_saved_for_review_before_rendering(self):
        argv = ["shorts_agent.py", "--source", "synthetic.mp4", "--review-before-render",
                "--auto-story-plan", "--selector", "ollama"]
        selected = clip(self.candidates[0])
        story = {"split_sec": selected.start_sec + 10, "setup": "Hallway", "payoff": "Doorway",
                 "rationale": "Uncertain"}

        def select(*args, **kwargs):
            kwargs["training_examples"].append({"start_sec": selected.start_sec})
            return shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[selected])

        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source.mp4"
            source.write_bytes(b"synthetic")
            with (
                patch.object(sys, "argv", argv),
                patch.object(shorts_agent, "WEB_JOB_DIR", temp_dir),
                patch.object(shorts_agent, "verify_system_tools"),
                patch.object(shorts_agent, "ensure_assets", return_value=("font", None, None)),
                patch.object(shorts_agent, "fetch_live_internet_trends", return_value=""),
                patch.object(shorts_agent, "fetch_channel_analytics_context", return_value=""),
                patch.object(shorts_agent, "resolve_source_video", return_value=source),
                patch.object(shorts_agent, "get_video_duration", return_value=1000),
                patch.object(shorts_agent, "analyze_audio_energy_spikes", return_value=[]),
                patch.object(shorts_agent, "transcribe_video_words", return_value=[]),
                patch.object(shorts_agent, "select_viral_clips", side_effect=select),
                patch("visual_analysis.plan_story", return_value=story),
                patch.object(shorts_agent, "render_vertical_short") as render,
            ):
                shorts_agent.main()
            review = json.loads((Path(temp_dir) / "highlight_review.json").read_text(encoding="utf-8"))
            self.assertEqual(review["examples"][0]["story_proposal"], story)
            render.assert_not_called()

    def test_broad_coverage_remains_required_without_rejections(self):
        plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Gaming", clips=[clip(self.candidates[1]), clip(self.candidates[2])]
        )
        with self.assertRaisesRegex(RuntimeError, "broad timeline coverage"):
            shorts_agent._sanitize_clip_plan(plan, 1000, 58, 4)

    def test_skipped_regions_do_not_allow_overlapping_clips(self):
        plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Gaming",
            clips=[clip(candidate(1, 100)), clip(candidate(2, 120))],
        )
        result = shorts_agent._sanitize_clip_plan(plan, 1000, 58, 4, "Ollama", False)
        self.assertEqual(len(result.clips), 1)

    def test_nullable_choice_is_required_in_copilot_schema(self):
        schema = shorts_agent._copilot_response_schema(shorts_agent.RegionClipChoice)
        self.assertIn("clip_id", schema["required"])
        self.assertEqual(
            {item["type"] for item in schema["properties"]["clip_id"]["anyOf"]},
            {"integer", "null"},
        )
        with self.assertRaises(ValueError):
            shorts_agent.RegionClipChoice.model_validate({})

    def test_existing_provider_parsers_accept_a_null_choice(self):
        providers = (
            ("_request_ollama_json", "_request_ollama_region_choice"),
            ("_request_gemini_json", "_request_gemini_region_choice"),
            ("_request_openai_json", "_request_openai_region_choice"),
        )
        for request_name, parser_name in providers:
            with self.subTest(provider=parser_name), patch.object(
                shorts_agent, request_name, return_value='{"clip_id": null}'
            ):
                self.assertIsNone(getattr(shorts_agent, parser_name)("prompt").clip_id)

    def test_trends_are_filtered_before_truncation(self):
        trends = "- Unrelated movie premiere\n" + ("- Unrelated movie sequel\n" * 100)
        trends += "- Gears of war battle update\n"
        context = shorts_agent._relevant_trend_context(trends, [self.candidates[0]])
        self.assertIn("Gears of war battle", context)
        self.assertNotIn("movie", context)
        self.assertEqual(
            shorts_agent._relevant_trend_context("- Unrelated movie premiere", [self.candidates[0]]),
            "No matching trend headlines found.",
        )

    def test_analytics_identifies_sampling_and_missing_metrics(self):
        context = shorts_agent._format_channel_analytics(
            [{"video": "abc", "views": 12, "averageViewPercentage": None}], {"abc": "Example"},
            "2026-01-01", "2026-03-31",
        )
        self.assertIn("2026-01-01 to 2026-03-31", context)
        self.assertIn("not necessarily Shorts", context)
        self.assertIn("views=12", context)
        self.assertIn("avg viewed=unavailable", context)
        self.assertIn("do not prove", context)


    def test_web_download_reuses_cache_and_resumes_after_interruption(self):
        import subprocess
        import types

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cache = root / "output" / "source_cache"
            cache.mkdir(parents=True)
            calls = []

            def fake_run(cmd, **kwargs):
                calls.append(cmd)
                if "--get-id" in cmd:
                    return types.SimpleNamespace(returncode=0, stdout="vod42\n")
                if len([c for c in calls if "--get-id" not in c]) == 1:
                    raise subprocess.CalledProcessError(1, cmd)
                (cache / "vod42.mp4").write_bytes(b"x")
                return types.SimpleNamespace(returncode=0)

            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch.object(shorts_agent, "WEB_JOB_DIR", "job"),
                patch.object(shorts_agent.subprocess, "run", side_effect=fake_run),
                patch.object(shorts_agent.time, "sleep"),
                patch.object(shorts_agent, "get_video_duration", return_value=10.0),
            ):
                url = "https://example.com/v"
                self.assertEqual(shorts_agent.resolve_source_video(url), cache / "vod42.mp4")
                downloads = [c for c in calls if "--get-id" not in c]
                self.assertEqual(len(downloads), 2)
                self.assertIn("--abort-on-unavailable-fragments", downloads[0])
                calls.clear()
                self.assertEqual(shorts_agent.resolve_source_video(url), cache / "vod42.mp4")
                self.assertEqual(len(calls), 1)

    def test_ai_selectors_use_better_whisper_model_and_loops_are_dropped(self):
        with patch.object(shorts_agent, "WHISPER_MODEL_NAME", "tiny"), \
                patch.object(shorts_agent, "WHISPER_DEVICE", "cpu"), \
                patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("WHISPER_MODEL_AI", None)
            self.assertEqual(shorts_agent.whisper_model_for("ollama"), "tiny")
            self.assertEqual(shorts_agent.whisper_model_for("copilot"), "small")
            self.assertEqual(shorts_agent.whisper_model_for("antigravity"), "small")
        word = lambda text: [{"word": text, "start": 0.0, "end": 1.0}]
        segments = [("Hi.", word("Hi.")), *[("I'm not going to die.", word("x")) for _ in range(5)]]
        self.assertEqual(len(shorts_agent._drop_repetition_loops(segments)), 3)


if __name__ == "__main__":
    unittest.main()
