"""Web search for AURON.

Two engines:
  * Gemini with Google Search grounding, which reads the results and answers
    in prose. Used first when a Gemini key is set.
  * DuckDuckGo (the ``ddgs`` package), which returns raw results. Used when
    Gemini is unavailable, and by other parts of AURON that want links rather
    than an answer (``results`` and ``news``).

Every result row is ``{"title", "snippet", "url", "source"}``.
"""
from __future__ import annotations

import os
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

_GEMINI_MODEL = "gemini-flash-latest"
_NEWS_DEADLINE = 10.0   # seconds to wait for the faster of the two news engines


# ── DuckDuckGo ────────────────────────────────────────────────────────────────

def _ddgs():
    try:
        from ddgs import DDGS
    except ImportError:            # older installs ship the previous package name
        from duckduckgo_search import DDGS
    return DDGS()


def _row(item: dict, url_key: str) -> dict:
    return {
        "title": (item.get("title") or "").strip(),
        "snippet": (item.get("body") or "").strip(),
        "url": item.get(url_key) or "",
        "source": item.get("source") or "",
    }


def results(query: str, max_results: int = 6) -> list[dict]:
    """Plain web results for a query."""
    with _ddgs() as engine:
        return [_row(r, "href") for r in engine.text(query, max_results=max_results)]


def news(query: str, max_results: int = 8) -> list[dict]:
    """News articles for a query; falls back to web results if news search fails."""
    try:
        with _ddgs() as engine:
            return [_row(r, "url") for r in engine.news(query, max_results=max_results)]
    except Exception:
        return results(query, max_results)


def _as_text(heading: str, rows: list[dict], snippet_len: int = 300) -> str:
    rows = [r for r in rows if r.get("title")]
    if not rows:
        return f"Nothing found for: {heading}"
    out = [heading, ""]
    for i, r in enumerate(rows, 1):
        source = f" ({r['source']})" if r.get("source") else ""
        out.append(f"{i}. {r['title']}{source}")
        if r.get("snippet"):
            out.append(f"   {r['snippet'][:snippet_len]}")
        if r.get("url"):
            out.append(f"   {r['url']}")
    return "\n".join(out)


# ── Gemini grounded answers ───────────────────────────────────────────────────

def gemini_key_list() -> list[str]:
    """The live key first, then the backups saved in Settings."""
    try:
        from core.settings_store import gemini_keys
        keys = list(gemini_keys())
    except Exception:
        keys = []
    live = os.getenv("GEMINI_API_KEY", "").strip()
    if live and live not in keys:
        keys.insert(0, live)
    return keys


def answer(prompt: str) -> str:
    """Ask Gemini with Google Search turned on. Raises if no answer comes back.

    A key that is out of quota is skipped for the next saved key.
    """
    keys = gemini_key_list()
    if not keys:
        raise RuntimeError("no Gemini key")
    from google import genai

    last_error: Exception = RuntimeError("no answer")
    for key in keys:
        client = genai.Client(api_key=key)   # keep a reference: the SDK closes unreferenced clients
        try:
            reply = client.models.generate_content(
                model=_GEMINI_MODEL, contents=prompt,
                config={"tools": [{"google_search": {}}]},
            )
        except Exception as e:
            last_error = e
            if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                continue
            raise
        parts = reply.candidates[0].content.parts if reply.candidates else []
        text = "".join(p.text for p in parts if getattr(p, "text", None)).strip()
        if text:
            return text
        last_error = RuntimeError("empty answer")
    raise RuntimeError(str(last_error).split(".")[0])


def _answer_or_results(prompt: str, fallback_query: str, n: int = 6) -> str:
    try:
        return answer(prompt)
    except Exception as e:
        print(f"[WebSearch] Gemini unavailable ({e}); using DuckDuckGo")
        return _as_text(f"Search results for: {fallback_query}", results(fallback_query, n))


# ── Modes ─────────────────────────────────────────────────────────────────────

def _latest_news(topic: str) -> str:
    """Ask both engines at once and use whichever answers first."""
    prompt = f"Latest news today about {topic}." if topic else "Top world news today."
    query = topic or "world news today"
    jobs = {
        "gemini": lambda: answer(prompt),
        "ddg": lambda: _as_text(f"Latest news: {query}", news(query), 160),
    }
    pool = ThreadPoolExecutor(max_workers=2)
    pending = {pool.submit(fn) for fn in jobs.values()}
    try:
        while pending:
            done, pending = wait(pending, timeout=_NEWS_DEADLINE, return_when=FIRST_COMPLETED)
            if not done:
                break
            for fut in done:
                try:
                    text = fut.result()
                except Exception:
                    continue
                if text and not text.startswith("Nothing found"):
                    return text
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return f"I couldn't find news about {topic or 'today'} right now."


def _compare(items: list[str], aspect: str) -> str:
    prompt = f"Compare {', '.join(items)} on {aspect}. Give concrete facts and figures for each."
    try:
        return answer(prompt)
    except Exception:
        pass
    sections = [f"Comparison of {', '.join(items)} ({aspect})"]
    for item in items:
        try:
            rows = results(f"{item} {aspect}", 3)
        except Exception:
            rows = []
        sections.append(f"\n{item}:")
        sections += [f"  - {r['snippet'][:200]} ({r['url']})" for r in rows[:2] if r.get("snippet")]
    return "\n".join(sections)


def web_search(parameters: dict | None = None, response=None, player=None, session_memory=None) -> str:
    args = parameters or {}
    query = " ".join(str(args.get("query") or "").split())
    mode = str(args.get("mode") or "search").strip().lower()
    items = [str(i).strip() for i in (args.get("items") or []) if str(i).strip()]
    aspect = str(args.get("aspect") or "").strip() or "overall"

    if items:
        mode = "compare"
    if not query and not items:
        return "What should I search for?"
    if player is not None and hasattr(player, "write_log"):
        try:
            player.write_log(f"[Search:{mode}] {query or ', '.join(items)}")
        except Exception:
            pass

    try:
        if mode == "compare":
            return _compare(items or [query], aspect)
        if mode == "news":
            return _latest_news(query)
        if mode == "research":
            return _answer_or_results(
                f"Explain {query} thoroughly: background, key facts, the current situation "
                "and anything commonly misunderstood.", query, 10)
        if mode == "price":
            return _answer_or_results(f"What does {query} cost today? Give current prices and where.",
                                      f"{query} price", 6)
        return _answer_or_results(query, query)
    except Exception as e:
        return f"The search didn't work: {e}"


TOOL = {
    "name": "web_search",
    "description": "Searches the web. Use for ANY question about current facts, events, prices, or topics — always prefer this over guessing. Modes: 'search' (default), 'news' (latest headlines on a topic), 'research' (deep comprehensive answer), 'price' (product cost lookup), 'compare' (side-by-side comparison of items).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING", "description": "Search query or topic"},
            "mode": {"type": "STRING", "description": "search | news | research | price | compare"},
            "items": {"type": "ARRAY", "items": {"type": "STRING"}, "description": "Items to compare (compare mode)"},
            "aspect": {"type": "STRING", "description": "Comparison aspect: price | specs | reviews | features"},
        },
        "required": ["query"],
    },
    "handler": web_search,
}
