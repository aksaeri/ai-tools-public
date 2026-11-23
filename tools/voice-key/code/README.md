# Voice Key: the code

The code behind https://tools.aksaeri.com/tools/voice-key/, published so you can see how it works and build your own. It is copied one way from private repositories, with names and network addresses replaced. Start with the brief (`../demo/voice-key-brief.md`), which explains the decisions; its "Reference code" section says which file settles which.

## What's here

| Folder | What it is |
|---|---|
| `reference-server/` | The transcription server: one Node file plus the cleanup prompt. It takes a recording, sends it to Whisper, has a small model add punctuation and remove filler without rewording, and returns both texts. Run it on your own computer (`npm ci`, then `GROQ_API_KEY=... node server.js`; it listens on 127.0.0.1:8093) or on an always-on home server. Whisper and the cleanup model can each point at a local OpenAI-compatible server (`VOICE_STT_BASE`, `VOICE_CHAT_BASE`, `VOICE_STT_MODEL`, `VOICE_CLEANUP_MODEL`). Tests: `node --test`. |
| `desktop-client/` | The Windows tray app and the Mac menu bar app, which share one Python core. A hotkey starts and stops recording, and the cleaned text goes on the clipboard. Its default server is the reference server on the same computer. On a Mac, `mac/install.sh` builds the app. Tests: `uv sync --extra dev`, then `uv run pytest`. |
| `android/` | The Android floating mic: an accessibility service that sits beside your usual keyboard and types the text into the focused field (Android 13 or later). Set your server's address in its Settings. Tests and build: `./gradlew testDebugUnitTest assembleDebug`, with JDK 17 and the Android SDK. |

## What differs from what I run

- My server has since become a larger speech service that keeps every recording encrypted and can re-run old ones. It isn't here, because most of it is about running one particular machine safely; the brief and the "How it works" page describe its ideas. This reference server is the version that came before it.
- Whisper and the cleanup model can be on separate servers here, and the Whisper model name is a setting, so a local setup needs no code changes.
- The desktop app's four sounds are simple tones made for this copy. The ones I use are library sounds that can't be shared.
- Device names, people and organisations in comments and test data have been replaced.

## Not a release

This is reference code, not a supported product. It has no login of its own, so it relies on being reachable only from your own computer or a private network that only your devices can join. It refuses requests addressed to unknown host names and posts from other web sites, so a page open in your browser can't use it; anything else that can reach it can. Don't expose it to the internet as it is.
