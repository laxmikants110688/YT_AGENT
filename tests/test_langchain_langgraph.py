"""Unit and integration tests for YT_AGENT's LangChain runtime and LangGraph workflows."""

from __future__ import annotations

from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from langchain_core.callbacks import BaseCallbackHandler
from pydantic import BaseModel

import debate_studio
import game_recommendations
import langchain_runtime
import langgraph_workflows
import longform_studio
import ollama_server
import shorts_agent


class _ProbeSchema(BaseModel):
    answer: str
    score: int


class _RecordingCallback(BaseCallbackHandler):
    def __init__(self) -> None:
        self.events: list[str] = []

    def on_chain_start(self, serialized, inputs, **kwargs):
        self.events.append(kwargs.get("name") or (serialized or {}).get("name") or "chain")


class LangChainRuntimeTests(unittest.TestCase):
    def test_invoke_structured_model_runs_lcel_chain_with_callbacks_for_all_selectors(self):
        payload = json.dumps({"answer": "ok", "score": 95})
        cases = [
            ("ollama", "_request_ollama_json"),
            ("gemini", "_request_gemini_json"),
            ("openai", "_request_openai_json"),
            ("copilot", "_request_agent_json_with_retry"),
            ("antigravity", "_request_agent_json_with_retry"),
        ]
        for selector, target_fn in cases:
            with self.subTest(selector=selector):
                recorder = _RecordingCallback()
                with patch.object(shorts_agent, target_fn, return_value=payload) as mocked:
                    result = langchain_runtime.invoke_structured_model(
                        "Return probe JSON.",
                        selector=selector,
                        schema=_ProbeSchema,
                        task_description="unit probe",
                        config={"callbacks": [recorder]},
                    )
                self.assertEqual(result, _ProbeSchema(answer="ok", score=95))
                mocked.assert_called_once()
                self.assertTrue(recorder.events)

    def test_native_chat_ollama_mode_uses_with_structured_output(self):
        fake_structured = Mock()
        fake_structured.invoke.return_value = _ProbeSchema(answer="native", score=100)
        fake_chat = Mock()
        fake_chat.with_structured_output.return_value = fake_structured

        with (
            patch.object(ollama_server, "start") as start_mock,
            patch.object(langchain_runtime, "build_ollama_chat_model", return_value=fake_chat),
        ):
            result = langchain_runtime.invoke_structured_model(
                "Evaluate clip",
                selector="ollama",
                schema=_ProbeSchema,
                task_description="native test",
                native_ollama=True,
            )
        self.assertEqual(result.answer, "native")
        self.assertEqual(result.score, 100)
        start_mock.assert_called_once()
        fake_chat.with_structured_output.assert_called_once_with(_ProbeSchema)

    def test_research_tools_are_registered_and_invokable(self):
        tools = langchain_runtime.get_research_tools()
        names = {t.name for t in tools}
        self.assertEqual(
            names,
            {
                "research_game_sources",
                "steam_breakouts",
                "live_gaming_trends",
                "channel_analytics_context",
            },
        )
        with patch.object(
            game_recommendations,
            "steam_breakouts",
            return_value={"top_games": [{"title": "Halo"}], "breakout_games": []},
        ):
            out = langchain_runtime.steam_breakouts_tool.invoke({"hours": 48})
        self.assertEqual(out["top_games"][0]["title"], "Halo")

    def test_runtime_status_reports_installed_packages(self):
        status = langchain_runtime.runtime_status()
        for pkg in (
            "langchain-core",
            "langchain-ollama",
            "langgraph",
            "langgraph-checkpoint-sqlite",
        ):
            self.assertIsNotNone(status["packages"][pkg], f"Missing version for {pkg}")

    def test_normalize_langsmith_env_clears_conflicting_project_when_agent_address_set(self):
        with patch.dict(
            "os.environ",
            {
                "LANGSMITH_AGENT_ID": "yt-agent",
                "LANGSMITH_AGENT_ENVIRONMENT": "local",
                "LANGSMITH_PROJECT": "yt-agent-local",
                "LANGCHAIN_PROJECT": "yt-agent-local",
            },
            clear=False,
        ):
            import os

            langchain_runtime.normalize_langsmith_env()
            self.assertNotIn("LANGSMITH_PROJECT", os.environ)
            self.assertNotIn("LANGCHAIN_PROJECT", os.environ)
            self.assertEqual(os.environ["LANGSMITH_AGENT_ID"], "yt-agent")


class LangGraphWorkflowsTests(unittest.TestCase):
    def test_game_explainer_graph_self_corrects_top_five_and_persists_sqlite_checkpoint(self):
        sources = [{"id": 1, "title": "Halo News", "url": "https://halo.test", "kind": "news report"}]
        bad_draft = json.dumps(
            {
                "title": "Top 5 Halo Facts",
                "hook": "Too short",
                "source_ids": [1],
                "content_label": "sourced",
                "numbered_points": ["Only one point here."],
            }
        )
        good_draft = json.dumps(
            {
                "title": "Top 5 Halo Facts",
                "hook": "Five Halo details players missed",
                "source_ids": [1],
                "content_label": "sourced",
                "numbered_points": [
                    "First, Bungie prototyped Halo as a real-time strategy title for desktop players.",
                    "Second, the iconic Energy Sword started as a restricted weapon enemies used.",
                    "Third, Warthog physics were tuned so jumps felt wild yet recoverable.",
                    "Fourth, Martin O'Donnell wrote the main chant melody in a single evening.",
                    "Fifth, hidden skulls unlocked secret modifiers across the campaign missions.",
                ],
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "langgraph_checkpoints.sqlite"
            with patch.object(
                shorts_agent,
                "_request_ollama_json",
                side_effect=[bad_draft, good_draft],
            ) as mocked:
                plan, cited = langgraph_workflows.run_game_explainer_graph(
                    "Write Top 5 Halo facts",
                    "ollama",
                    sources,
                    "top-5",
                    checkpoint_path=db_path,
                    thread_id="explainer-test-1",
                )
            self.assertEqual(mocked.call_count, 2)
            self.assertIn("CORRECTION:", mocked.call_args_list[1].args[0])
            self.assertEqual(len(plan.numbered_points), 5)
            self.assertEqual(cited, sources)
            self.assertTrue(db_path.is_file())
            with closing(sqlite3.connect(db_path)) as conn:
                rows = conn.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
            self.assertGreater(rows, 0)

    def test_highlight_selection_graph_handles_skipped_and_selected_regions_with_checkpoints(self):
        c1 = {
            "clip_id": 1,
            "start_sec": 30.0,
            "end_sec": 88.0,
            "timeline_quartile": 1,
            "intensity_z": 1.1,
            "event": "Audio peak",
            "event_sec": 32.0,
            "speech_words_per_min": 40,
            "transcript": "Quiet exploration moment.",
            "proposal_type": "audio",
        }
        c2 = {
            "clip_id": 2,
            "start_sec": 420.0,
            "end_sec": 478.0,
            "timeline_quartile": 3,
            "intensity_z": 3.0,
            "event": "Boss defeated",
            "event_sec": 422.0,
            "speech_words_per_min": 110,
            "transcript": "We just defeated the final boss!",
            "proposal_type": "event",
        }
        c3 = {
            "clip_id": 3,
            "start_sec": 450.0,
            "end_sec": 508.0,
            "timeline_quartile": 3,
            "intensity_z": 1.5,
            "event": "Audio peak",
            "event_sec": 452.0,
            "speech_words_per_min": 50,
            "transcript": "Inventory check.",
            "proposal_type": "audio",
        }
        clip_plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Elden Ring",
            clips=[
                shorts_agent.ShortClipCandidate(
                    clip_id=2,
                    start_sec=420.0,
                    end_sec=478.0,
                    virality_score=92,
                    hook_banner_text="FINAL BOSS DEFEATED",
                    focal_pointer_label="BOSS DOWN",
                    cta_overlay_text="LIKE SUBSCRIBE SHARE",
                    raw_title="Final Boss Down",
                    two_emojis="🔥🎮",
                    niche_tags=["Elden Ring", "Boss Fight", "Clutch"],
                    reasoning="Clear boss defeat payoff.",
                )
            ],
        )
        rejected: list[dict] = []
        examples: list[dict] = []
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "langgraph_checkpoints.sqlite"
            with (
                patch.object(
                    shorts_agent,
                    "_request_ollama_region_choice",
                    side_effect=[
                        shorts_agent.RegionClipChoice(clip_id=None),
                        shorts_agent.RegionClipChoice(clip_id=2),
                    ],
                ),
                patch.object(shorts_agent, "_request_ollama_clip_plan", return_value=clip_plan),
            ):
                clips, topic, skipped = langgraph_workflows.run_highlight_selection_graph(
                    candidate_slots=[[c1], [c2, c3]],
                    targets=[0.25, 0.75],
                    total_duration=600.0,
                    internet_trends="",
                    channel_analytics="",
                    selector="ollama",
                    provider_name="Ollama",
                    structure_guidance="",
                    rejected_candidates=rejected,
                    training_examples=examples,
                    checkpoint_path=db_path,
                    thread_id="highlights-test-1",
                )
            self.assertEqual(len(clips), 1)
            self.assertEqual(clips[0].clip_id, 2)
            self.assertEqual(topic, "Elden Ring")
            self.assertEqual(skipped, 1)
            self.assertEqual([item["clip_id"] for item in rejected], [1, 3])
            self.assertEqual(len(examples), 1)
            self.assertTrue(db_path.is_file())

    def test_debate_graph_self_corrects_single_speaker_draft(self):
        bad_single_speaker = json.dumps(
            {
                "title": "Halo Debate",
                "hook": "Is the Battle Rifle still king?",
                "speaker_a_label": "HYPE",
                "speaker_b_label": "SKEPTIC",
                "turns": [
                    {"speaker": "A", "line": "Turn one from A."},
                    {"speaker": "A", "line": "Turn two from A."},
                    {"speaker": "A", "line": "Turn three from A."},
                    {"speaker": "A", "line": "Turn four from A."},
                ],
                "source_ids": [1],
                "verdict_or_takeaway": "Comment below.",
            }
        )
        valid_dual_speaker = json.dumps(
            {
                "title": "Halo Debate",
                "hook": "Is the Battle Rifle still king?",
                "speaker_a_label": "HYPE",
                "speaker_b_label": "SKEPTIC",
                "turns": [
                    {"speaker": "A", "line": "The Battle Rifle dominates every mid-range duel."},
                    {"speaker": "B", "line": "Only until the Bandit Evo out-paces it at close range."},
                    {"speaker": "A", "line": "Burst forgiveness still saves players under pressure."},
                    {"speaker": "B", "line": "Which rifle are you locking in ranked? Comment below!"},
                ],
                "source_ids": [1],
                "verdict_or_takeaway": "Both rifles shine at different ranges.",
            }
        )
        with patch.object(
            shorts_agent,
            "_request_ollama_json",
            side_effect=[bad_single_speaker, valid_dual_speaker],
        ) as mocked:
            script = debate_studio.generate_debate_script(
                "Halo Infinite",
                "debate",
                [{"id": 1, "title": "Weapon tuning", "excerpt": "Bandit Evo vs BR75."}],
                selector="ollama",
            )
        self.assertEqual(mocked.call_count, 2)
        self.assertIn("REVISION REQUIRED", mocked.call_args_list[1].args[0])
        self.assertEqual({t.speaker for t in script.turns}, {"A", "B"})

    def test_longform_planning_graph_retries_short_chapter_and_saves_checkpoints(self):
        blueprint = longform_studio.LongformBlueprint(
            video_title="Why Elden Ring Bosses Hit Different",
            thumbnail_text="BOSS DESIGN SECRETS",
            seo_description="Deep dive into Elden Ring combat.",
            tags=["Elden Ring", "Boss Design", "FromSoftware", "Gaming", "Analysis"],
            hook_angle="Hidden poise rules explain every impossible fight.",
            chapters=[
                longform_studio.LongformChapterPlan(chapter_title="Opening Hook", focus="Poise basics"),
                longform_studio.LongformChapterPlan(chapter_title="Final Verdict", focus="Takeaways"),
            ],
        )
        too_short = longform_studio.LongformChapterScript(
            narration_text="Way too short.",
            card_headline="Poise",
            card_bullets=["Fast reset"],
        )
        good_ch1 = longform_studio.LongformChapterScript(
            narration_text=" ".join(["word"] * 40),
            card_headline="Poise Math",
            card_bullets=["Resets after 5 seconds", "Heavy attacks stagger faster"],
        )
        good_ch2 = longform_studio.LongformChapterScript(
            narration_text=" ".join(["verdict"] * 40),
            card_headline="Key Takeaway",
            card_bullets=["Stay aggressive", "Track stagger windows"],
        )
        sources = [{"id": 1, "title": "Wiki", "url": "https://wiki.test", "excerpt": "Poise mechanics."}]

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "langgraph_checkpoints.sqlite"
            with (
                patch.object(
                    longform_studio,
                    "generate_blueprint",
                    return_value=(blueprint, sources, None),
                ),
                patch.object(
                    longform_studio,
                    "_request_structured",
                    side_effect=[too_short, good_ch1, good_ch2],
                ) as req_mock,
            ):
                bp, scripts, returned_sources, _ = langgraph_workflows.run_longform_planning_graph(
                    "Elden Ring",
                    chapter_count=2,
                    selector="ollama",
                    checkpoint_path=db_path,
                    thread_id="longform-test-1",
                )
            self.assertEqual(bp.video_title, blueprint.video_title)
            self.assertEqual(len(scripts), 2)
            self.assertEqual(req_mock.call_count, 3)
            self.assertIn("REVISION REQUIRED", req_mock.call_args_list[1].args[0])
            self.assertEqual(returned_sources, sources)
            self.assertTrue(db_path.is_file())

    def test_describe_workflows_returns_all_four_mermaid_graphs(self):
        info = langgraph_workflows.describe_workflows()
        self.assertIn("runtime", info)
        self.assertEqual(
            set(info["workflows"].keys()),
            {"game_explainer", "highlight_selection", "debate_script", "longform_planning"},
        )
        for name, spec in info["workflows"].items():
            self.assertTrue(spec["nodes"], f"{name} missing nodes")
            self.assertTrue(spec["edges"], f"{name} missing edges")
            self.assertIn("graph", spec["mermaid"].lower())
        self.assertIn("revise_metadata", info["workflows"]["highlight_selection"]["nodes"])

    def test_highlight_metadata_self_corrects_modified_timestamps_and_writes_ide_report(self):
        cand = {
            "clip_id": 2,
            "start_sec": 420.0,
            "end_sec": 478.0,
            "timeline_quartile": 3,
            "intensity_z": 2.9,
            "event": "Boss defeated",
            "event_sec": 422.0,
            "speech_words_per_min": 110,
            "transcript": "Boss defeated!",
            "proposal_type": "event",
        }
        drifted_plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Elden Ring",
            clips=[
                shorts_agent.ShortClipCandidate(
                    clip_id=2,
                    start_sec=999.0,
                    end_sec=1057.0,
                    virality_score=90,
                    hook_banner_text="FINAL BOSS DEFEATED",
                    focal_pointer_label="BOSS DOWN",
                    cta_overlay_text="LIKE SUBSCRIBE SHARE",
                    raw_title="Final Boss Down",
                    two_emojis="🔥🎮",
                    niche_tags=["Elden Ring", "Boss", "Clutch"],
                    reasoning="Strong boss payoff.",
                )
            ],
        )
        fixed_plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Elden Ring",
            clips=[
                shorts_agent.ShortClipCandidate(
                    clip_id=2,
                    start_sec=420.0,
                    end_sec=478.0,
                    virality_score=92,
                    hook_banner_text="FINAL BOSS DEFEATED",
                    focal_pointer_label="BOSS DOWN",
                    cta_overlay_text="LIKE SUBSCRIBE SHARE",
                    raw_title="Final Boss Down",
                    two_emojis="🔥🎮",
                    niche_tags=["Elden Ring", "Boss", "Clutch"],
                    reasoning="Strong boss payoff.",
                )
            ],
        )
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp)
            db_path = langgraph_workflows.checkpoint_db_path(job_dir)
            with (
                patch.object(
                    shorts_agent,
                    "_request_ollama_region_choice",
                    return_value=shorts_agent.RegionClipChoice(clip_id=2),
                ),
                patch.object(
                    shorts_agent,
                    "_request_ollama_clip_plan",
                    side_effect=[drifted_plan, fixed_plan],
                ) as meta_mock,
            ):
                clips, topic, skipped = langgraph_workflows.run_highlight_selection_graph(
                    candidate_slots=[[cand]],
                    targets=[0.5],
                    total_duration=600.0,
                    internet_trends="",
                    channel_analytics="",
                    selector="ollama",
                    provider_name="Ollama",
                    structure_guidance="",
                    checkpoint_path=db_path,
                    thread_id="highlights-retry-test",
                )
            self.assertEqual(meta_mock.call_count, 2)
            self.assertIn("CORRECTION REQUIRED", meta_mock.call_args_list[1].args[0])
            self.assertEqual(len(clips), 1)
            self.assertEqual(clips[0].start_sec, 420.0)
            self.assertEqual(topic, "Elden Ring")
            self.assertEqual(skipped, 0)

            inspected = langgraph_workflows.inspect_job_graph(job_dir, "highlights")
            self.assertTrue(inspected["has_checkpoints"])
            self.assertEqual(inspected["workflow_name"], "highlight_selection")
            self.assertIn("revise_metadata", inspected["executed_nodes"])
            self.assertIn("revise_metadata", inspected["retried_nodes"])
            self.assertGreater(inspected["step_count"], 0)
            report_file = Path(inspected["report_path"])
            self.assertTrue(report_file.is_file())
            self.assertIn("```mermaid", report_file.read_text(encoding="utf-8"))

    def test_highlight_metadata_restores_candidate_bounds_when_drift_persists_after_retry(self):
        cand = {
            "clip_id": 1,
            "start_sec": 30.0,
            "end_sec": 88.0,
            "timeline_quartile": 1,
            "intensity_z": 2.0,
            "event": "Audio peak",
            "event_sec": 31.0,
            "speech_words_per_min": 80,
            "transcript": "Nice play!",
            "proposal_type": "audio",
        }
        drifted_plan = shorts_agent.ClipSelectionPlan(
            detected_game_or_topic="Gaming",
            clips=[
                shorts_agent.ShortClipCandidate(
                    clip_id=99,
                    start_sec=12.0,
                    end_sec=70.0,
                    virality_score=80,
                    hook_banner_text="WATCH THIS PLAY",
                    focal_pointer_label="CLUTCH",
                    cta_overlay_text="LIKE SUBSCRIBE SHARE",
                    raw_title="Nice Play",
                    two_emojis="🔥🎮",
                    niche_tags=["Gaming", "Clutch", "Shorts"],
                    reasoning="Great moment.",
                )
            ],
        )
        with (
            patch.object(
                shorts_agent,
                "_request_ollama_region_choice",
                return_value=shorts_agent.RegionClipChoice(clip_id=1),
            ),
            patch.object(
                shorts_agent,
                "_request_ollama_clip_plan",
                side_effect=[drifted_plan, drifted_plan],
            ) as meta_mock,
        ):
            clips, topic, skipped = langgraph_workflows.run_highlight_selection_graph(
                candidate_slots=[[cand]],
                targets=[0.5],
                total_duration=200.0,
                internet_trends="",
                channel_analytics="",
                selector="ollama",
                provider_name="Ollama",
                structure_guidance="",
            )
        self.assertEqual(meta_mock.call_count, 2)
        self.assertEqual(topic, "Gaming")
        self.assertEqual(skipped, 0)
        self.assertEqual(len(clips), 1)
        self.assertEqual(clips[0].clip_id, 1)
        self.assertEqual(clips[0].start_sec, 30.0)
        self.assertEqual(clips[0].end_sec, 88.0)

    def test_highlight_metadata_raises_when_empty_clips_persists_after_retry(self):
        cand = {
            "clip_id": 1,
            "start_sec": 30.0,
            "end_sec": 88.0,
            "timeline_quartile": 1,
            "intensity_z": 2.0,
            "event": "Audio peak",
            "event_sec": 31.0,
            "speech_words_per_min": 80,
            "transcript": "Nice play!",
            "proposal_type": "audio",
        }
        empty_plan = shorts_agent.ClipSelectionPlan(detected_game_or_topic="Gaming", clips=[])
        with (
            patch.object(
                shorts_agent,
                "_request_ollama_region_choice",
                return_value=shorts_agent.RegionClipChoice(clip_id=1),
            ),
            patch.object(
                shorts_agent,
                "_request_ollama_clip_plan",
                side_effect=[empty_plan, empty_plan],
            ) as meta_mock,
        ):
            with self.assertRaisesRegex(RuntimeError, "must return exactly one metadata record"):
                langgraph_workflows.run_highlight_selection_graph(
                    candidate_slots=[[cand]],
                    targets=[0.5],
                    total_duration=200.0,
                    internet_trends="",
                    channel_analytics="",
                    selector="ollama",
                    provider_name="Ollama",
                    structure_guidance="",
                )
        self.assertEqual(meta_mock.call_count, 2)

    def test_dashboard_job_langgraph_endpoint_returns_checkpoint_inspection(self):
        import job_process
        import web_app

        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "output"
            jobs_dir = output / "web_jobs"
            library = output / "shorts_ready"
            library.mkdir(parents=True)
            vid = library / "sample.mp4"
            vid.write_bytes(b"0123456789")
            with (
                patch.object(job_process, "_create_group", return_value=Mock()),
                patch.object(web_app, "OUTPUT", output),
                patch.object(web_app, "JOBS_DIR", jobs_dir),
                patch.object(web_app, "WEB_DIR", output / "web"),
            ):
                dash = web_app.Dashboard(output / "web" / "test.sqlite3", start_workers=False)
                try:
                    vid_id = web_app.video_id(vid)
                    job_id = dash.enqueue_debate({"game": "Halo", "mode": "debate", "b_roll": [vid_id]})
                    job_dir = jobs_dir / job_id
                    job_dir.mkdir(parents=True, exist_ok=True)
                    result = dash.job_langgraph(job_id)
                    self.assertEqual(result["job_id"], job_id)
                    self.assertEqual(result["workflow_name"], "debate_script")
                    self.assertIsNotNone(result["graph"])
                    self.assertIn("revise_debate", result["graph"]["nodes"])
                finally:
                    dash.close()


if __name__ == "__main__":
    unittest.main()
