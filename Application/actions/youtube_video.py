"""YouTube: play the best match, search, summarise a video, video details,
and what's popular this week.

YouTube's pages carry their results as a JSON blob (``ytInitialData``); AURON
reads videos from it instead of matching raw HTML. Summaries use the
video's captions when ``youtube_transcript_api`` can fetch them, otherwise
Gemini watches the video from its URL.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept-Language": "en-IN,en;q=0.9",
}
_VIDEOS_ONLY = "EgIQAQ%3D%3D"            # search filter: type = video
_POPULAR_THIS_WEEK = "CAMSBAgDEAE%3D"    # sort by views, uploaded this week, videos
_ID = re.compile(r"(?:v=|/v/|youtu\.be/|/embed/|/shorts/|/live/)([A-Za-z0-9_-]{11})")


def _fetch(url: str, timeout: float = 12) -> str:
    with urllib.request.urlopen(urllib.request.Request(url, headers=_HEADERS), timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def video_id(url: str) -> str | None:
    m = _ID.search(url or "")
    return m.group(1) if m else None


def _initial_data(html: str) -> dict:
    m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});\s*</script>", html, re.DOTALL)
    return json.loads(m.group(1)) if m else {}


def _text(node) -> str:
    if not isinstance(node, dict):
        return ""
    if "simpleText" in node:
        return node["simpleText"]
    if "content" in node:
        return node["content"]
    return "".join(r.get("text", "") for r in node.get("runs", []))


def videos_in(data: dict, limit: int = 10) -> list[dict]:
    """Videos (not Shorts or channels) found anywhere in a ytInitialData tree."""
    found, seen, stack = [], set(), [data]
    while stack and len(found) < limit:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(reversed(node))
            continue
        if not isinstance(node, dict):
            continue
        video = node.get("videoRenderer")
        if isinstance(video, dict) and video.get("videoId") not in seen:
            seen.add(video["videoId"])
            found.append({"id": video["videoId"], "title": _text(video.get("title")),
                          "channel": _text(video.get("ownerText")),
                          "length": _text(video.get("lengthText")),
                          "views": _text(video.get("shortViewCountText"))})
            continue
        lockup = node.get("lockupViewModel")
        if isinstance(lockup, dict) and str(lockup.get("contentType", "")).endswith("VIDEO"):
            vid = lockup.get("contentId")
            meta = (lockup.get("metadata") or {}).get("lockupMetadataViewModel") or {}
            rows = ((meta.get("metadata") or {}).get("contentMetadataViewModel") or {}).get("metadataRows") or []
            channel = _text(((rows[0].get("metadataParts") or [{}])[0].get("text")) if rows else {})
            if vid and vid not in seen:
                seen.add(vid)
                found.append({"id": vid, "title": _text(meta.get("title")), "channel": channel,
                              "length": "", "views": ""})
            continue
        stack.extend(reversed(list(node.values())))
    return found


def search(query: str, sp: str = _VIDEOS_ONLY, limit: int = 10, region: str = "IN") -> list[dict]:
    url = (f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
           f"&sp={sp}&gl={region}&hl=en")
    return videos_in(_initial_data(_fetch(url)), limit)


def _open(url: str) -> None:
    from actions.browser_control import browsers, open_in_browser
    open_in_browser(url)
    browsers.last_opened_url = url


# ── Actions ──────────────────────────────────────────────────────────────────

def play(a: dict) -> str:
    query = str(a.get("query") or "").strip()
    if not query:
        return "What should I play?"
    try:
        hits = search(query, limit=1)
    except Exception:
        hits = []
    if hits:
        _open(f"https://www.youtube.com/watch?v={hits[0]['id']}")
        by = f" by {hits[0]['channel']}" if hits[0]["channel"] else ""
        return f"Playing \"{hits[0]['title']}\"{by}."
    _open(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}")
    return f"I opened the YouTube results for {query}."


def search_page(a: dict) -> str:
    query = str(a.get("query") or "").strip()
    if not query:
        return "What should I search YouTube for?"
    _open(f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}")
    try:
        hits = search(query, limit=5)
    except Exception:
        hits = []
    if not hits:
        return f"I opened the YouTube results for {query}."
    lines = [f"Top results for {query}:"]
    lines += [f"{i}. {h['title']}" + (f" ({h['channel']})" if h["channel"] else "") for i, h in enumerate(hits, 1)]
    return "\n".join(lines)


def _which_video(a: dict) -> str | None:
    """The video the user means: the url given, else the last YouTube page AURON opened, else the clipboard."""
    candidates = [str(a.get("url") or "")]
    try:
        from actions.browser_control import browsers
        candidates.append(browsers.last_opened_url)
    except Exception:
        pass
    try:
        from actions.computer_control import clipboard_text
        candidates.append(clipboard_text()[:300])
    except Exception:
        pass
    return next((video_id(c) for c in candidates if video_id(c)), None)


def _captions(vid: str) -> str:
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return ""
    languages = ["en", "en-IN", "hi", "te", "ta"]
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):                       # 1.x
            listing = api.list(vid)
            try:
                chosen = listing.find_transcript(languages)
            except Exception:
                chosen = next(iter(listing))
            return " ".join(s.text for s in chosen.fetch())
        rows = YouTubeTranscriptApi.get_transcript(vid, languages=languages)   # 0.x
        return " ".join(r["text"] for r in rows)
    except Exception:
        return ""


def summarize(a: dict, speak=None) -> str:
    vid = _which_video(a)
    if not vid:
        return "Which video? Give me its link, or copy the link and ask again."
    url = f"https://www.youtube.com/watch?v={vid}"
    if speak:
        try:
            speak("Give me a moment to go through the video.")
        except Exception:
            pass
    prompt = ("Summarise this YouTube video: one sentence on what it is about, then the 3 to 6 most "
              "useful points. Write in English.")
    captions = _captions(vid)
    try:
        if captions:
            from actions.file_processor import ask
            summary = ask(f"{prompt}\n\nTranscript:\n{captions[:80_000]}")
        else:
            summary = _gemini_watch(url, prompt)
    except Exception as e:
        return f"I couldn't summarise that video: {str(e)[:160]}"
    if a.get("save"):
        from actions.file_controller import folder
        path = folder("documents") / f"YouTube summary {datetime.now():%Y-%m-%d %H.%M}.txt"
        path.write_text(f"{url}\n\n{summary}\n", encoding="utf-8")
        return f"{summary}\n\nSaved to {path}."
    return summary


def _gemini_watch(url: str, prompt: str) -> str:
    from actions.web_search import gemini_key_list
    from google import genai
    from google.genai import types

    last = None
    for key in gemini_key_list():
        client = genai.Client(api_key=key)
        try:
            reply = client.models.generate_content(
                model="gemini-flash-latest",
                contents=types.Content(parts=[types.Part(file_data=types.FileData(file_uri=url)),
                                              types.Part(text=prompt)]))
            if reply.text:
                return reply.text.strip()
        except Exception as e:
            last = e
            if "429" in str(e):
                continue
            break
    raise RuntimeError(str(last) if last else "this video has no captions and no Gemini key is set")


def info(a: dict) -> str:
    vid = _which_video(a)
    if not vid:
        return "Which video? Give me its link."
    url = f"https://www.youtube.com/watch?v={vid}"
    details = {}
    try:
        details = json.loads(_fetch(f"https://www.youtube.com/oembed?format=json&url={urllib.parse.quote(url)}"))
    except Exception:
        pass
    lines = [details.get("title", url)]
    if details.get("author_name"):
        lines.append(f"Channel: {details['author_name']}")
    try:
        page = _fetch(url)
        views = re.search(r'"viewCount":"(\d+)"', page)
        length = re.search(r'"lengthSeconds":"(\d+)"', page)
        date = re.search(r'"publishDate":"([^"]+)"', page)
        if views:
            lines.append(f"Views: {int(views.group(1)):,}")
        if length:
            s = int(length.group(1))
            lines.append(f"Length: {s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"Length: {s // 60}:{s % 60:02d}")
        if date:
            lines.append(f"Published: {date.group(1)[:10]}")
    except Exception:
        pass
    return "\n".join(lines)


def trending(a: dict) -> str:
    region = str(a.get("region") or "IN").upper()
    topic = str(a.get("query") or "").strip()
    try:
        hits = search(topic or "trending today", sp=_POPULAR_THIS_WEEK, limit=8, region=region)
    except Exception:
        hits = []
    if not hits:
        return "I couldn't get this week's popular videos right now."
    lines = ["Most-watched videos uploaded this week" + (f" about {topic}" if topic else "") + ":"]
    lines += [f"{i}. {h['title']}" + (f" ({h['channel']})" if h["channel"] else "") for i, h in enumerate(hits, 1)]
    return "\n".join(lines)


def youtube_video(parameters: dict | None = None, response=None, player=None, session_memory=None, speak=None) -> str:
    a = dict(parameters or {})
    action = str(a.get("action") or "play").strip().lower()
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[youtube] {action} {a.get('query') or a.get('url') or ''}".rstrip())
        except Exception:
            pass
    handlers = {"play": play, "search": search_page, "get_info": info, "info": info, "trending": trending}
    try:
        if action == "summarize":
            return summarize(a, speak)
        if action in handlers:
            return handlers[action](a)
        return "For YouTube I can play, search, summarize, get_info or show trending videos."
    except Exception as e:
        return f"YouTube didn't respond as expected: {str(e)[:160]}"


TOOL = {
    "name": "youtube_video",
    "description": "Controls YouTube. Use for: playing videos, searching, summarizing a video's content, getting video info, or showing this week's popular videos.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "play | search | summarize | get_info | trending (default: play)"},
            "query": {"type": "STRING", "description": "What to play or search for (or a topic for trending)"},
            "save": {"type": "BOOLEAN", "description": "Save the summary to Documents (summarize only)"},
            "region": {"type": "STRING", "description": "Country code for trending, e.g. IN, US"},
            "url": {"type": "STRING", "description": "Video link for summarize / get_info"},
        },
        "required": [],
    },
    "handler": youtube_video,
}
