# muesli: the recorder apps, and a Mac version that needs no server

This folder holds the code for muesli, the call recorder described in the brief on the muesli page. It records a call as two tracks: your microphone and the computer's sound.

There are two ways to run it:

- **On one Mac, on its own (local-only mode).** The Mac records, transcribes, asks you to name the speakers, and files a markdown note. Nothing goes to a server or a cloud service. The only network use is a one-time download of the speech models. Start here unless you already run a server of your own.
- **With a server.** The Windows and Mac apps upload to a server, which transcribes and files the note. That server's cloud parts aren't published; the brief describes them.

It's an export of the code I use, with names and machine details replaced. It isn't a release or a package. It has only run on my own machines. **A fresh Mac install from this folder has never been tested end to end.** Expect to fix a step or two.

## Set it up on a Mac, with no server

You need a Mac with Apple Silicon (M1 or later) and macOS 14.2 or later. Allow about 2 GB of disk for the tools, Python packages and models, plus room for the audio you keep.

1. **Install Apple's Command Line Tools.** In Terminal, run `xcode-select --install` and follow the prompt. This gives you `git`, `swift` and `codesign`. You don't need Xcode or an Apple developer account.
2. **Install uv**, which sets up Python and muesli's packages. With Homebrew, run `brew install uv`. Without Homebrew, run `curl -LsSf https://astral.sh/uv/install.sh | sh`, then open a new Terminal window.
3. **Get the code.** It's one folder inside a larger repository, so fetch just that folder:

   ```sh
   cd ~
   git clone --filter=blob:none --sparse https://github.com/aksaeri/ai-tools-public.git
   cd ai-tools-public
   git sparse-checkout set tools/muesli/code
   cd tools/muesli/code
   ```

   Or download the repository as a ZIP from its GitHub page (Code, then Download ZIP), unzip it, and use the `tools/muesli/code` folder.

   Keep the folder where it is after you build. The app runs the Python code from this folder, with your microphone and system audio permissions, so it should be a folder only you can change.
4. **Build the app.** From the `code` folder, run `sh client/mac/build.sh` (`sh` works even if a ZIP download dropped the file's run permission). Run the later steps from this folder too. It installs Python 3.12 and the packages into `client/.venv`, builds `client/mac/build/muesli.app`, and signs it for this Mac only. The first build takes a few minutes.
5. **Write the settings file** before the first start. Run `mkdir -p ~/Library/Application\ Support/muesli`, then create `config.json` in that folder with:

   ```json
   {
     "local_only": true,
     "my_name": "Your Name",
     "vault_dir": "~/Documents/Notes"
   }
   ```

   - `local_only`: every recording stays on the Mac. muesli never contacts a server. It's already on by default on a Mac; setting it makes the choice visible.
   - `my_name`: how your own lines are labelled in the transcript. If you leave it out, they say "Me".
   - `vault_dir`: the folder your notes go into. `~` works here. muesli makes a `Meetings` folder inside it. It can be an Obsidian vault or any plain folder. If you leave it out, notes go to `~/Obsidian/Vault`.

   Any setting you leave out takes its default. You can edit the file later; quit and reopen muesli to apply it.
6. **Start it:** `open client/mac/build/muesli.app`. If macOS refuses to open it, allow it under System Settings, Privacy & Security (I haven't seen this with an app built on the same Mac, but I haven't tried a fresh one). A two-bubble icon appears in the menu bar. To try the recording side without transcribing anything, start it with `open client/mac/build/muesli.app --args --dry-run`.
7. **Allow three permissions.** macOS asks the first time you record. If it doesn't ask, or you said no, turn them on in System Settings, under Privacy & Security:
   - Microphone;
   - Notifications, so the "Ready to check" message reaches you;
   - System Audio Recording Only, under Screen & System Audio Recording, so it can record the other side of the call.
8. **Record a short test call.** Press ⌃⌥R (Control-Option-R) or choose Record in the menu, talk for a minute, then press ⌃⌥R twice within three seconds to stop (one press only asks "Stop?"). The first time, the Mac downloads the speech and speaker models (about 600 MB), so the first transcript can take several minutes. On my M5 Mac, later calls were quick: about 17 seconds for a 45-minute call.
9. **Check and file.** A notification says "Ready to check". Review opens a page on this Mac (`http://127.0.0.1:8108`) where you can play each speaker and name them. File as is files the note with whatever names it has, and so does leaving the page alone for an hour.

### Where things are

- **Notes:** `<vault_dir>/Meetings/<year>/<month>/`, one markdown file per call, marked `source: muesli_local`.
- **Audio and transcripts:** `~/Library/Application Support/muesli/local/sessions/`. They're kept so a call can be transcribed again later. Delete a folder there to remove a call for good.
- **Logs:** `~/Library/Application Support/muesli/`. `muesli.log` covers recording and uploads to the local server. `local-server.log` covers transcription and filing. `host.log` covers the Mac app itself. The menu's Open log item opens `muesli.log`.

### What is and isn't tested

- Tested on Linux: the published server, installed from this folder alone, took a synthetic recording from the published Mac code, reached the review page on 127.0.0.1, and filed a note. A stand-in replaced the Mac's transcription engine for that test.
- Tested on my own Mac, with my full setup: recording, the system audio tap, on-device transcription and the review page.
- Not tested: these steps on a fresh Mac, the build from a ZIP download, and local-only mode on a real Mac. Speaker labels from on-device transcription on real calls (as opposed to recordings played through speakers) are also unchecked.

## With a server

Both apps can upload to a server that speaks the same small API (upload chunks, finish, poll for a review link). Point them at yours in `config.json`, with `"local_only": false` and `"endpoint"` set to your server:

- Windows: `%APPDATA%\muesli\config.json`; start with `uv sync`, then `muesli.cmd --dry-run` (records without uploading).
- Mac: `~/Library/Application Support/muesli/config.json`; run `client/mac/build.sh`, then `open client/mac/build/muesli.app --args --dry-run`. With a server, the Mac menu's "Private next recording (on this Mac)" keeps one call on the Mac.

Use https for the server. The apps delete their local copy of a recording once the server says it has it, and they open a review link only if it points at the configured server's own review page.

The published server (`server/`) is the home server's code with the cloud parts left out: Soniox transcription, the title model, and the context it builds from earlier notes. On its own it runs only in local mode, on a Mac. The brief describes the parts that aren't here.

## What's here

- `client/src/muesli_win/`: the Python core, shared by both apps. `app.py` decides what every button, shortcut and menu item does; the rest records, chunks, uploads and polls.
- `client/src/muesli_win/mac/`: how the core runs on a Mac, as a child of the Swift app, talking over JSON lines. `localserver.py` starts the Mac's own server.
- `client/mac/`: the Swift app for the Mac (window, menu bar, notifications, shortcuts, the system audio tap, and on-device transcription). `build.sh` builds and signs it on the Mac itself.
- `server/muesli_server/`: the server. It lines up the two tracks, removes the echo, transcribes, merges the speakers, serves the review page and files the note.
- `client/tests/`: the client's tests, which run on Linux too (`uv run pytest` in `client/`); they use fakes for audio and the server. The server's tests aren't published, because their fixtures come from real meetings.

Released under the same licence as the rest of this repository.
