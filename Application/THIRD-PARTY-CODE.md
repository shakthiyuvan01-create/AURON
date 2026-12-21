# Third-party code in the Microsoft Store edition

This edition was prepared from AURON (`auron` repository, commit `c60a1d7`). Every
file that the original `THIRD-PARTY-CODE.md` listed as a copy or close adaptation
of another project was either removed or replaced with new code written for AURON.

## Removed (feature no longer in this edition)

From **Mark-LVII / Mark-LIII** (FatihMakes, CC BY-NC 4.0) and **Brahma Echo / Sol / AI Lite**
(titechprabhasolutions, personal-use and trademark terms):

| Removed | Feature lost |
|---|---|
| `actions/background_monitor.py`, `actions/proactive.py` | Topic news alerts, proactive check-ins |
| `actions/background_tasks.py`, `core/tasks/*`, `core/routines/*`, `actions/routines.py` | Background research agents, timed routines |
| `actions/game_updater.py` | Steam/Epic game updates |
| `actions/desktop.py` | Desktop wallpaper/icon organiser tool |
| `actions/dev_agent.py` | Build-a-project agent (also self-editing) |
| `actions/flight_finder.py` | Flight search |
| `actions/office_builder.py`, `pdf_tools.py`, `docx_tools.py`, `ppt_builder.py`, `ppt_template_workflow.py` | Word, PDF, PowerPoint and Excel builders |
| `actions/website_builder.py` | Website builder |
| `actions/meeting_assistant.py` | Meeting transcription assistant |
| `core/agent/*` | Generated-code runner, planner, task queue |
| `core/screenview.py`, `core/screenact.py`, `actions/screen_agent.py`, `core/task_agent.py`, `core/call_intents.py` | Screen-reading task agent and phone calls through it |
| `core/code_checks.py`, `actions/project_check.py` | Project test runner tool |
| `core/services/workspace_store.py` | Workspace store (Workspace snapshots, AURON's own, remain) |
| `smart_home/*`, `smart_home_page.py` | Smart Home panel |
| `core/config_manager.py`, `core/memory/config_manager.py`, `core/config/__init__.py`, `memory/memory_manager.py`, `core/installer.py`, `core/lazyimport.py`, `core/outcome.py`, `core/platform_support.py`, `core/plugin_loader.py`, `core/action_loader.py`, `core/wake_word.py`, `core/stt.py`, `core/_smoke_harness.py` | Internal helpers no longer needed |
| `dashboard/static/forge-ui.html`, `dashboard/static/assets/*` | Unused web chat bundle (89 MB) |

## Rewritten for AURON (new code, same job)

| File | Notes |
|---|---|
| `core/tts.py` | New playback core and voice engines. AURON's own streaming code (SpeechFeed, echo filter, speaking rate) kept. |
| `dashboard/server.py`, `dashboard/static/login.html` (script) | New phone remote server; same pairing protocol so `app.html` (AURON's own) still works. |
| `core/memory/memory_manager.py` | Long-term facts and chat log, stored in AppData. |
| `core/confirm.py` | On-screen confirmation gate. |
| `core/appidentity.py` | Find, focus and close running apps by spoken name. |
| `core/llm_client.py` | One-shot text helper over AURON's provider chain. |
| `actions/screen_processor.py` | Screen and webcam capture for vision. |
| `actions/computer_settings.py` | Volume, media keys, brightness, typing, screenshot, lock, shutdown/restart (with confirmation). |
| `core/hand_pose.py` | AURON's 3D Studio hand pose, split out of the removed `core/gesture_utils.py`. |

## Still to review before publishing

These were **not** on the original list, but their comments say they were adapted
from other projects whose licences are not recorded here. Check each project's
licence, or rewrite the file:

- `actions/content_writer.py` (Jarvis AI Assistant)
- `actions/task_manager.py`, `expense_tracker.py`, `gmail_reader.py`, `rss_collector.py`, `web_scraper.py`, `content_drafter.py` (agentic-os-personal)
- `core/push_to_talk.py`, `core/pronunciation.py`, `actions/video_player.py` were rewritten
  for AURON with ideas from ULTRON (CC BY-NC 4.0); no code was copied, per the earlier notes.
- `core/services/curator.py` says it was designed after Hermes Agent (Nous Research).

AURON's own licence (see `README.md`, CC BY-NC 4.0) is the owner's choice; change it
if the Store listing will be paid.

## Bundled libraries (permissive licences)

three.js, OrbitControls, TransformControls, GLTF/FBX/OBJ loaders and exporters,
SkeletonUtils (MIT, `assets/studio`, `assets/globe`); Leaflet (BSD-2-Clause,
`assets/globe`); fflate (MIT); CryptoJS (MIT, `dashboard/static/crypto-js.min.js`);
the Knowledge Galaxy vendor bundle (MIT, `assets/galaxy`).
