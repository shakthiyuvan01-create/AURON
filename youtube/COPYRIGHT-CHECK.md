# Copyright check

Checked in December 2026. This is a careful reading of the licences, not legal advice.

## The short answer

Publishing a **non-monetized** video with the credits in the description is the low-risk choice. **Keep monetization off**
until the borrowed code is replaced or its authors give written permission:

- 63 files in AURON come from other projects. That is about 28,700 of its 78,000 lines of Python (tests not counted).
- Mark-LVII's licence (CC BY-NC 4.0) allows non-commercial use only, with credit.
- YouTube says videos showing software can be monetized only if you have the rights from the software's publisher, and
  that long recordings of software in use may not be accepted ([YouTube Help](https://support.google.com/youtube/answer/138161)).
- Brahma's trademark notice forbids presenting a fork as an original product, so always name it in the credits.

Credit does not fix every Brahma question. Brahma Sol's licence file and README contradict each other, so asking its
author is the only sure way to clear that code, for the download as well as the video.

## What was checked

| Item | Result | What to do |
|---|---|---|
| Sounds and music in the app | None are bundled | Use music from YouTube's Audio Library |
| AURON logo and ring HUD | No outside source recorded in the repo | Fine to show |
| 3D libraries, Leaflet | MIT and BSD | Fine to show |
| Kokoro voice | Apache-2.0 | **Use this voice in the video** |
| Microsoft Edge voice (online fallback) | Reached through an unofficial package; no clear right to use it commercially | Avoid. Choose Kokoro |
| Gemini voice | Google's terms apply | Kokoro is simpler |
| "Hey Jarvis" wake word model | Non-commercial (CC BY-NC-SA 4.0) | Leave it off |
| Map view | OpenStreetMap | Keep the credit visible |
| Earth pictures on the globe | Source not recorded in the repo | Low risk without monetization. Before monetizing, replace with images downloaded from NASA Visible Earth |
| NASA picture-of-the-day wallpaper | Some pictures belong to photographers | Don't show it |
| Unused web bundle (`dashboard/static/assets`, about 89 MB) | Source not recorded, and AURON's Python code does not open it | Never on screen. Best removed later |
| Songs or videos played by AURON | Belong to others and can trigger Content ID claims | Don't play any |
| Iron Man, JARVIS, Marvel names or clips | Owned by others | Don't use them |

## If you want to monetize later

Do one of these first:

1. Get written permission from FatihMakes and titechprabhasolutions, and keep the emails.
2. Record the Microsoft Store edition, where those 63 files were removed or rewritten. It has fewer features, it was
   made before Neural Memory, and seven of its files still name sources whose licences need checking.
