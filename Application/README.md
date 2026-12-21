<div align="center">

<img src="assets/logo/auron-logo.png" alt="AURON logo" width="160"/>

# 🤖 AURON

**The Ultimate Cross-Platform Personal AI Assistant**

[![Made by Yuvan](https://img.shields.io/badge/Made%20by-Yuvan-gold?style=for-the-badge)](https://github.com)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?style=for-the-badge&logo=python)](https://python.org)
[![Voice](https://img.shields.io/badge/Real--Time-Voice-purple?style=for-the-badge)](https://github.com)
[![Providers](https://img.shields.io/badge/Providers-4--chain%20failover-46E3B7?style=for-the-badge)](https://github.com)
[![Platforms](https://img.shields.io/badge/OS-Windows%20%7C%20macOS%20%7C%20Linux-black?style=for-the-badge)](https://github.com)

> *A real-time voice AI that can hear, see, understand, and control your computer — on any OS.*
> — Made by Yuvan

> 📺 **[Watch the full setup video on YouTube](https://www.youtube.com/watch?v=BhOsnGC_sAA)**

</div>

---

## ✨ What is AURON?

**AURON** — **I**ntelligent **R**esponse **A**ssistant — is a personal AI assistant that bridges
the gap between your operating system, real-time web intelligence, and hardware metrics. Through
natural dialogue it monitors your hardware, prepares your day, and visualizes complex web data
through an adaptive interface. It's not just an assistant — it's an extension of your digital life.

Built with a **PyQt6 desktop UI** for ultra-low-latency voice, a **FastAPI dashboard** for remote
control, and the **JARVIS live-audio loop** for conversation in any language. Zero subscriptions,
total digital autonomy.

---

## 🚀 Quick Start

```bash
git clone https://github.com/shakthiyuvan01-create/AURON.git
cd AURON
pip install -r requirements.txt
playwright install
python main.py
```

### Windows shortcuts

| Shortcut | What it does |
|---|---|
| `Setup AURON.bat` (repo root) | One-time setup: Python, packages, shortcuts, tidy folder |
| `Launch AURON.bat` (repo root) | Silent launch via `pythonw.exe` + `launch_auron.pyw` |
| `Install Shortcut.bat` (repo root) | Creates the Desktop and Start menu shortcuts |
| `tools/Launch AURON (debug).bat` | Debug launch — shows errors in a window |
| `tools/build_zip.py` | Builds `dist/AURON-Windows.zip` with only the three entry points and `Application/` |

> ⚠️ **Installation Note:** some OS-specific dependencies are not bundled in `requirements.txt`.
> If you hit a `ModuleNotFoundError`, install the missing package via `pip install <module_name>`
> for your specific system.

---

## 🔑 Environment

AURON's active AI provider is Gemini. Its key can live in `.env` or
`core/config/api_keys.json` (merged into the environment at boot).

| Key | Purpose | Get a key |
|---|---|---|
| `GEMINI_API_KEY` + `GEMINI_MODEL` | Google Gemini (default `gemini-2.5-flash`) — also drives the voice loop | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) |
| `AI_PROVIDER_ORDER` | Order for chat and tool calls; names: `gemini`, `aimlapi`, `xkiro`, `openrouter`, `ollama`, `local_gguf` |
| `OLLAMA_MODEL`, `OLLAMA_URL` | Local Ollama model (default `qwen3:4b-instruct`) and server (default `http://127.0.0.1:11434`) |
| `NASA_API_KEY` | Optional key for the NASA picture-of-the-day wallpaper (`DEMO_KEY` is used otherwise) |
| `XKIRO_API_KEY`, `XKIRO_BASE_URL`, `XKIRO_MODEL` | Xkiro fallback (`https://api.xkiro.com/v1`, `cohere/command-a`, free tier) |
| `HF_GGUF_MODEL` and `LLAMA_SERVER_PATH` | Optional local GGUF fallback served by llama.cpp |

### Active AI provider

- **Google Gemini** — handles text chat, voice transcription, and spoken replies.

### Local AI with Ollama

AURON can answer and run its tools fully offline through [Ollama](https://ollama.com).

1. Install Ollama, then pull a model once: `ollama pull qwen3:4b-instruct`
   (2.5 GB; `qwen3:8b` is smarter but slower on a CPU-only PC).
2. In `.env`, set `OLLAMA_MODEL` and put `ollama` where you want it in
   `AI_PROVIDER_ORDER`. First means local answers by default, with the cloud
   providers as fallback; last means Ollama is only used when the cloud is unavailable.
3. Start AURON. It launches `ollama serve` if needed. The activity log shows
   `Answered by ollama (model)` so you always know which provider replied.

To keep a small local model fast and accurate, AURON sends it only the tools most
relevant to each request (`OLLAMA_MAX_TOOLS`, default 8). Short commands such as
"volume up", "play lo-fi on YouTube" or "open Notepad and type hello" skip the
model entirely and run instantly.

### Everyday tools

These are written for AURON:

- **Globe** (`globe_view`): 3D Earth with places, flight and driving routes, live ISS, earthquakes, nearby places, live flights and weather radar.
- **Music** (`spotify_controller`): play songs in Chrome or Spotify, pause, skip and volume.
- **PC diagnostics** (`system_diagnostics`): top RAM and CPU apps, battery, disk space, brightness.
- **Live info** (`live_info`): internet speed test, crypto and stock prices, live cricket scores.
- **Workspace snapshots** (`workspace_snapshot`): "save my workspace as study", then "restore study".
- **Learned rules** (`learned_rules`): say "from now on, ..." or "always ..." and AURON keeps following it.
- **Window awareness**: AURON knows which app is in front, so "close this" or "summarize this" has a target.
- **NASA wallpaper** (`nasa_wallpaper`) and instant voice commands for volume, brightness, YouTube and Notepad.

### More tools

- **Food calories** (`food_nutrition`): "how many calories are in my food?" looks through the webcam
  (or a photo file) and estimates calories and macros.
- **Tidy a folder** (`folder_organizer`): "organize my desktop" previews the moves into Images,
  Documents, Videos and so on; "organize it" applies them, and "undo that" puts everything back.

### 3D Studio (design by voice)

Say **"Auron, open 3D studio"** (or "design with Auron"). A separate window opens; the orb
stays as it is. Then talk to it:

| Say | What happens |
|---|---|
| "add a red cube", "add three spheres", "add a light" | Adds shapes: cube, sphere, cylinder, cone, plane, torus, light |
| "make it blue", "make the torus gold", "make it metallic" / "matte" | Colour and finish |
| "move it up 2", "move the cube left", "rotate it 45 degrees", "make it bigger" | Position, rotation, size |
| "duplicate it", "delete the sphere", "undo", "redo", "clear the scene" | Editing |
| "top view", "front view", "reset the camera" | Camera |
| "save the scene as robot", "export as GLB called robot", "export as OBJ" | Files go to `%LOCALAPPDATA%\AURON\3D Studio` |

"It" means the selected (or last added) object. Simple commands run instantly; anything
more complex ("group the spheres as eyes", "rename cube1 to body") goes through the AI.
With the mouse: drag to orbit, scroll to zoom, click to select, **Del** to delete,
**Ctrl+Z** to undo, **Ctrl+D** to duplicate.

Xero is a separate accounting service, not an AI provider. This checkout does not
currently include a Xero connector.

---

## 🎙️ Real-Time Voice (JARVIS)

- **Live audio conversation** — streaming mic in, streaming speech out, ultra-low latency
- **Any language** — speaks whatever you speak; dialect is learned silently into your identity
- **Hybrid input** — seamlessly switch between keyboard typing and voice commands
- **Visual awareness** — real-time screen processing and webcam vision (`screen_processor`,
  `hand_gesture_control`)

---

## 🧠 Persistent Memory

- **Memory manager** — long-term project, preference, and personal context (`core/memory/memory_manager.py`)
- **Session search** — full-text search across past conversations (`core/memory/session_search.py`)
- **Memory tools** — exposed to the model as tools (`memory_tool`, `session_search_tool`) so it can
  store and recall on its own
- **Persona files** — `persona/SOUL.md`, `IDENTITY.md`, `USER.md`, `TOOLS.md`, `AGENTS.md`,
  `HEARTBEAT.md` define who AURON is and how it remembers

## Background Work and Routines

- **Background tasks** — ask AURON to do longer work while the conversation continues. Tasks are
  checkpointed to local storage, can be listed, stopped, redirected, or resumed after an app restart.
- **Deep research** — choose the `researcher` agent for multi-source research. It reads pages in full,
  checks quoted evidence against fetched page text, reviews for gaps, and saves a cited report in
  `reports/`.
- **Editable agents** — Markdown profiles in `agents/` define the `general` and `researcher` roles.
- **Routines and quiet hours** — schedule a spoken reminder, a prompt, or a background task for a
  time, interval, startup, or quiet period. Set quiet hours by voice; routine state stays local.
- **Task and routine panels** — task status, results, agent profiles, and routines display in AURON's
  content panel as well as returning to the conversation.

Background tasks use the tool-capable providers in `AI_PROVIDER_ORDER`. To prefer the local GGUF
server for these jobs, set `AI_PROVIDER_ORDER=local_gguf,gemini,aimlapi,xkiro,openrouter` in `.env`
and start llama-server on the configured local endpoint first. Function calling on llama.cpp
requires `--jinja` and a chat template compatible with the model's tool format.

Some modules still come from other projects while they are being rewritten. See
[THIRD-PARTY-CODE.md](THIRD-PARTY-CODE.md) for the list and their terms before redistributing AURON.

---

## 🛠️ 46 Built-in Actions

Actions auto-import and register as tools the assistant can call:

| Category | Actions |
|---|---|
| **System & Desktop** | `open_app`, `app_control`, `computer_control`, `computer_settings`, `command_runner`, `clipboard_manager`, `task_manager`, `system_monitor` |
| **Web & Search** | `web_search`, `web_scraper`, `browser_control`, `youtube_video`, `rss_collector` |
| **Files & Docs** | `file_controller`, `file_processor`, `folder_analyzer`, `folder_organizer` |
| **Productivity** | `reminder`, `scheduler`, `daily_briefing`, `expense_tracker`, `content_drafter`, `content_writer`, `quick_notes` |
| **Communication** | `send_message`, `gmail_reader`, `mail_reader`, `telegram_control`, `discord_control`, `slack_control` |
| **Dev & Code** | `code_project`, `project_review` |
| **Life & Media** | `weather_report`, `image_generator`, `screen_overlay`, `screen_processor`, `hand_gesture_control` |

---

## 📱 Phone remote

Off by default. **Settings → Remote → PHONE REMOTE** starts a small web app
(`dashboard/server.py`, ports 8000-8010) on your Wi-Fi; switching it off stops it.
Windows asks once for firewall access the first time you open Remote Control.

---

## 🧠 Memory upkeep

| System | What it does |
|---|---|
| **Heartbeat** | On a timer, folds durable new facts from recent chats into MEMORY.md |
| **Curator** | Archives stale memory entries (`core/services/curator.py`) |

AURON never edits its own code or prompts in this edition.

---|---|
| **Heartbeat** | On a timer, reviews recent activity and rewrites its own memory with durable new facts |
| **Self-optimizer** | Runs the eval, tweaks its system prompt for the weakest area, keeps the change ONLY if the score improves, else reverts |
| **Eval harness** | Golden prompts scored automatically; regressions reported (`core/services/eval_harness.py`, `self_eval.py`) |
| **Experience DB** | Distills reusable strategies from past runs; failures write "avoid" lessons (`core/services/experience_db.py`) |
| **Curator** | Curates learned knowledge (`core/services/curator.py`) |

---

## 🏗️ Architecture

```
User ⇄ PyQt6 Desktop UI (JarvisUI) · voice (STT ⇄ Gemini live ⇄ TTS)
          │
core/ (main.py) ── Gemini ── actions (46) ── memory (persistent)
          │
providers/ ── Gemini only (text and vision)
          │
Memory upkeep ── heartbeat · curator
          │
Phone remote (FastAPI, :8000, off by default)
```

---

## 🗺️ Project Structure

```
AURON/
├── core/                    # The brain — entry point, agents, memory, providers, services
│   ├── main.py              # Entry point — JARVIS voice loop, tool routing, briefing
│   ├── ui.py                # JarvisUI — PyQt6 desktop interface
│   ├── discord_bot.py       # Discord channel
│   ├── or_client.py         # OpenRouter client
│   ├── app_paths.py         # Where user data lives (%LOCALAPPDATA%\\AURON)
│   ├── providers/           # Gemini is the active provider
│   │   ├── manager.py       # Racing + failover + caching
│   │   ├── base.py          # Abstract provider
│   │   ├── gemini.py        # Google Gemini (text and vision)
│   ├── memory/              # memory_manager, memory_tool, session_search
│   ├── persona/             # SOUL · IDENTITY · USER · TOOLS · AGENTS · HEARTBEAT
│   ├── services/            # heartbeat, curator
│   ├── auth/ · config/ · plugins/ · data/   # auth, secrets (never committed), plugins, runtime data
├── actions/                 # 46 built-in tools (web, files, system, comms, dev…)
└── dashboard/               # Phone remote (off until switched on)
    ├── server.py            # FastAPI web app (ports 8000-8010)
    └── static/              # Phone pages
```

---

## 🔐 Safety & Privacy

- **Secrets stay in your profile** — `.env` and `api_keys.json` live in `%LOCALAPPDATA%\AURON`,
  outside the app folder and the repository
- **Local-first memory** — memory, chats and databases stay in `%LOCALAPPDATA%\AURON` on your machine
- **Personal & non-commercial** — see the license below

---

## 🐍 Requirements

See `requirements.txt`. Highlights:
- **Voice:** google-genai, sounddevice, pyaudio, edge-tts, miniaudio
- **UI:** PyQt6
- **Vision/control:** playwright, pyautogui, opencv-python, mss, mediapipe
- **Docs:** python-docx, python-pptx, openpyxl, reportlab, pdf (playwright)
- **Web:** requests, beautifulsoup4, duckduckgo-search, feedparser, google-api-python-client
- **Backend:** fastapi, uvicorn, httpx, discord.py, slack_sdk, python-kasa
- **System:** psutil, pyperclip, pygetwindow, send2trash, qrcode[pil], cryptography

---

## ⚠️ License

Personal and non-commercial use only.
Licensed under **[Creative Commons BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)**.

---

<div align="center">

**Built with ⚡ by Yuvan** — *a real-time voice AI that can hear, see, understand, and control your computer.*

</div>


## User profile and first-run onboarding

Who AURON is talking to lives in `core/persona/user_profile.json` (git-ignored; `user_profile.example.json` shows the format). It is loaded by `core/user_profile.py`, which feeds the system prompt (`prompt_block()`: name, location, hobbies, news interests and the chosen personality), spoken greetings and the HUD. `personalize()` swaps the original owner's name in the built-in persona files, tool descriptions and canned replies for the current user's name.

When that file is missing (a fresh clone), `core/ui.py` shows `core/onboarding_ui.py` after face unlock: API keys → Ollama → about you → personality → summary. The saving logic is in `core/onboarding.py` (Gemini key → `core/config/api_keys.json`; other keys and `HOME_CITY` → `.env`). Settings → Profile → **Reset onboarding** moves the profile to `user_profile.backup.json` and runs it again with answers prefilled. Set `AURON_SKIP_ONBOARDING=1` to bypass it. Tests: `core/tests/test_onboarding.py`.

## V1.0 performance notes

- **Knowledge Galaxy**: note linking no longer runs one giant regex per note; titles are pre-filtered by their words and each note's lowercase text, word set and wikilinks are cached. Scanning 2,000 notes went from ~16 s to ~2.8 s, adding a note ("remember that…") from ~160 ms to ~18 ms, and ranking uses an inverted index. The notes index is built in the background after AURON starts, and the window now loads while the index is built.
- **Galaxy rendering**: rendering pauses when the window is hidden, the layout settles sooner, node meshes use half the triangles and pixel ratio is capped at 1.5.
- **3D Studio**: renders only when the camera or scene changes (idle CPU dropped from ~100% of a core to ~1%), primitive geometry is built once and shared, and pixel ratio is capped at 1.5.
