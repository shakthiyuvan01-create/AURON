#!/bin/bash
# Install AURON on a Mac in one step (no admin needed). Paste into Terminal:
#
#     curl -fsSL https://raw.githubusercontent.com/shakthiyuvan01-create/AURON/main/install-mac.sh | bash
#
# What it does (safe to run again; it keeps your settings):
#   1. finds Python 3.11 or 3.12, installing it with Homebrew when that is available
#   2. downloads AURON into ~/AURON
#   3. creates AURON's private Python environment (~/AURON/Runtime/.venv) and installs its packages,
#      the browser for web tasks, and the offline Kokoro voice
#   4. adds AURON to ~/Applications, so it is in Launchpad and Spotlight
#
# Prefer a normal app? Download AURON.dmg instead:
#   https://github.com/shakthiyuvan01-create/AURON/releases/latest/download/AURON.dmg
#
# Options (set before the line, e.g.  AURON_DIR=~/Apps/AURON curl ... | bash):
#   AURON_DIR     where to install (default: ~/AURON)
#   AURON_BRANCH  which branch to download (default: main)
set -euo pipefail

REPO="shakthiyuvan01-create/AURON"
BRANCH="${AURON_BRANCH:-main}"
TARGET="${AURON_DIR:-$HOME/AURON}"
# AURON used to be called AURON: keep using an existing ~/AURON install.
if [ -z "${AURON_DIR:-}" ] && [ ! -e "$TARGET" ] && [ -f "$HOME/AURON/Application/core/main.py" ]; then
  TARGET="$HOME/AURON"
fi
APPS="$HOME/Applications"

say_step() { printf '\n\033[1;36m%s\033[0m\n' "$1"; }
say_ok()   { printf '      \033[32m%s\033[0m\n' "$1"; }
die()      { printf '\n\033[31m%s\033[0m\n' "$1" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "This installer is for macOS. On Windows, use Install-AURON.ps1."

printf '\033[1;36m============================================\n  AURON installer for macOS\n  Installing to: %s\n============================================\033[0m\n' "$TARGET"

# ---- 1. Python 3.11 / 3.12 ------------------------------------------------------
say_step "[1/5] Looking for Python 3.11 or 3.12..."
find_python() {
  for c in python3.11 python3.12 \
           /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.12 \
           /usr/local/bin/python3.11 /usr/local/bin/python3.12 \
           /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.12/bin/python3; do
    if command -v "$c" >/dev/null 2>&1; then command -v "$c"; return 0; fi
  done
  return 1
}
PY="$(find_python || true)"
if [ -z "$PY" ]; then
  BREW="$(command -v brew || ls /opt/homebrew/bin/brew /usr/local/bin/brew 2>/dev/null | head -1 || true)"
  if [ -n "$BREW" ]; then
    echo "      Not found. Installing Python 3.11 with Homebrew..."
    "$BREW" install python@3.11
    PY="$(find_python || true)"
  fi
fi
if [ -z "$PY" ]; then
  open "https://www.python.org/downloads/release/python-3119/" || true
  die "Python 3.11 is needed. Install it from the page that just opened (macOS 64-bit universal2 installer),
then run the install line again."
fi
say_ok "Using $("$PY" --version) at $PY"

# ---- 2. Download AURON ----------------------------------------------------------------
if [ -f "$TARGET/Application/core/main.py" ]; then
  say_step "[2/5] AURON is already in $TARGET. Keeping your files and re-running setup."
else
  say_step "[2/5] Downloading AURON ($BRANCH)..."
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  curl -fsSL "https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz" | tar -xz -C "$WORK"
  INNER="$(find "$WORK" -mindepth 1 -maxdepth 1 -type d | head -1)"
  [ -n "$INNER" ] || die "The download was empty. Check your internet and run the install line again."
  mkdir -p "$TARGET"
  # Fill the folder without overwriting anything already there.
  cp -Rn "$INNER"/. "$TARGET"/
  say_ok "Downloaded."
fi
cd "$TARGET"

# ---- 3. Python environment and packages -------------------------------------------
say_step "[3/5] Installing AURON's packages (the slow part, 5-15 minutes)..."
VPY="$TARGET/Runtime/.venv/bin/python"
if [ ! -x "$VPY" ]; then
  mkdir -p Runtime
  "$PY" -m venv Runtime/.venv
fi
"$VPY" -m pip install --upgrade pip wheel --disable-pip-version-check -q
"$VPY" -m pip install -r Application/requirements.txt --disable-pip-version-check \
  || die "Some packages failed. Scroll up to see which one, then run the install line again."
say_ok "Packages installed."

# ---- 4. Browser and voice ---------------------------------------------------------
say_step "[4/5] Installing the browser AURON uses for web tasks, and its offline voice (~330 MB)..."
"$VPY" -m playwright install chromium || echo "      Browser download failed; AURON will retry when it needs it."
"$VPY" Application/core/kokoro_setup.py \
  || echo "      The voice download did not finish. AURON still talks with its online voice and retries later."

# ---- 5. AURON.app in ~/Applications ---------------------------------------------------
say_step "[5/5] Adding AURON to your Applications folder..."
APP="$APPS/AURON.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/AURON" <<LAUNCH
#!/bin/bash
# Starts AURON from $TARGET (made by install-mac.sh).
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
cd "$TARGET/Application"
exec "$VPY" "$TARGET/Application/launch_auron.pyw"
LAUNCH
chmod +x "$APP/Contents/MacOS/AURON"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>AURON</string>
  <key>CFBundleDisplayName</key><string>AURON</string>
  <key>CFBundleIdentifier</key><string>com.auron.assistant.source</string>
  <key>CFBundleExecutable</key><string>AURON</string>
  <key>CFBundleIconFile</key><string>AURON</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>AURON listens for your voice commands.</string>
  <key>NSCameraUsageDescription</key><string>AURON uses the camera for camera vision, hand gestures and face lock.</string>
  <key>NSAppleEventsUsageDescription</key><string>AURON controls music, windows and settings when you ask it to.</string>
</dict>
</plist>
PLIST
ICNS="$TARGET/Application/assets/logo/AURON.icns"
LOGO="$TARGET/Application/assets/logo/auron-logo.png"
if [ -f "$ICNS" ]; then
  cp "$ICNS" "$APP/Contents/Resources/AURON.icns"
elif [ -f "$LOGO" ] && command -v iconutil >/dev/null; then
  SET="$(mktemp -d)/AURON.iconset"
  mkdir -p "$SET"
  for s in 16 32 128 256; do
    sips -z $s $s "$LOGO" --out "$SET/icon_${s}x${s}.png" >/dev/null
    d=$((s * 2)); sips -z $d $d "$LOGO" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$APP/Contents/Resources/AURON.icns" || true
fi
touch "$APP"   # make Finder pick up the icon
say_ok "AURON is in $APP"

printf '\n\033[1;32m============================================\n  Setup finished!\n  Start AURON from Launchpad or Spotlight (type "AURON").\n  The first time, AURON asks for your API keys, your name and its personality.\n  macOS will ask to let AURON use the microphone; for typing and clicking\n  for you, allow it in System Settings > Privacy & Security > Accessibility.\n============================================\033[0m\n'
open "$APP" || true
