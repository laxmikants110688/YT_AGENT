"""Discover Xbox games using a public chart and recent, attributed news."""

import html
import json
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import requests


CHART_URL = "https://www.xbox.com/en-US/games/browse/Popular"
HEADERS = {"User-Agent": "ShortsStudio/1.0 (Xbox game research)"}


def _get(url, **kwargs):
    try:
        response = requests.get(url, headers=HEADERS, timeout=(5, 15), **kwargs)
        response.raise_for_status()
        return response
    except requests.RequestException as exc:
        raise RuntimeError(f"Research source unavailable: {exc}") from exc


def xbox_chart():
    response = _get(CHART_URL)
    marker = "window.__PRELOADED_STATE__ = "
    start = response.text.find(marker)
    if start < 0:
        raise RuntimeError("Xbox chart format changed; no structured chart was found.")
    try:
        state, _ = json.JSONDecoder().raw_decode(response.text[start + len(marker):].lstrip())
        core = state["core2"]
        products = core["channels"]["channelData"]["BROWSE_CHANNELID=POPULAR_FILTERS="]["data"]["products"]
        summaries = core["products"]["productSummaries"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Xbox chart format changed; product data could not be read.") from exc
    if not isinstance(products, list) or not isinstance(summaries, dict):
        raise RuntimeError("Xbox chart returned invalid product data.")
    games = []
    seen = set()
    for rank, product in enumerate(products, 1):
        if not isinstance(product, dict):
            continue
        identifier = product.get("productId")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Z0-9]{12}", identifier):
            continue
        info = summaries.get(identifier)
        if not isinstance(info, dict):
            continue
        title, platforms = info.get("title"), info.get("availableOn")
        if (not isinstance(title, str) or not title.strip() or not isinstance(platforms, list)
                or not any(platform in platforms for platform in ("XboxOne", "XboxSeriesX"))):
            continue
        key = title.casefold().strip()
        if key in seen:
            continue
        seen.add(key)
        games.append({"title": title.strip(), "rank": rank,
                      "url": f"https://www.xbox.com/en-US/games/store/a/{identifier}"})
        if len(games) == 8:
            break
    if not games:
        raise RuntimeError("Xbox chart contains no readable console games.")
    return games


def _normalized(value):
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def recent_news(title, now):
    search_title = re.sub(r"\s*(?:-\s*Xbox|\(Xbox[^)]*\))\s*$", "", title, flags=re.IGNORECASE)
    search_title = search_title.replace("®", "").replace("™", "").strip()
    if not search_title:
        raise RuntimeError("The chart game title cannot be searched safely.")
    response = _get("https://news.google.com/rss/search", params={
        "q": f'"{search_title}" xbox game when:30d', "hl": "en-US", "gl": "US", "ceid": "US:en",
    })
    try:
        root = ET.fromstring(response.content)
    except ET.ParseError as exc:
        raise RuntimeError("Google News returned invalid RSS.") from exc
    items, seen = [], set()
    needle = _normalized(search_title)
    for item in root.findall(".//item"):
        headline = html.unescape(item.findtext("title", "")).strip()
        link = item.findtext("link", "").strip()
        publisher = item.findtext("source", "").strip()
        try:
            published = parsedate_to_datetime(item.findtext("pubDate", ""))
            parsed_link = urlsplit(link)
        except (ValueError, TypeError, OverflowError):
            continue
        if (not headline or not publisher or not needle or needle not in _normalized(headline)
                or published is None or published.tzinfo is None
                or not now - timedelta(days=30) <= published <= now
                or parsed_link.scheme != "https"
                or parsed_link.hostname != "news.google.com"
                or link in seen):
            continue
        seen.add(link)
        items.append({"title": headline, "url": link, "publisher": publisher,
                      "published": published.astimezone(timezone.utc).isoformat()})
        if len(items) == 4:
            break
    return items


def recommend(channel_summary=None):
    games = xbox_chart()
    now = datetime.now(timezone.utc)
    warnings = []

    def research(game):
        try:
            return recent_news(game["title"], now), None
        except RuntimeError as exc:
            return [], str(exc)

    with ThreadPoolExecutor(max_workers=4) as executor:
        reports = list(executor.map(research, games))
    news_used = all(error is None for _, error in reports)
    for game, (news, error) in zip(games, reports):
        if error:
            warnings.append(f'{game["title"]}: {error}')
        game["news"] = news
        game["news_available"] = error is None
        game["score"] = max(0, 80 - (game["rank"] - 1) * 2)
        if news_used:
            game["score"] += min(20, len({item["publisher"].casefold() for item in news}) * 5)
        game["channel"] = None
        for item in channel_summary or []:
            if (isinstance(item, dict) and isinstance(item.get("game"), str)
                    and _normalized(item["game"]) == _normalized(game["title"])
                    and type(item.get("clips")) is int and item["clips"] >= 5
                    and type(item.get("sources")) is int and item["sources"] >= 3
                    and isinstance(item.get("median_retention"), (int, float))
                    and not isinstance(item["median_retention"], bool)
                    and math.isfinite(item["median_retention"])):
                game["channel"] = item
                break
    games.sort(key=lambda game: (-game["score"], game["rank"]))
    if not news_used:
        warnings.append("News was unavailable for at least one game; ranking uses the Xbox chart only.")
    return {"generated_at": now.isoformat(), "market": "US", "chart_url": CHART_URL,
            "games": games, "warnings": warnings, "news_used": news_used,
            "method": "Exploratory score: Xbox chart position (up to 80) plus up to 20 for distinct recent news publishers. Not measured growth or a prediction. Channel retention is descriptive and does not change the score."}
