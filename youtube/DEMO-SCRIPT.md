# AURON demo script

**SAY** is your voice. **ASK** is what you say to AURON. **SHOW** is what is on screen.

AURON listens whenever its microphone is on (F4 mutes it), so you don't need a wake word. Starting with "AURON," sounds
good on video and works. Commands marked * go through the AI model, so the wording of the answer changes each time and
AURON may need a second try. Rehearse those.

## Short version (2 to 3 minutes)

| Time | Scene | Script |
|---|---|---|
| 0:00 | Hook | SHOW: HUD full screen (F11). ASK: "AURON, who created you?" * It answers that Yuvan did. SAY: "This is AURON, my personal AI assistant. It talks, sees, remembers, and runs my PC." |
| 0:15 | HUD | SHOW: ring changing colour. SAY: "The ring shows its state: cyan idle, blue listening, purple thinking, gold speaking." |
| 0:25 | Voice | ASK: "Open Notepad and type hello YouTube." SAY: "Simple commands run instantly, without waiting for the AI." |
| 0:45 | Camera vision | Hold up an object. ASK: "AURON, what are you seeing through my camera?" Swap objects. ASK: "And now?" |
| 1:05 | Neural Memory | ASK: "Remember that my launch video is about AURON." * Then: "What is my launch video about?" * SAY: "It searches memories by meaning, and they are stored on my PC." |
| 1:25 | Phone remote | SHOW: phone in hand, already paired. Type "what time is it" and send. SAY: "My phone is a remote, over my own Wi-Fi." |
| 1:45 | 3D Studio | ASK: "Open 3D studio." "Add a red cube." "Make it metallic." "Gesture mode on." Grab the cube with a pinch. |
| 2:10 | Globe | ASK: "Show the flight route from Hyderabad to London on the globe." * |
| 2:30 | Close | SAY: "I'm Yuvan. I created AURON, building on open projects by FatihMakes and Brahma, and using AI coding tools. The credits, code and install guide are in the description. It's free." SHOW: logo and install site. |

## Long version (8 to 10 minutes)

### 0:00 Hook (20 s)
SHOW: three fast clips: grabbing a cube by hand, the phone sending a command, the globe drawing a route.
SAY: "What if your PC could hear you, see you and remember you? This is AURON."

### 0:20 Who I am and what this is (40 s)
SAY: "I'm Yuvan, a developer from Telangana, India. I created AURON as my own personal assistant. I didn't start from
zero: some parts are adapted from open projects by FatihMakes and from the Brahma projects, and I used AI coding tools
to build it. What I brought is the design, the features, and putting it all together. Full credits are in the repo."

### 1:00 Launch (30 s)
SHOW: double-click the AURON icon. No black window, straight to the HUD.
SAY: "No login and no command line. It opens straight to the main screen."

### 1:30 HUD tour (50 s)
SHOW: ring states, then the CONTROLS panel on the left and ACTIVITY on the right.
SAY: "Cyan idle, blue listening, purple thinking, gold speaking. The answer also appears as text."
Do not talk about the LATENCY and CONTEXT cards: they show fixed text, not live measurements.

### 2:20 Voice and PC control (70 s)
1. ASK: "Open Notepad and type hello YouTube."
2. ASK: "Set volume to 40."
3. ASK: "What's the weather tomorrow?" *
4. Interrupt AURON while it is speaking.

SAY: "Gemini is the main brain. If it's busy, AURON moves to a backup, and with Ollama it can answer offline, more slowly."

### 3:30 Camera vision (60 s)
1. ASK: "AURON, what are you seeing through my camera?"
2. Pick something up. ASK: "What am I holding?"
3. Swap it. ASK: "And now?"

SAY: "It takes one frame when I ask and describes it. The picture goes to the vision model I chose in Settings."

### 4:30 Neural Memory (70 s)
1. ASK: "Remember that I'm recording my AURON launch video today." *
2. Restart AURON on camera.
3. ASK: "What was I recording today?" *
4. ASK: "Open your memory window." * Search, edit one memory, forget one.

SAY: "Memories are stored on this PC, and I can read, change or delete every one."
Use a clean profile, so no private memories show.

### 5:40 Phone remote (60 s)
SHOW: Settings, Remote, OPEN REMOTE CONTROL. Scan the QR code. Cut or blur the QR code and key.
1. Type "what time is it" on the phone.
2. Send a photo from the phone to the PC.

SAY: "It works inside your own Wi-Fi. Each QR code works once and expires in ten minutes."

### 6:40 3D Studio with hand gestures (80 s)
1. ASK: "Open 3D studio."
2. ASK: "Add a red cube." "Add a gold sphere." "Move it up 2."
3. ASK: "Make the cube metallic." "Undo."
4. ASK: "Gesture mode on." Pinch to grab and move. Spread two hands to scale.
5. ASK: "Gesture mode off."

SAY: "Voice to build, hands to move."

### 8:00 Globe (50 s)
1. ASK: "Show Chennai on the globe." *
2. ASK: "Show the flight route from Hyderabad to London." *
3. ASK: "Where is the space station right now?" *

SAY: "Real places, routes and the live position of the space station."
The globe is controlled by voice and mouse. Hand gestures belong to 3D Studio, so don't promise them here. Keep the
OpenStreetMap credit visible when a map is open.

### 8:50 Install and close (50 s)
SHOW: the install site, then the big download button.
SAY: "It's free for Windows and Mac. Windows may warn you, because the app isn't signed with a paid certificate yet; the
guide shows what to do. You need a free Gemini key. If you find a bug, open an issue on GitHub. I'm Yuvan, thanks for
watching."
