#!/bin/bash
# Install Voice Key on this Mac: the project's Python environment, then
# ~/Applications/Voice Key.app around it. Safe to run again (after an update
# or after moving this folder); it rebuilds the app in place.
#
#   mac/install.sh            install
#   mac/install.sh --dry-run  say what it would do; change nothing
set -euo pipefail

DRY=0
case "${1:-}" in
  --dry-run) DRY=1 ;;
  "") ;;
  *) echo "usage: mac/install.sh [--dry-run]" >&2; exit 2 ;;
esac

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
DEST="$HOME/Applications"
APP="$DEST/Voice Key.app"
run() { if [ "$DRY" = 1 ]; then echo "DRY: $*"; else "$@"; fi; }

if [ "$(uname -s)" != Darwin ]; then
  if [ "$DRY" = 1 ]; then
    echo "note: not macOS, so this is a dry run only"
  else
    echo "Voice Key's installer runs on macOS." >&2; exit 1
  fi
fi

UV=$(command -v uv || true)
[ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"
if [ -z "$UV" ]; then
  if [ "$DRY" = 1 ]; then
    UV=uv; echo "note: uv not found; a real run would stop here"
  else
    echo "uv is needed first. Install it with:" >&2
    echo "  curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
    echo "then open a new Terminal window and run mac/install.sh again." >&2
    exit 1
  fi
fi

cd "$REPO"
if ! command -v ffmpeg >/dev/null && [ ! -x /opt/homebrew/bin/ffmpeg ] && [ ! -x /usr/local/bin/ffmpeg ]; then
  echo "note: ffmpeg isn't installed. Server dictation works without it; Private (on this Mac)"
  echo "      needs it. Install it with: brew install ffmpeg"
fi
echo "1/4 Python environment (uv sync) in $REPO"
run "$UV" sync --quiet --python '>=3.11'    # Private (on this Mac) needs MLX, which needs 3.11+

echo "2/4 build $APP"
if [ "$DRY" = 1 ]; then
  "$UV" run --no-sync --quiet python -m voice_key_mac.bundle --dest "$DEST" --dry-run 2>/dev/null \
    || echo "DRY: $UV run python -m voice_key_mac.bundle --dest $DEST"
else
  "$UV" run --quiet python -m voice_key_mac.bundle --dest "$DEST"
fi

echo "3/4 icon"
PNG="$APP/Contents/Resources/voice-key.png"
if [ "$DRY" = 1 ]; then
  echo "DRY: sips -s format icns voice-key.png --out voice-key.icns"
elif [ -f "${PNG%.png}.icns" ]; then
  echo "  (made with the app)"
elif [ -f "$PNG" ] && command -v sips >/dev/null; then
  sips -s format icns "$PNG" --out "${PNG%.png}.icns" >/dev/null || echo "  (no icon: sips couldn't convert it; the app works without one)"
fi

echo "4/4 sign it for this Mac only (ad hoc)"
# A local ad-hoc signature, so macOS keeps one identity for the app and
# remembers its microphone permission across rebuilds of the same bundle.
# Not notarised; it's built here, so Gatekeeper never quarantines it.
run codesign --force --sign - "$APP" || echo "  (codesign failed; the app still runs, but macOS may ask for the microphone again after a rebuild)"

cat <<EOF

Done. Next:
  1. Quit any Voice Key already running (menu bar icon > Quit).
  2. open "$APP"
  3. Press Ctrl+Shift+; and allow the microphone when macOS asks.
  4. To start it at login: System Settings > General > Login Items > + > Voice Key.
EOF
