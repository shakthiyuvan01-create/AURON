"""
core/llm_client.py: one-shot text generation for AURON's helper tools.

chat(prompt, system) asks AURON's provider chain (core.providers, in the
order set in Settings) and, if every provider fails, Gemini directly. The
live voice conversation does not use this; it talks to Gemini Live.
"""
from __future__ import annotations

import json
import os


def _gemini_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if key:
        return key
    try:
        from core.app_paths import api_keys_file
        return str(json.loads(api_keys_file().read_text(encoding="utf-8")).get("gemini_api_key", "")).strip()
    except Exception:
        return ""


def _gemini(prompt: str, system: str | None, timeout: int) -> str:
    key = _gemini_key()
    if not key:
        raise RuntimeError("No AI provider answered and no Gemini API key is set. "
                           "Add one in Settings > AI providers.")
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=timeout * 1000))
    reply = client.models.generate_content(
        model=os.environ.get("AURON_TEXT_MODEL", "gemini-2.5-flash"),
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system) if system else None,
    )
    return (reply.text or "").strip()


def chat(prompt: str, system: str | None = None, timeout: int = 120) -> str:
    """Answer `prompt` with the first AI provider that works."""
    try:
        from core.providers import AI
        out = AI.generate(prompt, system=system or "", max_tokens=4000)
        if out and not str(out).startswith("[AI error"):
            return str(out).strip()
    except Exception as exc:
        print(f"[llm_client] provider chain failed: {exc}")
    return _gemini(prompt, system, timeout)
