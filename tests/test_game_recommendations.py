import json
import unittest
from datetime import datetime, timezone
from unittest.mock import Mock, patch

import game_recommendations as games


class GameRecommendationTests(unittest.TestCase):
    def test_chart_reads_order_and_filters_non_console_products(self):
        state = {"core2": {
            "channels": {"channelData": {"BROWSE_CHANNELID=POPULAR_FILTERS=": {"data": {"products": [
                {"productId": "123456789012"}, {"productId": "ABCDEFGHIJKL"}]}}}},
            "products": {"productSummaries": {
                "123456789012": {"title": "PC Game", "availableOn": ["PC"]},
                "ABCDEFGHIJKL": {"title": "Console Game", "availableOn": ["XboxSeriesX"]},
            }},
        }}
        with patch.object(games, "_get", return_value=Mock(text="window.__PRELOADED_STATE__ = " + json.dumps(state))):
            chart = games.xbox_chart()
        self.assertEqual([(item["title"], item["rank"]) for item in chart], [("Console Game", 2)])
        with patch.object(games, "_get", return_value=Mock(text="not a chart")):
            with self.assertRaisesRegex(RuntimeError, "format changed"):
                games.xbox_chart()

    def test_news_checks_title_date_publisher_and_url(self):
        rss = b"""<rss><channel>
          <item><title>Example Game Xbox update</title><link>https://news.google.com/rss/a</link>
          <pubDate>Sat, 12 Dec 2026 10:00:00 GMT</pubDate><source>Publisher</source></item>
          <item><title>Another game</title><link>https://news.google.com/rss/b</link>
          <pubDate>Sat, 12 Dec 2026 10:00:00 GMT</pubDate><source>Publisher</source></item>
          <item><title>Example Game old</title><link>https://news.google.com/rss/c</link>
          <pubDate>Sat, 12 Dec 2020 10:00:00 GMT</pubDate><source>Publisher</source></item>
          </channel></rss>"""
        with patch.object(games, "_get", return_value=Mock(content=rss)) as get:
            result = games.recent_news("Example Game (Xbox One)", datetime(2026, 12, 13, tzinfo=timezone.utc))
        self.assertEqual(len(result), 1)
        self.assertIn('"Example Game"', get.call_args.kwargs["params"]["q"])

    def test_unavailable_news_never_penalizes_only_one_game(self):
        chart = [{"title": "One", "rank": 1, "url": "https://example.com/1"},
                 {"title": "Two", "rank": 2, "url": "https://example.com/2"}]
        def news(title, now):
            if title == "One":
                raise RuntimeError("unavailable")
            return [{"publisher": "A"}] * 4
        summary = [{"game": "One", "clips": 5, "sources": 3, "median_retention": 75}]
        with patch.object(games, "xbox_chart", return_value=chart), patch.object(games, "recent_news", side_effect=news):
            result = games.recommend(summary)
        self.assertFalse(result["news_used"])
        self.assertEqual([item["score"] for item in result["games"]], [80, 78])
        self.assertEqual(result["games"][0]["channel"]["median_retention"], 75)
        self.assertTrue(result["warnings"])
