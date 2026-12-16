#!/bin/bash
# Sign dist/AURON.app and wrap it in dist/AURON.dmg (drag-to-Applications layout).
#
# Without a certificate the app gets an ad-hoc signature, which Apple Silicon
# requires to run at all; macOS then warns once that AURON is from an
# unidentified developer (right-click > Open, or the install line, gets past it).
#
# With these environment variables set (GitHub repository secrets), the app is
# signed with a Developer ID and the dmg is notarized, so no warning appears:
#   MACOS_SIGN_IDENTITY   e.g. "Developer ID Application: Your Name (TEAMID)"
#                         (the certificate must already be in the keychain)
#   MACOS_NOTARY_APPLE_ID, MACOS_NOTARY_PASSWORD, MACOS_NOTARY_TEAM_ID
set -euo pipefail
cd "$(dirname "$0")/../.."

APP="dist/AURON.app"
DMG="dist/AURON.dmg"
[ -d "$APP" ] || { echo "No $APP - run PyInstaller first." >&2; exit 1; }

IDENTITY="${MACOS_SIGN_IDENTITY:--}"
echo "Signing AURON.app with identity: $IDENTITY"
codesign --force --deep --timestamp=none --options runtime \
  --entitlements packaging/macos/entitlements.plist \
  --sign "$IDENTITY" "$APP"
codesign --verify --deep --strict "$APP"

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ditto "$APP" "$STAGE/AURON.app"
ln -s /Applications "$STAGE/Applications"
rm -f "$DMG"
# hdiutil sometimes fails with "Resource busy" while Spotlight or XProtect is
# still scanning the freshly copied app (common on CI runners): retry.
for attempt in 1 2 3 4 5; do
  if hdiutil create -volname "AURON" -srcfolder "$STAGE" -fs HFS+ -format UDZO \
       -imagekey zlib-level=9 "$DMG"; then
    break
  fi
  [ "$attempt" = 5 ] && { echo "hdiutil create kept failing" >&2; exit 1; }
  echo "hdiutil create failed (attempt $attempt); retrying in $((attempt * 10))s..."
  rm -f "$DMG"
  sleep $((attempt * 10))
done

if [ "$IDENTITY" != "-" ]; then
  codesign --force --timestamp --sign "$IDENTITY" "$DMG"
  if [ -n "${MACOS_NOTARY_APPLE_ID:-}" ]; then
    xcrun notarytool submit "$DMG" --wait \
      --apple-id "$MACOS_NOTARY_APPLE_ID" \
      --password "$MACOS_NOTARY_PASSWORD" \
      --team-id "$MACOS_NOTARY_TEAM_ID"
    xcrun stapler staple "$DMG"
  fi
fi
ls -lh "$DMG"
