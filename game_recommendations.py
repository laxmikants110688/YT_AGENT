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


def _strip_markup(value: str) -> str:
    value = re.sub(r"<[^>]*>", " ", value or "")
    value = re.sub(r"\[[^\]]+\]", " ", value)
    return html.unescape(re.sub(r"\s+", " ", value)).strip()


def steam_breakouts(hours: int = 72) -> dict:
    """Discover Steam top played games, breakout rank climbers (+10 ranks), and recent patch news."""
    now = datetime.now(timezone.utc)
    warnings: list[str] = []
    steamspy: dict[str, dict] = {}
    try:
        raw = _get("https://steamspy.com/api.php", params={"request": "top100in2weeks"}).json()
        if isinstance(raw, dict):
            steamspy = {str(val.get("appid")): val for val in raw.values() if isinstance(val, dict) and val.get("appid")}
    except (RuntimeError, ValueError, AttributeError) as exc:
        warnings.append(f"SteamSpy lookup unavailable: {exc}")

    top: list[dict] = []
    breakouts: list[dict] = []
    try:
        chart = _get("https://api.steampowered.com/ISteamChartsService/GetMostPlayedGames/v1/").json()
        ranks = (chart.get("response") or {}).get("ranks") or []
        for index, item in enumerate(ranks):
            if not isinstance(item, dict):
                continue
            appid = str(item.get("appid", "")).strip()
            if not appid.isdigit():
                continue
            spy = steamspy.get(appid, {})
            rank = item.get("rank")
            last_week = item.get("last_week_rank")
            rank_jump = (
                (last_week - rank)
                if isinstance(rank, int) and isinstance(last_week, int) and last_week > 0
                else (60 if last_week == 0 else 0)
            )
            game = {
                "appid": appid,
                "title": str(spy.get("name") or f"Steam App {appid}").strip(),
                "rank": rank,
                "last_week_rank": last_week,
                "rank_jump": rank_jump,
                "ccu": int(spy.get("ccu") or 0),
                "url": f"https://store.steampowered.com/app/{appid}/",
                "is_breakout": index >= 10,
            }
            if index < 10:
                top.append(game)
            elif 10 <= index < 60 and (last_week == 0 or rank_jump >= 10):
                breakouts.append(game)
        breakouts = breakouts[:6]
    except (RuntimeError, ValueError, AttributeError) as exc:
        warnings.append(f"Steam live charts unavailable: {exc}")

    if not top and steamspy:
        ranked = sorted(steamspy.values(), key=lambda g: int(g.get("ccu") or 0), reverse=True)
        for index, item in enumerate(ranked[:10], 1):
            appid = str(item["appid"])
            top.append({
                "appid": appid,
                "title": str(item.get("name") or f"Steam App {appid}").strip(),
                "rank": index,
                "last_week_rank": None,
                "rank_jump": 0,
                "ccu": int(item.get("ccu") or 0),
                "url": f"https://store.steampowered.com/app/{appid}/",
                "is_breakout": False,
            })

    if not top and not breakouts:
        raise RuntimeError("Steam charts and SteamSpy are currently unavailable.")

    since = now - timedelta(hours=max(1, int(hours)))
    discovered = top + breakouts

    def fetch_patch_news(game: dict) -> dict:
        try:
            data = _get(
                "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/",
                params={"appid": game["appid"], "count": 3, "maxlength": 280},
            ).json()
            articles = []
            for item in (data.get("appnews") or {}).get("newsitems") or []:
                ts = item.get("date")
                if not isinstance(ts, (int, float)):
                    continue
                published = datetime.fromtimestamp(ts, timezone.utc)
                if published >= since:
                    articles.append({
                        "title": _strip_markup(str(item.get("title", ""))),
                        "published": published.isoformat(),
                        "summary": _strip_markup(str(item.get("contents", "")))[:260],
                        "url": str(item.get("url", "")).strip(),
                    })
            return {**game, "patch_news": articles}
        except (RuntimeError, ValueError, OSError) as exc:
            return {**game, "patch_news": [], "news_error": str(exc)}

    with ThreadPoolExecutor(max_workers=5) as executor:
        enriched = list(executor.map(fetch_patch_news, discovered))

    by_id = {item["appid"]: item for item in enriched}
    return {
        "generated_at": now.isoformat(),
        "source": "Steam Charts + SteamSpy + Steam News API",
        "window_hours": max(1, int(hours)),
        "top_games": [by_id[g["appid"]] for g in top if g["appid"] in by_id],
        "breakout_games": [by_id[g["appid"]] for g in breakouts if g["appid"] in by_id],
        "warnings": warnings,
        "method": (
            "Breakouts are Steam titles ranked #11-#60 that newly entered the chart or jumped "
            "at least 10 ranks week-over-week, paired with official Steam patch notes from the last "
            f"{max(1, int(hours))} hours."
        ),
    }
