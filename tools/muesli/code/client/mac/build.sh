#!/bin/sh
# Builds client/mac/build/muesli.app and the Python environment it runs.
# Needs Xcode Command Line Tools (swift, codesign) and uv. No Xcode, no Apple ID:
# the app is signed ad hoc for this Mac only.
set -e
cd "$(dirname "$0")"
CLIENT=$(cd .. && pwd)
command -v swift >/dev/null || { echo "Install the Command Line Tools first: xcode-select --install"; exit 1; }
command -v uv >/dev/null || { echo "Install uv first: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }
(cd "$CLIENT" && uv sync)
swift build -c release
APP=build/muesli.app
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp .build/release/Muesli "$APP/Contents/MacOS/muesli"
cp Info.plist "$APP/Contents/Info.plist"
printf '%s\n' "$CLIENT" > "$APP/Contents/Resources/client-dir.txt"
(cd "$CLIENT" && uv run python -c "
from muesli_win.icons import make_icon
make_icon('rec', 512).save('mac/$APP/Contents/Resources/muesli.icns')
") || echo "(no app icon: Pillow couldn't write .icns; the app works without it)"
codesign --force --sign - "$APP"
echo "built $(pwd)/$APP"
echo "start it with: open $(pwd)/$APP    (dry run: open $(pwd)/$APP --args --dry-run)"
