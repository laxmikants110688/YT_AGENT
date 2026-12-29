"""Item #6: Comment-Section Idea Miner + 1-Click Reply Short Generator."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import requests
from pydantic import BaseModel

import brand_kit
import job_checkpoints
import ollama_server
import shorts_agent
import visual_cards


YOUTUBE_API_ROOT = "https://www.googleapis.com/youtube/v3"
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_QUESTION_TRIGGERS = (
    "?", "how ", "why ", "what ", "which ", "where ", "can you", "could you",
    "please make", "do next", "explain", "tutorial", "build", "loadout", "vs ",
)


class ReplyScript(BaseModel):
    title: str
    hook: str
    narration: str


def extract_video_id(video_or_url: str) -> str:
    raw = str(video_or_url or "").strip()
    if _VIDEO_ID_RE.fullmatch(raw):
        return raw
    parsed = urlsplit(raw)
    host = (parsed.hostname or "").lower()
    if host in {"youtu.be"}:
        candidate = parsed.path.strip("/").split("/")[0]
        if _VIDEO_ID_RE.fullmatch(candidate):
            return candidate
    if host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        q_id = (parse_qs(parsed.query).get("v") or [""])[0]
        if _VIDEO_ID_RE.fullmatch(q_id):
            return q_id
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) >= 2 and parts[0] in {"shorts", "embed", "live"} and _VIDEO_ID_RE.fullmatch(parts[1]):
            return parts[1]
    raise ValueError("Enter a valid YouTube video URL or 11-character video ID.")


def score_comment_opportunity(text: str, likes: int, replies: int) -> tuple[float, list[str]]:
    """Score a viewer comment for Reply-Short potential based on demand signals."""
    lower = text.casefold()
    reasons: list[str] = []
    score = min(40.0, float(likes) * 0.5 + float(replies) * 2.0)
    if "?" in text:
        score += 28.0
        reasons.append("Direct viewer question")
    if any(tok in lower for tok in ("can you", "please make", "do next", "cover ", "explain ")):
        score += 24.0
        reasons.append("Explicit video request")
    if any(tok in lower for tok in ("build", "loadout", "settings", "boss", "lore", "secret", "tip", "guide")):
        score += 14.0
        reasons.append("High-intent gaming keyword")
    if any(tok in lower for tok in ("disagree", "wrong", "actually", "better than", "overrated", "underrated")):
        score += 18.0
        reasons.append("Debate / hot-take hook")
    if 20 <= len(text) <= 180:
        score += 10.0
    elif len(text) < 12:
        score -= 20.0
    return round(max(0.0, min(100.0, score)), 1), reasons or ["Engaged comment"]


def mine_video_comments(
    video_or_url: str,
    *,
    api_key: str | None = None,
    max_results: int = 40,
    http_client: Any = requests,
) -> dict[str, Any]:
    """Fetch top comments via YouTube Data API v3 and rank best Reply-Short opportunities."""
    video_id = extract_video_id(video_or_url)
    key = (api_key if api_key is not None else os.getenv("YOUTUBE_API_KEY", "")).strip()
    if not key:
        raise RuntimeError("YOUTUBE_API_KEY is required in .env to mine YouTube comments.")
    limit = max(5, min(100, int(max_results)))
    try:
        resp = http_client.get(
            f"{YOUTUBE_API_ROOT}/commentThreads",
            params={
                "part": "snippet",
                "videoId": video_id,
                "order": "relevance",
                "textFormat": "plainText",
                "maxResults": limit,
                "key": key,
            },
            timeout=(5, 20),
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        raise RuntimeError(f"Could not fetch YouTube comments for {video_id}: {exc}") from exc

    ideas: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        top = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
        text = html.unescape(" ".join(str(top.get("textDisplay") or "").split()))
        if not text:
            continue
        author = str(top.get("authorDisplayName") or "@viewer").strip()
        likes = int(top.get("likeCount") or 0)
        replies = int((item.get("snippet") or {}).get("totalReplyCount") or 0)
        score, reasons = score_comment_opportunity(text, likes, replies)
        is_question = "?" in text or any(t in text.casefold() for t in _QUESTION_TRIGGERS)
        ideas.append({
            "comment_id": str(item.get("id") or ""),
            "author": author,
            "text": text[:280],
            "likes": likes,
            "replies": replies,
            "published_at": str(top.get("publishedAt") or ""),
            "opportunity_score": score,
            "is_question": is_question,
            "reasons": reasons,
            "suggested_hook": f"Answering {author}'s question in 30 seconds" if is_question else f"Reacting to {author}'s take",
        })
    ideas.sort(key=lambda item: (-item["opportunity_score"], -item["likes"]))
    return {
        "video_id": video_id,
        "video_url": f"https://www.youtube.com/watch?v={video_id}",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "total_scanned": len(ideas),
        "ideas": ideas[:20],
    }


def render_reply_short(config: dict[str, Any], job_dir: Path) -> Path:
    """Turn a mined viewer comment into a Reply Short with a 0-3.8s comment bubble overlay."""
    game = str(config.get("game", "")).strip() or "Gaming"
    author = str(config.get("author", "@viewer")).strip()
    comment_text = str(config.get("comment_text", "")).strip()
    likes = int(config.get("likes") or 0)
    selector = str(config.get("selector", "ollama")).strip().lower()
    tts_provider = str(config.get("tts_provider", "kokoro")).strip().lower()
    b_roll = [Path(p) for p in (config.get("b_roll") or []) if Path(p).is_file()]
    kit = brand_kit.validate_brand_kit(config.get("brand_kit"))
    if not comment_text:
        raise ValueError("Comment text is required to generate a Reply Short.")
    if not b_roll:
        raise ValueError("Select at least one B-roll clip for the Reply Short.")

    checkpoint = job_checkpoints.JobCheckpoint(job_dir, "reply-short")
    script_file = job_dir / "reply_script.json"

    if checkpoint.verify_files("script_or_select", ("script",)):
        reply = ReplyScript.model_validate_json(script_file.read_text(encoding="utf-8"))
    else:
        try:
            print(f"[1/4] Drafting Reply Short for {author}'s comment...", flush=True)
            dna = brand_kit.prompt_guidance(kit)
            prompt = (
                f"Write a crisp 25-45 second YouTube Reply Short answering a viewer comment about {game}.\n"
                f"{dna}\n"
                f"VIEWER ({author}): {comment_text}\n"
                "Open by immediately addressing their question/point in the first 3 seconds, give a clear, "
                "helpful, engaging gamer-to-gamer answer (65-115 words), and close with a follow-up question "
                "for the comments. Do not invent unverified facts.\n"
                "Return only valid JSON with fields: title, hook, narration."
            )
            if selector == "gemini":
                raw = shorts_agent._request_gemini_json(prompt, ReplyScript, "reply short script")
            elif selector == "openai":
                raw = shorts_agent._request_openai_json(prompt, "reply short script")
            elif selector in {"copilot", "antigravity"}:
                raw = shorts_agent._request_agent_json_with_retry(prompt, selector, ReplyScript, "reply short script")
            else:
                raw = shorts_agent._request_ollama_json(
                    prompt, think=False, num_ctx=4096, num_predict=1000,
                    task_description="writing reply short script", response_schema=ReplyScript,
                )
            reply = ReplyScript.model_validate_json(raw)
            shorts_agent._atomic_write_text(script_file, reply.model_dump_json(indent=2))
            checkpoint.mark_completed("script_or_select", {"script": str(script_file)})
        except Exception as exc:
            checkpoint.mark_failed("script_or_select", str(exc))
            raise

    if selector == "ollama":
        ollama_server.unload_all_models()

    ext = ".wav" if tts_provider == "kokoro" else ".mp3"
    audio_path = job_dir / f"reply_voice{ext}"
    if not checkpoint.verify_files("audio", ("audio",)):
        try:
            print(f"[2/4] Synthesizing Reply Short narration with {tts_provider}...", flush=True)
            if tts_provider == "elevenlabs":
                shorts_agent._generate_elevenlabs_audio(reply.narration, audio_path)
            else:
                shorts_agent._generate_kokoro_audio(reply.narration, audio_path)
            checkpoint.mark_completed("audio", {"audio": str(audio_path)})
        except Exception as exc:
            checkpoint.mark_failed("audio", str(exc))
            raise

    print("[3/4] Rendering Reply Short with comment-bubble overlay & kinetic captions...", flush=True)
    duration = shorts_agent.get_video_duration(audio_path)
    bubble_png = job_dir / "comment_bubble.png"
    visual_cards.render_comment_bubble(
        bubble_png,
        author=author,
        comment_text=comment_text,
        likes=likes,
        canvas_size=(1080, 1920),
        kit=kit,
    )
    ass_path = job_dir / "reply_captions.ass"
    words = shorts_agent.transcribe_video_words(audio_path)
    caption_clip = shorts_agent.ShortClipCandidate(
        clip_id=1, start_sec=0.0, end_sec=duration, virality_score=85,
        hook_banner_text=reply.hook[:40], focal_pointer_label="REPLY",
        cta_overlay_text=kit["default_cta"], raw_title=reply.title[:24] or "Viewer Reply",
        two_emojis="💬🎮", niche_tags=[game, "ViewerQuestion", "Shorts"],
        reasoning="Reply to top viewer comment.",
    )
    shorts_agent.build_playbook_ass(caption_clip, words, ass_path, kit["font_name"], include_playbook_overlays=False)

    output_dir = job_dir / "shorts_ready"
    output_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", reply.title).strip("_")[:40] or "Reply_Short"
    out_mp4 = output_dir / f"reply_{safe_title}_{run_id}.mp4"
    partial = out_mp4.with_suffix(".partial.mp4")
    montage = job_dir / ".reply_broll.mp4"

    try:
        bg_video = shorts_agent._create_broll_montage(b_roll, montage)
        escaped_ass = ass_path.resolve().as_posix().replace(":", "\\:").replace("'", "\\'")
        has_bg_audio = shorts_agent._video_has_audio(bg_video)
        audio_filter = (
            "[1:a]asplit=2[voice][vside];"
            "[0:a][vside]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[game];"
            "[game][voice]amix=inputs=2:duration=shortest:normalize=0,loudnorm=I=-14:LRA=7:TP=-1.5[aout]"
            if has_bg_audio
            else "[1:a]loudnorm=I=-14:LRA=7:TP=-1.5[aout]"
        )
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(bg_video),
            "-i", str(audio_path),
            "-loop", "1", "-i", str(bubble_png),
            "-filter_complex",
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1[base];"
            "[base][2:v]overlay=0:0:shortest=1:enable='between(t,0,4.0)'[bubbled];"
            f"[bubbled]subtitles=filename='{escaped_ass}',format=yuv420p[vout];{audio_filter}",
            "-map", "[vout]", "-map", "[aout]",
            "-t", f"{duration:.3f}", "-shortest",
            *shorts_agent._video_encoder_args(19),
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(partial),
        ]
        subprocess.run(cmd, check=True)
        shorts_agent.validate_short_export(partial, duration)
        partial.replace(out_mp4)
        checkpoint.mark_completed("render", {"video": str(out_mp4)})
    except Exception as exc:
        checkpoint.mark_failed("render", str(exc))
        raise
    finally:
        partial.unlink(missing_ok=True)
        montage.unlink(missing_ok=True)

    print("[4/4] Saving Reply Short manifest...", flush=True)
    manifest = {
        "format": "reply-short",
        "game": game,
        "title": reply.title,
        "hook": reply.hook,
        "narration": reply.narration,
        "replied_comment": {"author": author, "text": comment_text, "likes": likes},
        "tts_provider": tts_provider,
        "duration_seconds": round(duration, 2),
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    shorts_agent._atomic_write_text(out_mp4.with_suffix(".sources.json"), json.dumps(manifest, ensure_ascii=False, indent=2))
    checkpoint.mark_completed("package", {"video": str(out_mp4)})
    print(f"[ReplyShort] Created {out_mp4.name} ({duration:.1f}s)", flush=True)
    return out_mp4


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    job_dir = os.getenv("YT_AGENT_WEB_JOB_DIR", "").strip()
    if not job_dir:
        raise RuntimeError("Reply Short requires YT_AGENT_WEB_JOB_DIR.")
    shorts_agent.verify_system_tools()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    render_reply_short(config, Path(job_dir))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
