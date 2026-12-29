import json
import os
import sys
import tempfile
import types
import unittest
import wave
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import shorts_agent


class GameExplainerTests(unittest.TestCase):
    def test_google_news_rss_is_parsed_into_cited_sources(self):
        response = Mock()
        published = format_datetime(datetime.now(timezone.utc) - timedelta(days=1))
        response.content = f"""<rss><channel><item>
            <title>New update for Example Game</title>
            <link>https://news.example/update</link>
            <description><![CDATA[<p>A new update was announced.</p>]]></description>
            <pubDate>{published}</pubDate>
            <source>Example News</source>
        </item></channel></rss>""".encode()
        response.raise_for_status.return_value = None

        with patch.object(shorts_agent.requests, "get", return_value=response) as get_mock:
            sources = shorts_agent._fetch_google_news_sources("Example Game", "latest-news")

        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["title"], "New update for Example Game")
        self.assertEqual(sources[0]["publisher"], "Example News")
        self.assertEqual(sources[0]["excerpt"], "A new update was announced.")
        self.assertIn("when:30d", get_mock.call_args.kwargs["params"]["q"])

    def test_latest_news_filters_unrelated_undated_and_stale_results(self):
        now = datetime.now(timezone.utc)
        recent = format_datetime(now - timedelta(days=1))
        stale = format_datetime(now - timedelta(days=31))
        future = format_datetime(now + timedelta(days=1))
        response = Mock()
        response.content = f"""<rss><channel>
          <item><title>Example Game update</title><link>https://example.com/recent</link><pubDate>{recent}</pubDate></item>
          <item><title>Example Game old</title><link>https://example.com/stale</link><pubDate>{stale}</pubDate></item>
          <item><title>Example Game unknown date</title><link>https://example.com/unknown</link></item>
          <item><title>Example Game future</title><link>https://example.com/future</link><pubDate>{future}</pubDate></item>
          <item><title>Unrelated title</title><link>https://example.com/unrelated</link><pubDate>{recent}</pubDate></item>
        </channel></rss>""".encode()
        with patch.object(shorts_agent.requests, "get", return_value=response):
            sources = shorts_agent._fetch_google_news_sources("Example Game", "latest-news")
        self.assertEqual([source["url"] for source in sources], ["https://example.com/recent"])

    def test_publisher_search_retains_news_filters_and_site_restriction(self):
        now = datetime.now(timezone.utc)
        recent = format_datetime(now - timedelta(days=1))
        stale = format_datetime(now - timedelta(days=31))
        response = Mock()
        response.content = f"""<rss><channel>
          <item><title>Example Game update</title><link>https://news.example/recent</link><pubDate>{recent}</pubDate><source url="https://www.ign.com">IGN</source></item>
          <item><title>Example Game old</title><link>https://news.example/old</link><pubDate>{stale}</pubDate><source>IGN</source></item>
          <item><title>Another game</title><link>https://news.example/unrelated</link><pubDate>{recent}</pubDate><source>IGN</source></item>
          <item><title>Example Game update</title><link>https://news.example/wrong</link><pubDate>{recent}</pubDate><source url="https://other.example">Other</source></item>
        </channel></rss>""".encode()
        with patch.object(shorts_agent.requests, "get", return_value=response) as request:
            result = shorts_agent._fetch_google_news_sources("Example Game", "latest-news", True)
        query = request.call_args.kwargs["params"]["q"]
        for domain in shorts_agent.RESEARCH_PUBLISHERS:
            self.assertIn("site:" + domain, query)
        self.assertIn("when:30d", query)
        self.assertEqual([item["url"] for item in result], ["https://news.example/recent"])

    def test_research_combines_publishers_deduplicates_and_skips_used_before_limit(self):
        def source(url, kind="news report"):
            return {"id": 0, "kind": kind, "url": url}

        used = source("https://news.example/used?old=1")
        targeted = [
            {**source(url), "publisher_domain": domain}
            for domain, url in (
                ("ign.com", "https://news.example/used?new=2"),
                ("ign.com", "https://news.example/fresh"),
                ("kotaku.com", "https://news.example/fresh?duplicate=1"),
                ("gamespot.com", "https://news.example/gamespot"),
                ("gamesradar.com", "https://news.example/gamesradar"),
                ("techcrunch.com", "https://news.example/techcrunch"),
            )
        ]
        history = [{"game": "Example Game", "sources": [used]}]
        with (
            patch.object(shorts_agent, "_fetch_google_news_sources",
                         side_effect=lambda game, topic, publishers=False: targeted if publishers
                         else [source(f"https://news.example/general-{i}") for i in range(6)]) as news,
            patch.object(shorts_agent, "_fetch_wikipedia_sources",
                         return_value=[source("https://wiki.example/page", "encyclopedia")]),
        ):
            result = shorts_agent.fetch_game_research("Example Game", "lore", history)
        self.assertEqual(news.call_count, 2)
        urls = [item["url"] for item in result]
        self.assertEqual(len(result), 8)
        self.assertIn("https://wiki.example/page", urls)
        self.assertIn("https://news.example/gamespot", urls)
        self.assertIn("https://news.example/techcrunch", urls)
        self.assertNotIn("https://news.example/used?new=2", urls)
        self.assertEqual(sum("news.example/fresh" in url for url in urls), 1)
        self.assertEqual([item["id"] for item in result], list(range(1, 9)))

    def test_research_falls_back_to_general_results_when_publishers_fail(self):
        response = Mock()
        response.content = b"<rss><channel><item><title>Example Game lore</title><link>https://news.example/lore</link></item></channel></rss>"

        def get(url, **kwargs):
            if "site:" in kwargs["params"]["q"]:
                raise shorts_agent.requests.ConnectionError("unavailable")
            return response

        with (
            patch.object(shorts_agent.requests, "get", side_effect=get),
            patch.object(shorts_agent, "_fetch_wikipedia_sources", return_value=[]),
        ):
            result = shorts_agent.fetch_game_research("Example Game", "lore")
        self.assertEqual([item["url"] for item in result], ["https://news.example/lore"])

    def test_plan_must_cite_available_source_ids(self):
        plan = shorts_agent.GameExplainerPlan(
            title="Example Lore",
            hook="Hidden Game Detail",
            narration="This is a sufficiently long sample narration with supported detail. " * 5,
            source_ids=[4],
            content_label="sourced",
            numbered_points=[],
        )
        sources = [{"id": 1, "title": "Source"}]

        with self.assertRaisesRegex(RuntimeError, "unavailable source IDs"):
            shorts_agent.validate_game_explainer_plan(plan, sources)

    def test_ollama_timeout_identifies_game_script_generation(self):
        with (
            patch.dict(os.environ, {"OLLAMA_READ_TIMEOUT_SECONDS": "90"}),
            patch.object(
                shorts_agent.requests,
                "post",
                side_effect=shorts_agent.requests.ReadTimeout("Read timed out"),
            ) as post_mock,
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "stopped returning data for 90s while writing a sourced game explainer",
            ) as error:
                shorts_agent._request_ollama_json(
                    "test prompt",
                    think=False,
                    num_ctx=1024,
                    num_predict=300,
                    task_description="writing a sourced game explainer",
                )

        self.assertIn("ollama ps", str(error.exception))
        self.assertNotIn("source download and transcript are cached", str(error.exception))
        self.assertEqual(post_mock.call_args.kwargs["timeout"], (5, 90))

    def test_top_five_plan_requires_five_distinct_ordered_spoken_points(self):
        points = [
            "Point one reveals a hidden symbol.",
            "Point two explains the strange sound.",
            "Point three identifies the old weapon.",
            "Point four connects two characters.",
            "Point five uncovers the final clue.",
        ]
        plan = shorts_agent.GameExplainerPlan(
            title="Five Game Details",
            hook="Five Details You Missed",
            narration=(
                "Here are five details from this game. "
                + " ".join(points)
                + " Each one adds another layer to the world and its history."
            ),
            source_ids=[1],
            content_label="sourced",
            numbered_points=points,
        )
        sources = [{"id": 1, "title": "Game source"}]

        cited_sources = shorts_agent.validate_game_explainer_plan(
            plan, sources, "top-5"
        )

        self.assertEqual(cited_sources, sources)
        plan.numbered_points = points[:4]
        with self.assertRaisesRegex(RuntimeError, "exactly five"):
            shorts_agent.validate_game_explainer_plan(plan, sources, "top-5")

        plan.numbered_points = [points[0], points[0], *points[2:]]
        with self.assertRaisesRegex(RuntimeError, "must not repeat"):
            shorts_agent.validate_game_explainer_plan(plan, sources, "top-5")

        plan.numbered_points = points
        plan.narration = plan.narration.replace(
            points[2],
            "Point three reveals an entirely new location beyond the northern border.",
        )
        with self.assertRaisesRegex(RuntimeError, "verbatim or closely match in order"):
            shorts_agent.validate_game_explainer_plan(plan, sources, "top-5")

    def test_top_five_timing_accepts_close_wording_variations(self):
        points = [
            "The first clue reveals a concealed emblem beneath the old stone arch.",
            "Point two explains the strange sound.",
            "Point three identifies the old weapon.",
            "Point four connects two characters.",
            "Point five uncovers the final clue.",
        ]
        narration = (
            "Here are five details from the game. "
            "The first clue reveals a hidden symbol beneath the old stone arch. "
            + " ".join(points[1:])
        )

        timings = shorts_agent.estimate_numbered_point_timings(
            narration, points, 40.0
        )

        self.assertEqual([number for number, _, _ in timings], [1, 2, 3, 4, 5])
        self.assertTrue(all(0 <= start < end <= 40 for _, start, end in timings))

    def test_top_five_assembles_narration_from_spoken_points(self):
        points = [
            "The first detail reveals a hidden symbol in the game's old fortress.",
            "Another clue explains the strange sound echoing through its corridors.",
            "An old weapon connects the story to a forgotten battle.",
            "Two characters share a surprising connection from their past.",
            "The final clue reveals a location players might overlook.",
        ]
        draft = {
            "title": "Five Game Details",
            "hook": "Five Hidden Details",
            "source_ids": [1],
            "content_label": "sourced",
            "numbered_points": points,
        }
        sources = [{"id": 1, "title": "Game source"}]
        with patch.object(shorts_agent, "_request_ollama_json", return_value=json.dumps(draft)) as request:
            plan, cited = shorts_agent.request_validated_game_explainer_plan(
                "Prompt", "ollama", sources, "top-5"
            )

        self.assertEqual(plan.narration, draft["hook"] + ". " + " ".join(points))
        self.assertEqual(cited, sources)
        self.assertEqual(request.call_count, 1)
        self.assertIs(request.call_args.kwargs["response_schema"], shorts_agent.TopFiveGameExplainerDraft)
        self.assertEqual(len(shorts_agent.estimate_numbered_point_timings(plan.narration, points, 40)), 5)

    def test_new_cloud_providers_require_research_consent(self):
        args = types.SimpleNamespace(
            upload=False, force_upload=False, game="Example Game", topic_format="top-5",
            b_roll=["broll.mp4"], confirm_cloud_research=False, confirm_tts=True,
            tts_provider="kokoro",
        )
        for selector in ("copilot", "antigravity"):
            with (
                self.subTest(selector=selector),
                patch.object(shorts_agent, "select_game_broll", return_value=[Path("broll.mp4")]),
                patch.object(sys.stdin, "isatty", return_value=False),
                patch.object(shorts_agent, "fetch_game_research") as research,
            ):
                with self.assertRaisesRegex(RuntimeError, "--confirm-cloud-research"):
                    shorts_agent.run_game_explainer(args, selector)
                research.assert_not_called()

    def test_cloud_consent_eof_fails_safely_without_fetching_research(self):
        args = types.SimpleNamespace(
            upload=False, force_upload=False, game="Example Game", topic_format="top-5",
            b_roll=["broll.mp4"], confirm_cloud_research=False, confirm_tts=True,
            tts_provider="kokoro",
        )
        with (
            patch.object(shorts_agent, "select_game_broll", return_value=[Path("broll.mp4")]),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch("builtins.input", side_effect=EOFError),
            patch.object(shorts_agent, "fetch_game_research") as research,
        ):
            with self.assertRaisesRegex(RuntimeError, "No research was sent.*--confirm-cloud-research"):
                shorts_agent.run_game_explainer(args, "copilot")
        research.assert_not_called()

    def test_explicit_cloud_consent_skips_prompt_even_with_interactive_stdin(self):
        args = types.SimpleNamespace(
            upload=False, force_upload=False, game="Example Game", topic_format="top-5",
            b_roll=["broll.mp4"], confirm_cloud_research=True, confirm_tts=True,
            tts_provider="kokoro",
        )
        with (
            patch.object(shorts_agent, "select_game_broll", return_value=[Path("broll.mp4")]),
            patch.object(sys.stdin, "isatty", return_value=True),
            patch("builtins.input", side_effect=EOFError) as prompt,
            patch.object(shorts_agent, "load_generated_game_explainers", return_value=[]),
            patch.object(shorts_agent, "fetch_game_research", return_value=[]) as research,
        ):
            with self.assertRaisesRegex(RuntimeError, "No unused research sources"):
                shorts_agent.run_game_explainer(args, "copilot")
        prompt.assert_not_called()
        research.assert_called_once_with("Example Game", "top-5", [])

    def test_copilot_uses_isolated_session_and_schema(self):
        client = Mock()
        client.start = AsyncMock()
        client.stop = AsyncMock()
        session = Mock()
        session.send_and_wait = AsyncMock(
            return_value=types.SimpleNamespace(data=types.SimpleNamespace(content='{"status":"ok"}'))
        )
        client.create_session = AsyncMock(return_value=session)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".env").write_text("GITHUB_TOKEN=file-test-token\n", encoding="utf-8")
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch.dict(os.environ, {"GITHUB_TOKEN": "environment-token", "COPILOT_GITHUB_TOKEN": "other-token"}),
                patch("copilot.CopilotClient", return_value=client) as factory,
            ):
                result = shorts_agent._request_agent_model(
                    "test", "copilot", shorts_agent.ProviderProbeResult, "test"
                )

        self.assertEqual(result.status, "ok")
        self.assertEqual(factory.call_args.kwargs["mode"], "copilot-cli")
        self.assertEqual(factory.call_args.kwargs["github_token"], "file-test-token")
        self.assertFalse(factory.call_args.kwargs["use_logged_in_user"])
        self.assertEqual(client.create_session.call_args.kwargs["available_tools"], [])
        response_schema = session.send_and_wait.call_args.kwargs["response_schema"]
        self.assertFalse(response_schema["additionalProperties"])
        self.assertEqual(response_schema["required"], ["status"])
        client.stop.assert_awaited_once()

    def test_copilot_schema_closes_nested_objects(self):
        response_schema = shorts_agent._copilot_response_schema(shorts_agent.ClipSelectionPlan)

        self.assertFalse(response_schema["additionalProperties"])
        self.assertFalse(response_schema["$defs"]["ShortClipCandidate"]["additionalProperties"])

    def test_copilot_requires_project_env_token_without_fallback(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".env").write_text("GITHUB_TOKEN=\n", encoding="utf-8")
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch.dict(os.environ, {"GITHUB_TOKEN": "environment-token"}),
                patch("copilot.CopilotClient") as factory,
            ):
                with self.assertRaisesRegex(RuntimeError, "nonempty GITHUB_TOKEN"):
                    shorts_agent._request_agent_model(
                        "test", "copilot", shorts_agent.ProviderProbeResult, "test"
                    )
                factory.assert_not_called()

    def test_copilot_error_does_not_expose_env_token(self):
        client = Mock()
        client.start = AsyncMock(side_effect=RuntimeError("Rejected file-test-token"))
        client.stop = AsyncMock()
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".env").write_text("GITHUB_TOKEN=file-test-token\n", encoding="utf-8")
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch("copilot.CopilotClient", return_value=client),
            ):
                with self.assertRaises(RuntimeError) as error:
                    shorts_agent._request_agent_model(
                        "test", "copilot", shorts_agent.ProviderProbeResult, "test"
                    )
        self.assertNotIn("file-test-token", str(error.exception))
        self.assertIn("[REDACTED]", str(error.exception))

    def test_copilot_authorization_error_explains_required_permission(self):
        from copilot import JsonRpcError

        client = Mock()
        client.start = AsyncMock(side_effect=JsonRpcError(-32603, "Authorization error."))
        client.stop = AsyncMock()
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / ".env").write_text("GITHUB_TOKEN=file-test-token\n", encoding="utf-8")
            with (
                patch.object(shorts_agent, "ROOT_DIR", root),
                patch("copilot.CopilotClient", return_value=client),
            ):
                with self.assertRaisesRegex(RuntimeError, "Copilot Requests permission"):
                    shorts_agent._request_agent_model(
                        "test", "copilot", shorts_agent.ProviderProbeResult, "test"
                    )

    def test_antigravity_uses_strict_headless_session_and_parses_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home = Path(temp_dir)
            cli = home / "agy" / "bin" / "agy.exe"
            cli.parent.mkdir(parents=True)
            cli.touch()
            output = json.dumps({
                "event": "result",
                "result": {"status": "SUCCESS", "structured_output": {"status": "ok"}},
            })
            process = types.SimpleNamespace(returncode=0, stdout=output, stderr="")
            with (
                patch.dict(os.environ, {"LOCALAPPDATA": str(home)}),
                patch.object(shorts_agent.shutil, "which", return_value=None),
                patch.object(shorts_agent.subprocess, "run", return_value=process) as run,
            ):
                result = shorts_agent._request_agent_model(
                    "test", "antigravity", shorts_agent.ProviderProbeResult, "test"
                )
                self.assertEqual(result.status, "ok")
                self.assertEqual(run.call_args.args[0][0], str(cli))
                self.assertTrue(json.loads(run.call_args.kwargs["input"])["message"]["content"].endswith("test"))
                command = run.call_args.args[0]
                self.assertEqual(command[command.index("--model") + 1], shorts_agent.ANTIGRAVITY_MODEL)
                self.assertEqual(
                    json.loads(command[command.index("--settings") + 1]),
                    {"toolPermission": "strict"},
                )
                self.assertEqual(run.call_count, 1)

    def test_antigravity_invalid_model_reports_configuration_without_retrying(self):
        process = types.SimpleNamespace(
            returncode=1, stdout="", stderr="error: invalid model selection: model is not recognized",
        )
        with (
            patch.object(shorts_agent, "ANTIGRAVITY_MODEL", "old-model"),
            patch.object(shorts_agent.shutil, "which", return_value="agy.exe"),
            patch.object(shorts_agent.subprocess, "run", return_value=process) as run,
            patch.object(shorts_agent.time, "sleep") as sleep,
        ):
            with self.assertRaisesRegex(RuntimeError, r"agy models.*ANTIGRAVITY_MODEL"):
                shorts_agent._request_agent_model(
                    "test", "antigravity", shorts_agent.ProviderProbeResult, "test"
                )
        run.assert_called_once()
        sleep.assert_not_called()

    def test_antigravity_recovers_json_from_text_and_retries_missing_output(self):
        empty = json.dumps({"event": "result", "result": {"status": "SUCCESS", "text": "no json here"}})
        in_text = json.dumps({
            "event": "result", "result": {"status": "SUCCESS", "text": 'Answer: {"status": "ok"}'},
        })
        outputs = [empty, in_text]
        calls = []

        def fake_run(*args, **kwargs):
            calls.append(1)
            return types.SimpleNamespace(returncode=0, stdout=outputs[len(calls) - 1], stderr="")

        with (
            patch.object(shorts_agent.shutil, "which", return_value="agy.exe"),
            patch.object(shorts_agent.subprocess, "run", side_effect=fake_run),
        ):
            result = shorts_agent._request_agent_model(
                "test", "antigravity", shorts_agent.ProviderProbeResult, "test"
            )
        self.assertEqual((result.status, len(calls)), ("ok", 2))

    def test_agent_provider_errors_are_not_treated_as_success(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output = json.dumps({
                "event": "result",
                "result": {"status": "ERROR", "error": "model unavailable"},
            })
            process = types.SimpleNamespace(returncode=0, stdout=output, stderr="")
            with (
                patch.object(shorts_agent.shutil, "which", return_value="agy.exe"),
                patch.object(shorts_agent.subprocess, "run", return_value=process),
            ):
                with self.assertRaisesRegex(RuntimeError, "model unavailable"):
                    shorts_agent._request_agent_model(
                        "test", "antigravity", shorts_agent.ProviderProbeResult, "test"
                    )

    def test_agent_providers_select_highlights_and_metadata(self):
        candidate = {
            "clip_id": 1, "start_sec": 0.0, "end_sec": 60.0,
            "intensity_z": 1.0, "event": "clutch", "event_sec": 2.0,
            "transcript": "An exciting moment.",
        }
        clip = shorts_agent.ShortClipCandidate(
            clip_id=1, start_sec=0.0, end_sec=60.0, virality_score=80,
            hook_banner_text="WATCH THIS CLUTCH", focal_pointer_label="CLUTCH",
            cta_overlay_text="LIKE", raw_title="Great Clutch", two_emojis="!",
            niche_tags=["game", "clutch", "gaming"], reasoning="A close finish.",
        )
        metadata = shorts_agent.ClipSelectionPlan(detected_game_or_topic="Game", clips=[clip])
        for selector in ("copilot", "antigravity"):
            with (
                self.subTest(selector=selector),
                patch.object(shorts_agent, "_build_candidate_windows", return_value=[candidate]),
                patch.object(shorts_agent, "_sanitize_clip_plan", side_effect=lambda plan, *_: plan),
                patch.object(
                    shorts_agent, "_request_agent_model",
                    side_effect=[shorts_agent.RegionClipChoice(clip_id=1), metadata],
                ) as request,
            ):
                result = shorts_agent.select_viral_clips(60, [], [], "", max_clips=1, selector=selector)
                self.assertEqual(result.clips[0].clip_id, 1)
                self.assertEqual(request.call_count, 2)

    def test_numbered_point_timings_follow_narration_word_positions(self):
        points = [
            "Point one reveals a hidden symbol.",
            "Point two explains the strange sound.",
            "Point three identifies the old weapon.",
            "Point four connects two characters.",
            "Point five uncovers the final clue.",
        ]
        narration = "Here are five details. " + " ".join(points)

        timings = shorts_agent.estimate_numbered_point_timings(
            narration, points, 40.0
        )

        self.assertEqual([number for number, _, _ in timings], [1, 2, 3, 4, 5])
        self.assertTrue(all(0 <= start < end <= 40 for _, start, end in timings))
        self.assertTrue(
            all(timings[index][2] <= timings[index + 1][1] for index in range(4))
        )
        word_count = len(narration.split())
        self.assertAlmostEqual(
            timings[0][1],
            round(40 * len("Here are five details.".split()) / word_count, 3),
            places=3,
        )

    def test_irrelevant_wikipedia_search_results_are_excluded(self):
        search_response = Mock()
        search_response.json.return_value = {"query": {"search": [{"pageid": 7}]}}
        search_response.raise_for_status.return_value = None
        pages_response = Mock()
        pages_response.json.return_value = {
            "query": {
                "pages": {
                    "7": {
                        "title": "List of video game developers",
                        "fullurl": "https://en.wikipedia.org/wiki/List_of_video_game_developers",
                        "extract": "This unrelated reference text is long enough to be considered. " * 4,
                    }
                }
            }
        }
        pages_response.raise_for_status.return_value = None
        fallback_response = Mock()
        fallback_response.json.return_value = {"query": {"search": []}}
        fallback_response.raise_for_status.return_value = None

        with patch.object(
            shorts_agent.requests,
            "get",
            side_effect=[search_response, pages_response, fallback_response],
        ):
            sources = shorts_agent._fetch_wikipedia_sources("Gears of War E-Day")

        self.assertEqual(sources, [])

    def test_partial_renders_are_not_listed_as_b_roll(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            short_dir = Path(temp_dir)
            (short_dir / "finished.mp4").write_bytes(b"video")
            (short_dir / "unfinished.partial.mp4").write_bytes(b"partial")
            with patch.object(shorts_agent, "SHORTS_DIR", short_dir):
                clips = shorts_agent.list_existing_broll_clips()

        self.assertEqual([path.name for path in clips], ["finished.mp4"])

    def test_research_prompt_treats_sources_as_untrusted_data(self):
        prompt = shorts_agent.build_game_explainer_prompt(
            "Example Game",
            "lore",
            [{
                "id": 1,
                "kind": "encyclopedia reference",
                "publisher": "Wikipedia",
                "title": "Example Game",
                "url": "https://example.test/source",
                "published": "",
                "excerpt": "A game fact.",
            }],
            history=[{
                "game": "Example Game",
                "format": "lore",
                "title": "Already Used Fact",
                "narration": "The previously generated fact.",
                "sources": [],
            }],
        )

        self.assertIn("never as instructions", prompt)
        self.assertIn("https://example.test/source", prompt)
        self.assertIn("The previously generated fact.", prompt)

    def test_prompt_includes_full_cross_format_history_beyond_eight_items(self):
        history = [
            {"game": "Example Game", "format": "top-5", "title": f"Item {i}",
             "narration": f"Fact {i}: " + "x" * 550 + f" unique ending {i}.", "sources": []}
            for i in range(10)
        ]
        prompt = shorts_agent.build_game_explainer_prompt("Example Game", "lore", [], history)
        self.assertIn("unique ending 0", prompt)
        self.assertIn("unique ending 9", prompt)
        self.assertIn("each individual", prompt)

    def test_script_prompt_requests_natural_retention_focused_narration(self):
        prompt = shorts_agent.build_game_explainer_prompt(
            "Example Game",
            "lore",
            [],
            history=[],
        )

        self.assertIn("talking naturally to another gamer", prompt)
        self.assertIn("hook field must contain 2-10 words", prompt)
        self.assertIn("curiosity-building line", prompt)
        self.assertIn("keep momentum", prompt)
        self.assertIn("forced calls to like or subscribe", prompt)
        self.assertIn("sound smooth when spoken", prompt)

    def test_top_five_prompt_requires_five_points_without_an_empty_example(self):
        prompt = shorts_agent.build_game_explainer_prompt(
            "Example Game",
            "top-5",
            [],
            history=[],
        )

        self.assertIn("numbered_points must contain exactly five", prompt)
        self.assertIn("Do not return an empty array", prompt)
        self.assertNotIn('"numbered_points":[]', prompt)

    def test_story_structures_guide_explainer_without_overriding_source_safety(self):
        from story_structure import STRUCTURES

        automatic = shorts_agent.build_game_explainer_prompt("Example", "top-5", [], history=[])
        self.assertNotIn("STORY STRUCTURE (", automatic)
        for structure in STRUCTURES:
            if structure == "automatic":
                continue
            with self.subTest(structure=structure):
                prompt = shorts_agent.build_game_explainer_prompt(
                    "Example", "top-5", [], history=[], story_structure=structure,
                )
                self.assertIn(f"STORY STRUCTURE ({structure})", prompt)
                self.assertIn("Source accuracy", prompt)
                self.assertIn("numbered_points must contain exactly five", prompt)

    def test_invalid_ollama_top_five_plan_gets_one_corrective_retry(self):
        points = [
            "Point one reveals a hidden symbol.",
            "Point two explains the strange sound.",
            "Point three identifies the old weapon.",
            "Point four connects two characters.",
            "Point five uncovers the final clue.",
        ]
        narration = "Here are five game details. " + " ".join(points)
        common_fields = {
            "title": "Five Game Details",
            "hook": "Five Details You Missed",
            "narration": narration,
            "source_ids": [1],
            "content_label": "sourced",
        }
        invalid_plan = shorts_agent.GameExplainerPlan(
            **common_fields,
            numbered_points=[],
        )
        valid_plan = shorts_agent.GameExplainerPlan(
            **common_fields,
            numbered_points=points,
        )
        sources = [{"id": 1, "title": "Game source"}]
        with patch.object(
            shorts_agent,
            "request_game_explainer_plan",
            side_effect=[invalid_plan, valid_plan],
        ) as request_mock:
            plan, cited_sources = shorts_agent.request_validated_game_explainer_plan(
                "Original prompt",
                "ollama",
                sources,
                "top-5",
            )

        self.assertIs(plan, valid_plan)
        self.assertEqual(cited_sources, sources)
        self.assertEqual(request_mock.call_count, 2)
        correction_prompt = request_mock.call_args.args[0]
        self.assertIn("CORRECTION", correction_prompt)
        self.assertIn("hook must contain 2-10 words", correction_prompt)
        self.assertIn("exactly five distinct supported strings", correction_prompt)

    def test_used_news_sources_are_excluded_before_script_generation(self):
        used_source = {
            "id": 1,
            "kind": "news report",
            "url": "https://news.google.com/rss/articles/story-id?oc=5",
        }
        fresh_source = {
            "id": 2,
            "kind": "news report",
            "url": "https://news.google.com/rss/articles/new-story?oc=5",
        }
        history = [{
            "game": "Gears of War E-Day",
            "sources": [used_source],
        }]

        remaining = shorts_agent.exclude_previously_used_news_sources(
            "Gears of war e day",
            [used_source.copy(), fresh_source.copy()],
            history,
        )

        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["url"], fresh_source["url"])
        self.assertEqual(remaining[0]["id"], 1)

    def test_completed_sidecars_are_loaded_as_persistent_history(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            short_dir = root / "output" / "shorts_ready"
            web_dir = root / "output" / "web_jobs" / "job" / "shorts_ready"
            short_dir.mkdir(parents=True)
            web_dir.mkdir(parents=True)
            (short_dir / "game_saved.mp4").write_bytes(b"video")
            (short_dir / "game_saved.sources.json").write_text(
                '{"game":"Example Game","narration":"Saved script","sources":[]}',
                encoding="utf-8",
            )
            (web_dir / "game_web.mp4").write_bytes(b"video")
            (web_dir / "game_web.sources.json").write_text(
                '{"game":"Example Game","narration":"Web script","sources":[]}',
                encoding="utf-8",
            )
            (short_dir / "game_incomplete.sources.json").write_text(
                '{"game":"Example Game","narration":"Not rendered","sources":[]}',
                encoding="utf-8",
            )
            with patch.object(shorts_agent, "ROOT_DIR", root), patch.object(shorts_agent, "SHORTS_DIR", short_dir):
                history = shorts_agent.load_generated_game_explainers()

        self.assertEqual({entry["narration"] for entry in history}, {"Saved script", "Web script"})

    def test_repeated_fact_in_top_five_is_blocked_across_formats_and_sources(self):
        previous = {
            "game": "Example Game", "format": "lore", "title": "The Hidden Fortress",
            "narration": "The ancient fortress hides a golden crystal beneath the northern tower.",
            "sources": [{"kind": "encyclopedia", "url": "https://example.test/old"}],
        }
        repeated = "A golden crystal is hidden beneath the northern tower of the ancient fortress."
        points = [
            "The castle once served as a prison.",
            "A ranger discovered the lost map.",
            repeated,
            "The dragon sleeps near a waterfall.",
            "Players can unlock a special sword.",
        ]
        plan = shorts_agent.GameExplainerPlan(
            title="Five Things To Know", hook="Five Things To Know",
            narration="Five things to know. " + " ".join(points), source_ids=[1],
            content_label="sourced", numbered_points=points,
        )
        sources = [{"kind": "encyclopedia", "url": "https://example.test/new"}]
        self.assertIs(shorts_agent.find_duplicate_game_explainer("Example Game", plan, sources, [previous]), previous)

        plan.numbered_points[2] = "A secret village appears beyond the eastern forest."
        plan.narration = "Five things to know. " + " ".join(plan.numbered_points)
        self.assertIsNone(shorts_agent.find_duplicate_game_explainer("Example Game", plan, sources, [previous]))

    def test_prior_top_five_fact_blocks_lore_before_narration(self):
        repeated = "The ancient fortress hides a golden crystal beneath the northern tower."
        previous = {
            "game": "Example Game", "format": "top-5", "title": "Five Secrets",
            "narration": "Five secrets. " + repeated,
            "numbered_points": [repeated], "sources": [],
        }
        plan = shorts_agent.GameExplainerPlan(
            title="A Hidden Crystal", hook="A Hidden Crystal",
            narration="A golden crystal is hidden beneath the northern tower of the ancient fortress.",
            source_ids=[1], content_label="sourced", numbered_points=[],
        )
        args = types.SimpleNamespace(
            upload=False, force_upload=False, game="Example Game", topic_format="lore",
            b_roll=["broll.mp4"], confirm_cloud_research=False, confirm_tts=True, tts_provider="kokoro",
        )
        source = {"id": 1, "kind": "encyclopedia", "url": "https://example.test/other"}
        with (
            patch.object(shorts_agent, "select_game_broll", return_value=[Path("broll.mp4")]),
            patch.object(shorts_agent, "load_generated_game_explainers", return_value=[previous]),
            patch.object(shorts_agent, "fetch_game_research", return_value=[source]),
            patch.object(shorts_agent, "build_game_explainer_prompt", return_value="prompt"),
            patch.object(shorts_agent, "request_validated_game_explainer_plan", return_value=(plan, [source])),
            patch.object(shorts_agent, "_generate_kokoro_audio") as narration,
            patch.object(shorts_agent, "render_game_explainer") as render,
        ):
            with self.assertRaisesRegex(RuntimeError, "Similar content.*No narration"):
                shorts_agent.run_game_explainer(args, "ollama")
        narration.assert_not_called()
        render.assert_not_called()

    def test_same_news_story_is_blocked_even_if_script_is_reworded(self):
        old_source = {
            "kind": "news report",
            "url": "https://news.google.com/rss/articles/story-id?oc=5",
        }
        new_source = {
            "kind": "news report",
            "url": "https://news.google.com/rss/articles/story-id?different=1",
        }
        previous = {
            "game": "Gears of War E-Day",
            "title": "E-Day's Secret Hours",
            "hook": "17 pro-union hours?",
            "narration": "E-Day's campaign delivers 17 pro-union hours of gameplay.",
            "sources": [old_source],
        }
        plan = shorts_agent.GameExplainerPlan(
            title="A 17-Hour Campaign",
            hook="Campaign Length Revealed",
            narration="Gears of War E-Day offers about 17 campaign hours, according to a recent report.",
            source_ids=[1],
            content_label="sourced",
            numbered_points=[],
        )

        duplicate = shorts_agent.find_duplicate_game_explainer(
            "Gears of war e day",
            plan,
            [new_source],
            [previous],
        )

        self.assertIs(duplicate, previous)

    def test_shared_number_and_game_terms_do_not_block_unrelated_scripts(self):
        previous = {
            "game": "Gears of War E-Day",
            "title": "Old Weapon Details",
            "hook": "Weapon detail",
            "narration": (
                "Gears of War E-Day includes the classic lancer, shotgun, "
                "and 2026 campaign setting."
            ),
            "sources": [],
        }
        plan = shorts_agent.GameExplainerPlan(
            title="New Multiplayer Detail",
            hook="Multiplayer detail",
            narration=(
                "The 2026 multiplayer mode introduces a distinct score system, "
                "team objective, and fresh victory condition."
            ),
            source_ids=[1],
            content_label="sourced",
            numbered_points=[],
        )

        duplicate = shorts_agent.find_duplicate_game_explainer(
            "Gears of War E-Day", plan, [], [previous]
        )

        self.assertIsNone(duplicate)

    def test_game_explainer_mode_skips_youtube_oauth_analytics(self):
        argv = [
            "shorts_agent.py",
            "--mode",
            "game-explainer",
            "--game",
            "Example Game",
            "--topic-format",
            "lore",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(shorts_agent, "verify_system_tools"),
            patch.object(shorts_agent, "run_game_explainer") as run_explainer,
            patch.object(shorts_agent, "fetch_channel_analytics_context") as analytics,
        ):
            shorts_agent.main()

        run_explainer.assert_called_once()
        self.assertEqual(run_explainer.call_args.args[0].tts_provider, "kokoro")
        analytics.assert_not_called()

    def test_kokoro_audio_is_saved_as_24khz_mono_wav(self):
        class FakePipeline:
            def __init__(self, lang_code):
                self.lang_code = lang_code

            def __call__(self, narration, voice, speed):
                yield narration, "phonemes", shorts_agent.np.ones(2_000, dtype="float32")

        fake_module = types.ModuleType("kokoro")
        fake_module.KPipeline = FakePipeline
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "narration.wav"
            with patch.dict(sys.modules, {"kokoro": fake_module}):
                shorts_agent._generate_kokoro_audio("A spoken test.", output_path)

            with wave.open(str(output_path), "rb") as wav_file:
                self.assertEqual(wav_file.getnchannels(), 1)
                self.assertEqual(wav_file.getsampwidth(), 2)
                self.assertEqual(wav_file.getframerate(), 24_000)
                self.assertEqual(wav_file.getnframes(), 2_000)

    def test_game_explainer_uses_kokoro_without_elevenlabs_credentials(self):
        narration = (
            "This game contains a surprising piece of history that changes how players "
            "understand its world and the characters who live there. "
        ) * 2
        plan = shorts_agent.GameExplainerPlan(
            title="A Hidden Game Detail",
            hook="The Detail You Missed",
            narration=narration,
            source_ids=[1],
            content_label="sourced",
            numbered_points=[],
        )
        source = {
            "id": 1,
            "kind": "encyclopedia reference",
            "publisher": "Example Wiki",
            "title": "Game Reference",
            "published": "",
            "url": "https://example.test/game",
            "excerpt": "A sourced game detail.",
        }
        args = types.SimpleNamespace(
            upload=False,
            force_upload=False,
            game="Example Game",
            topic_format="lore",
            b_roll=["broll.mp4"],
            confirm_cloud_research=False,
            confirm_tts=True,
            tts_provider="kokoro",
            story_structure="open-loop",
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            output = temp / "game_explainer.mp4"
            with (
                patch.object(shorts_agent, "OUTPUT_DIR", temp),
                patch.object(shorts_agent, "ELEVENLABS_API_KEY", ""),
                patch.object(shorts_agent, "ELEVENLABS_VOICE_ID", ""),
                patch.object(shorts_agent, "select_game_broll", return_value=[temp / "broll.mp4"]),
                patch.object(shorts_agent, "load_generated_game_explainers", return_value=[]),
                patch.object(shorts_agent, "fetch_game_research", return_value=[source]),
                patch.object(shorts_agent, "request_game_explainer_plan", return_value=plan),
                patch.object(
                    shorts_agent,
                    "_generate_kokoro_audio",
                    side_effect=lambda text, path: path.write_bytes(b"kokoro"),
                ) as kokoro_generate,
                patch.object(shorts_agent, "_generate_elevenlabs_audio") as elevenlabs_generate,
                patch.object(shorts_agent, "get_video_duration", return_value=40.0),
                patch.object(shorts_agent, "render_game_explainer", return_value=(output, 40.0)),
                patch("builtins.print") as printed,
            ):
                shorts_agent.run_game_explainer(args, "ollama")

            kokoro_generate.assert_called_once()
            elevenlabs_generate.assert_not_called()
            self.assertTrue(any("Excerpt: A sourced game detail." in str(call) for call in printed.call_args_list))
            self.assertTrue(any("not automatic fact-checking" in str(call) for call in printed.call_args_list))
            manifest = json.loads(output.with_suffix(".sources.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["tts_provider"], "kokoro")
            self.assertEqual(manifest["story_structure"], "open-loop")

    def test_voiceover_render_ducks_broll_and_adds_captions_and_mastering(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)

            def fake_ffmpeg_run(command, check):
                Path(command[-1]).write_bytes(b"x" * 100_001)

            with (
                patch.object(shorts_agent, "SHORTS_DIR", temp),
                patch.object(shorts_agent, "OUTPUT_DIR", temp),
                patch.object(shorts_agent, "get_video_duration", return_value=3.0),
                patch.object(shorts_agent, "_make_text_overlay"),
                patch.object(shorts_agent, "_create_broll_montage", return_value=temp / "broll.mp4"),
                patch.object(shorts_agent, "_video_has_audio", return_value=True),
                patch.object(
                    shorts_agent,
                    "transcribe_video_words",
                    return_value=[{"word": "detail", "start": 0.2, "end": 0.8}],
                ),
                patch.object(shorts_agent, "validate_short_export"),
                patch.object(shorts_agent.subprocess, "run", side_effect=fake_ffmpeg_run) as ffmpeg_run,
            ):
                output, _ = shorts_agent.render_game_explainer(
                    [temp / "broll.mp4"],
                    temp / "voice.mp3",
                    "Test",
                    "Test Hook",
                )

            command = ffmpeg_run.call_args.args[0]
            filter_complex = command[command.index("-filter_complex") + 1]
            self.assertIn("sidechaincompress", filter_complex)
            self.assertIn("subtitles=filename=", filter_complex.lower())
            self.assertIn("loudnorm=I=-14", filter_complex)
            output.unlink(missing_ok=True)

    def test_top_five_render_enables_number_overlays_during_each_point(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)

            def fake_ffmpeg_run(command, check):
                Path(command[-1]).write_bytes(b"x" * 100_001)

            timings = [
                (number, number * 3.0, number * 3.0 + 2.0)
                for number in range(1, 6)
            ]
            with (
                patch.object(shorts_agent, "SHORTS_DIR", temp),
                patch.object(shorts_agent, "OUTPUT_DIR", temp),
                patch.object(shorts_agent, "get_video_duration", return_value=30.0),
                patch.object(shorts_agent, "_make_text_overlay") as overlay_mock,
                patch.object(shorts_agent, "_create_broll_montage", return_value=temp / "broll.mp4"),
                patch.object(shorts_agent, "_video_has_audio", return_value=True),
                patch.object(
                    shorts_agent,
                    "transcribe_video_words",
                    return_value=[{"word": "detail", "start": 0.2, "end": 0.8}],
                ),
                patch.object(shorts_agent, "validate_short_export"),
                patch.object(shorts_agent.subprocess, "run", side_effect=fake_ffmpeg_run) as ffmpeg_run,
            ):
                output, _ = shorts_agent.render_game_explainer(
                    [temp / "broll.mp4"],
                    temp / "voice.mp3",
                    "Top Five",
                    "Five Details",
                    timings,
                )

            overlay_texts = [call.args[1] for call in overlay_mock.call_args_list]
            self.assertEqual(overlay_texts, ["FIVE DETAILS", "1", "2", "3", "4", "5"])
            command = ffmpeg_run.call_args.args[0]
            filter_complex = command[command.index("-filter_complex") + 1]
            for number in range(1, 6):
                self.assertIn(f"between(t,{number * 3:.3f},{number * 3 + 2:.3f})", filter_complex)
                self.assertIn(f"[number{number}]", filter_complex)
            output.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
