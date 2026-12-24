# Credits and third-party notices

**AURON was created by Yuvan** ([shakthiyuvan01-create](https://github.com/shakthiyuvan01-create)).
Copyright (c) 2026 Yuvan for Yuvan's own work. See [LICENSE](LICENSE).

AURON also contains code by other people. That code belongs to its authors, and this
page credits them. Please keep this file with any copy of AURON.

## Projects AURON is partly built on

| Project | Author | Terms | What AURON uses |
|---|---|---|---|
| Mark-LVII and Mark-LIII | FatihMakes ([GitHub](https://github.com/FatihMakes), [YouTube](https://www.youtube.com/@FatihMakes)) | Mark-LVII: [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), copy in `Application/MARK-LVII-LICENSE.txt`. Mark-LIII: not confirmed | Voice engine base, background tasks, screen reading, wake word, phone remote base and more. Modified for AURON |
| Mark 56 (ULTRON) | FatihMakes | CC BY-NC 4.0 | Ideas only, rewritten. See `Application/MARK-LVI-ULTRON-ATTRIBUTION.md` |
| Brahma Echo, Brahma Sol, Brahma AI Lite | titechprabhasolutions | Conflicting: Brahma Sol has a GPL-3.0 licence file, but its README says personal use only. Its trademark notice restricts rebranded forks | Office and PDF builders, planner, smart home, PC settings and more. Modified for AURON |

The exact file list (63 files) is in
[Application/THIRD-PARTY-CODE.md](Application/THIRD-PARTY-CODE.md). AURON is not
endorsed by any of these authors.

## Adapted from projects whose licence is not recorded

The comments in these files name their source, but the source's licence still has to be checked.

| Files | Source named in the file |
|---|---|
| `actions/content_writer.py` | Jarvis AI Assistant |
| `actions/task_manager.py`, `expense_tracker.py`, `gmail_reader.py`, `rss_collector.py`, `web_scraper.py`, `content_drafter.py` | agentic-os-personal |
| `core/memory/persona.py`, `core/services/experience_db.py`, `heartbeat.py`, `self_improve.py` | Aurum |
| `dashboard/static/assets/*`, `dashboard/static/forge-ui.html` | Prebuilt web bundle, source not recorded. AURON's Python code does not open it |

## Bundled libraries

| Component | Where | Licence |
|---|---|---|
| three.js, with its controls, loaders and exporters | `assets/globe`, `assets/studio` | MIT |
| Leaflet 1.9.4 | `assets/globe/leaflet.js` | BSD-2-Clause |
| fflate 0.6.9 | `assets/studio/fflate.min.js` | MIT |
| CryptoJS | `dashboard/static/crypto-js.min.js` | MIT |
| Knowledge Galaxy vendor bundle (includes three.js) | `assets/galaxy/galaxy-vendor.js` | MIT |
| Earth textures `earth-night.jpg`, `earth-topology.png` | `assets/globe` | Source not recorded in this repo |

## Voices, models and services

| Component | Notes |
|---|---|
| Kokoro-82M (offline voice) | Apache-2.0 |
| openWakeWord "Hey Jarvis" model | Optional and off by default. Its pretrained models are for non-commercial use (CC BY-NC-SA 4.0) |
| Map data | (c) [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) |
| Google Gemini, Xkiro, Ollama, Qwen, Microsoft Edge voices | Services and models of their owners, used under their own terms |

Python packages are listed in `Application/requirements.txt`, each under its own licence.

AURON was developed with AI coding tools (Claude Code), as the commit history shows.
