# muesli: the recorder apps

The Windows and Mac apps that record a call as two tracks (your microphone and the computer's sound) and upload them to a server for transcription. This is the reference code for the brief on the muesli page; read the brief first, since it explains the server these apps talk to, which isn't published.

It's an export of the code I use, with names and machine details replaced. It is not a release: it isn't packaged, and it has only run on my own machines.

## What's here

- `client/src/muesli_win/`: the Python core, shared by both apps. `app.py` decides what every button, shortcut and menu item does; the rest records, chunks, uploads and polls.
- `client/src/muesli_win/mac/`: how the core runs on a Mac, as a child of the Swift app, talking over JSON lines.
- `client/mac/`: the Swift app for the Mac (window, menu bar, notifications, shortcuts, and the system-audio tap). `build.sh` builds and ad-hoc signs it on the Mac itself.
- `client/tests/`: the tests, which run on Linux too (`uv run pytest`); they use fakes for audio and the server.

## Running it

Both apps need a server that speaks the same small API (upload chunks, finish, poll for a review link). Point them at yours in `config.json`:

- Windows: `%APPDATA%\muesli\config.json`; start with `uv sync`, then `muesli.cmd --dry-run` (records without uploading).
- Mac: `~/Library/Application Support/muesli/config.json`; run `client/mac/build.sh`, then `open client/mac/build/muesli.app --args --dry-run`.

Use https for the server. The apps delete their local copy of a recording once the server says it has it, and they open a review link only if it points at the configured server's own review page.

Released under the same licence as the rest of this repository.
