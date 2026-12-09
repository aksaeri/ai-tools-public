# muesli: a brief for rebuilding it

This describes a personal meeting recorder for calls that a meeting bot can't join. It covers the behaviour and the decisions behind it, so you, or your own AI assistant, can rebuild it to suit your setup. The original is a Windows tray app and a new Mac app, which record, and a Python server on an always-on home computer, which transcribes, asks you to name the speakers, and files a note.

For someone starting fresh, the last section suggests a simpler version that runs on one computer.

## The problem

A meeting bot (a service that joins the call as an extra participant) can't join everything: a Slack huddle, a quick call on another platform, or a call where the bot fails to get in. Those calls end with no record. Recording your laptop's microphone alone doesn't fix it: on laptop speakers the microphone also picks up the other side, and its transcript can't tell who said what. And a hosted note-taker usually deletes the audio, which you may want to keep so you can transcribe it again as models improve.

## What it does

1. When a call starts, you press a shortcut (Ctrl+Alt+R on Windows, ⌃⌥R on the Mac) or click Record. A small window appears in the corner, above the call. Recording also works offline.
2. The window shows two calm level meters, "You" and "Call", so you can see that both sides are arriving. An amber line warns if one side has been silent for two minutes while the other has sound.
3. You type the names of the people on the call into an "Add person" box. Suggestions come from people you've met before.
4. Stop takes two presses within three seconds. For the first two minutes the window also shows a bin icon to discard a call recorded by mistake (click it twice).
5. A notification says "Saved, 25 min. Transcribing now." A few minutes later a second one says "Ready to check", with Review and File as is buttons.
6. Review opens the review page in a browser. Each speaker has a 10-second clip and a name picker, and the meeting has a suggested title. File as is, or leaving the page for an hour, files the note anyway. Discard deletes the call's audio and transcript and files nothing.
7. The note lands in a notes folder as markdown with simple frontmatter: title, date, time, duration, and the transcript as `**Name** [m:ss]: text`. The audio stays on the server.
8. **On a Mac, a confidential call can stay on the laptop.** Before recording, tick "Private next recording (on this Mac)" in the menu. The window turns violet, with no label, so you can see at a glance that the call is private. After you stop, the Mac transcribes it and labels the speakers itself, about 17 seconds for a 45-minute call on an M5, and serves the review page from 127.0.0.1. The audio never leaves the Mac, and nothing goes to the home server or any cloud service; the only network use is a one-time download of the models. The note goes to the notes folder marked `source: muesli_local`, so the tool that enriches notes with a cloud model leaves it alone.

## Components

1. **Recorder app** (Windows: Python; Mac: a small Swift app with the same Python core inside).
   - **Two tracks.** It records the microphone and, separately, everything the computer plays: WASAPI loopback of the default output on Windows, a Core Audio process tap on the Mac (macOS 14.2+). Both follow the system's default devices and reopen when they change, for example when headphones are plugged in mid-call.
   - **Chunks on disk.** Each track is written as 60-second FLAC files, mono at the device's own rate, plus a log line per audio callback (`{t, frames}`) on one shared clock. The open chunk is raw PCM flushed on every callback. A crash loses nothing, and the next start finishes the chunk.
   - **Upload.** A background thread sends each finished chunk with its SHA-256, then the session manifest (device names, pauses, the people added, start and stop times), then a "finish" call. Finished chunks go up during the call. Nothing is deleted locally until the server has accepted the whole session. If the server is unreachable, everything waits on disk.
   - **The window.** One fixed size in every state (240×116 px), always on top, draggable, with its position remembered. Warnings use a reserved bottom line rather than resizing the window. The name suggestions open in a popup beside the window, never inside it.
   - **The tray or menu bar icon:** two speech bubbles in one flat colour per state (grey ready, red recording, blue paused, amber when one side is silent). Its menu holds Record, Pause, Stop and save, Discard, Show window, Review, File as is, Settings (the two shortcuts), Open log and Quit.
2. **Server** (Python, FastAPI, one background worker with a SQLite job queue). Mine sits on a private network with no login of its own, and the session id (random, never listed) is the only key to a recording. That's safe only while every device on the network is yours: if you share it, or open the server to the internet, add a token the apps send with each request, and turn off the framework's built-in API docs. Each step is repeatable, reads the previous step's files, and retries with backoff.
   1. **Assemble:** place each track on the shared clock from its callback log. Gaps become silence, and paused time is removed.
   2. **Prepare:** estimate the delay and clock drift between the call track and the echo of it in the microphone (GCC-PHAT on windows through the call), then run WebRTC's echo canceller (AEC3) offline, with the call track as the reference. Write a mixed track for playback.
   3. **Transcribe:** two Soniox jobs (async model, English). The microphone job has no speaker separation, because it's all you. The call job has speaker separation ("diarization") switched on. Both get a short "context": the names of the people added, plus names and terms from earlier meetings with them. The files are deleted from Soniox afterwards.
   4. **Merge:** microphone words become "me". A microphone word is dropped when the call track has the same word within 300 ms. A turn breaks on a speaker change or a gap over 1.5 s.
   5. **Enrich:** a small model (one short call through OpenRouter) suggests a title from the opening minutes. Names are prefilled where it's certain: with one person added and one remote speaker, that's them.
   6. **Review, then file:** the review page described above. The note is written atomically (a temporary file, then a rename). Before filing, fillers and stutters ("um", "I I think") are removed by rule; the server keeps the verbatim transcript.
3. **Notes folder.** Plain markdown. Mine is an Obsidian vault, where a separate tool later adds links to people and projects; muesli doesn't depend on it.

## Decisions worth keeping

1. **Two tracks, two transcription jobs.** Your microphone labels you for free, and only the call side needs speaker separation. In a simulation I ran, one mixed track sent to the same service merged me with another speaker almost every time: only about a tenth of the words labelled "me" were mine. Telling it how many people were on the call didn't help. The second job costs about $0.10 more per hour.
2. **Remove the echo before transcribing, not after.** On laptop speakers, almost every word from the other side also turned up on the microphone track. Dropping duplicate words alone still left stray words in my lines. After offline echo removal, none did in a real-room test. With headphones you can skip this step.
3. **One shared clock, logged per callback.** WASAPI loopback, and the Mac's tap, deliver nothing while nothing plays, so a track can't be placed by counting samples. Each block of audio carries the time it arrived; the server rebuilds the silence from the gaps.
4. **Keep every original, forever.** Audio is cheap to store and expensive to lose. Transcripts can be redone as models improve.
5. **Stop needs two presses; Discard in the window only for the first two minutes.** A stopped call can't be restarted, and a mis-click during a call is easy. Later, a call can still be discarded from its review page.
6. **The window never changes size.** Anything that would make it grow goes in the bottom line or a popup.
7. **Names are settled before the note is filed,** because anything that processes notes later (links, summaries) works from the names.
8. **The review page files itself after an hour.** A note with "Speaker 2" in it beats no note.
9. **Say when the microphone is a Bluetooth headset.** When its microphone opens, a headset usually switches to a low-quality call mode, so the window's bottom line says the recording may sound worse.
10. **On the Mac, the native app owns the window, the menu bar, notifications, shortcuts and the audio tap, and starts the Python core as its child.** macOS then asks for the microphone and system-audio permissions once, for the app, rather than for Terminal or Python. Notifications with buttons need a real app bundle. The trade-off: anything that can edit the Python files can record with the app's permissions, so keep that folder somewhere only you can write.

## What you need

- **An always-on computer** your laptop can reach privately (a VPN or a mesh network), with Python 3.12 and enough disk: each hour of call keeps two lossless mono tracks.
- **Windows 10 or 11** with Python 3.12, or a **Mac** with macOS 14.2 or later and Apple's Command Line Tools. The Mac app is built and ad-hoc signed on the Mac itself. It needs no developer account or notarisation.
- **Keys:** `SONIOX_API_KEY` (transcription) and `OPENROUTER_API_KEY` (titles). Only the server holds them.
- **Cost:** about $0.20 per hour of call for the two Soniox jobs, plus a fraction of a cent for the title.
- **Permissions on the Mac:** Microphone, Notifications, and "System Audio Recording Only" (under Screen & System Audio Recording). No Accessibility permission: the shortcuts use Carbon's `RegisterEventHotKey`.
- **Not tested:** the Mac app over a full working week (it's new), and languages other than English.

## A simpler version, on one computer

If you're building your own, you probably don't need a separate server. On a Mac with Apple Silicon, the published code already does this: set `local_only` and every call is recorded, transcribed, reviewed and filed on the Mac (setup steps in the code folder's README; not yet tried on a fresh Mac). The server's own pipeline runs on the laptop, and only the transcription engine changes. To build your own version on another computer:

1. **Record two tracks**, as above. This is the part worth copying exactly.
2. **Transcribe on the laptop.** On a Mac I use NVIDIA's Parakeet TDT 0.6B v2 for the words and FluidAudio's offline diarization (pyannote community-1, converted for Apple's Neural Engine) for who spoke, both through the FluidAudio Swift package. In my benchmark they matched Soniox on accuracy, and its speaker labels agreed with Soniox's about as well as the reference pyannote does. Elsewhere, Whisper (whisper.cpp) for the microphone and WhisperX with pyannote for the call track; a GPU keeps that practical for an hour-long call. Or send the two tracks to a cloud service such as Soniox if you're happy for audio to leave the machine. Speaker labels on real calls, as opposed to recordings played through speakers, are still untested.
3. **With headphones, skip echo removal.** With speakers, keep it, or at least drop microphone words the call track already has.
4. **Serve the review page on localhost** from the same program, then write the markdown note into your notes folder.

## Reference code

The recorder apps are published as the reference implementation: [muesli on GitHub](https://github.com/aksaeri/ai-tools-public/tree/main/tools/muesli/code). Start from them and change what your setup needs. The server is published too, without its cloud parts (Soniox transcription, the title model, and the context it builds from earlier notes): on its own it runs a Mac with no server, where everything stays on the laptop. The code folder's README has the setup steps for that. The brief describes the parts that aren't published.

- `client/src/muesli_win/app.py`: every decision the window, shortcuts and menu reach. Stop needs two presses, Discard only in the first two minutes, the silence warnings and auto-stop, and what each notification says.
- `client/src/muesli_win/chunker.py`: 60-second chunks, the per-callback timing log, and recovering a chunk after a crash.
- `client/src/muesli_win/uploader.py`: the upload queue, hash checks, retries and status polling.
- `client/src/muesli_win/capture.py` and `devices.py`: Windows capture, following the default devices, and reopening with retries.
- `client/src/muesli_win/mac/`: the Mac side of the Python core. It talks to the Swift app over JSON lines on stdin/stdout. Every PortAudio call there has a time limit: on a Mac, stopping a stream can hang inside Core Audio, and then the recording is saved and the Python side restarts itself.
- `client/mac/Sources/Muesli/Tap.swift`: the Core Audio process tap and the private aggregate device behind it.
- `client/mac/Sources/Muesli/Widget.swift`: the window, drawn natively to the same layout as the Windows one, and the private colour.
- `client/mac/Sources/Muesli/Transcribe.swift`: `muesli transcribe <audio> [--diarize]`, the on-device engine for private recordings. It prints each word with its start, end and speaker, in the same shape the server reads from Soniox.
- `client/src/muesli_win/mac/localserver.py` and `uploader.py`: the Mac's own server on 127.0.0.1, which uses no API keys and answers only the client that started it (a per-launch secret it proves it holds), and the rule that a private session only ever uploads there, waiting on disk if it isn't running.
- `client/src/muesli_win/menu.py`: the menu, one list for both platforms, in the order shared with my dictation tool.
