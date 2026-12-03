# Voice Key: a brief for rebuilding it

This describes a personal voice-dictation system so it can be rebuilt from scratch to suit a different setup. It describes behaviour and decisions, not code. Where a number is given (timeouts, clip counts, sample rates), it is the value the original uses; treat it as a sensible default, not a requirement.

## What it does

You tap a mic (Android) or press a hotkey (Windows or Mac), speak, and stop. The audio is transcribed by Whisper, cleaned up by a small language model (punctuation, paragraphs and filler removal, never rewording), and the text lands where you were typing: typed into the focused field on Android, or put on the clipboard on Windows and Mac.

## What you need

There are two ways to set it up. Start with the first unless you want dictation on your phone.

- **On one computer.** The server runs on the same Windows PC or Mac as the desktop app and listens only on that computer, so other computers can't reach it. You need Node 20 or later, and either a Groq API key or a Whisper server of your own on that computer (see "Build it on one computer").
- **With a home server.** An always-on computer that your phone and other computers can reach privately (a VPN or a mesh network), running Node 20 or later, with a Groq API key that only the server holds. The original runs this way, and it is what the phone app needs.

For the apps:

- **Windows 10 or 11 with Python 3.10 or later** for the tray app.
- **macOS 13 or later** for the menu bar app, with Apple's command line tools and `uv`. The original runs on macOS 26. The optional private mode needs Apple Silicon and `ffmpeg` (Homebrew), and downloads about 2.5 GB of models the first time.
- **Android 13 or later** for the floating mic, installed from outside the Play Store. Android asks you to "Allow restricted settings" before an accessibility service can be turned on, and Play Protect's app scanning may need to be off while you install. Turn it back on afterwards.
- **Any modern browser** for the optional web page. It needs to be served over HTTPS, or from the same computer, so that the browser allows the microphone.

## Build it on one computer

This keeps everything on your own machine. With a local Whisper server your audio never leaves it; only the text goes to the cleanup model, unless that is local too.

1. **Run the server.** In `code/reference-server/`, run `npm ci`, then `GROQ_API_KEY=<your key> node server.js`. It listens on `127.0.0.1:8093` and saves each recording and its text in `recordings/` next to it.
2. **Run the desktop app.** Its default server address is `http://127.0.0.1:8093`, which is that server. On a Mac, `mac/install.sh` builds `Voice Key.app` in `~/Applications`. On Windows, run `uv sync`, then `uv run python -m voice_key_win` (or `run.vbs` to start it without a console window).
3. **Keep the audio local, if you want to.** Run a Whisper server with an OpenAI-compatible API on the same computer (Speaches is one), then start the server with `VOICE_STT_BASE` set to its address and `VOICE_STT_MODEL` to its model name. For the cleanup step, either point `VOICE_CHAT_BASE` and `VOICE_CLEANUP_MODEL` at a local chat model behind an OpenAI-compatible API (Ollama has one), with `VOICE_CLEANUP_REASONING_EFFORT` set to empty for models that don't take that setting, or switch cleanup off in the app and use Whisper's text as it comes. With both local, set `GROQ_API_KEY` to any value: the server only checks that it is set.

The original has only been measured with Groq, at about half a second per dictation on the server. A local Whisper and a local cleanup model will be slower, and how much slower depends on the computer and the models; that hasn't been measured. A small local model may also reword more than gpt-oss-20b does. Try it on your own dictations first.

## Components

1. **Transcription server** (about 370 lines of Node/Express, listening on 127.0.0.1; this is the reference code, and the original has since grown into the larger service described under "My home server now"). Endpoints: `POST /transcribe`, `GET /healthz` (server liveness only; Groq is not checked). It holds the Groq API key, saves the audio and a JSON record per dictation, and calls Groq at least twice. **It has no login.** It relies on being reachable only from your own computer or a private network that only your devices can join, behind a reverse proxy that maps a path prefix to it and strips the prefix. Clients are configured with a base URL and call `<base>/transcribe`. A web page open in your browser can still send requests to it, so the reference code refuses requests addressed to unknown host names (DNS rebinding), takes only audio at `/transcribe`, refuses other sites' requests, and runs a few transcriptions at a time. Add a login before exposing anything like this more widely.
2. **Android floating mic** (an AccessibilityService, Android 13+). A small disc beside any other keyboard (Gboard, say). It types into the focused field through the accessibility input connection (`FLAG_INPUT_METHOD_EDITOR`, `InputMethod.AccessibilityInputConnection.commitText`). An earlier version replaced the keyboard entirely; that was retired because a mic beside the user's own keyboard does the job better.
3. **Windows tray app** (Python: sounddevice, soundfile, pystray, pywin32, tkinter).
   - **Hotkey and icon.** A global hotkey `Ctrl+Shift+;` (RegisterHotKey) toggles start and stop. The tray icon is a small five-bar sound wave in the taskbar's own colour (white on a dark taskbar, dark grey on a light one). It turns red while recording, becomes three dots while sending, gets a slash when the server is unreachable, and a dot at the corner when clips are queued.
   - **Recording window.** A small strip at the bottom centre of the screen, shown only while recording or sending: a calm five-segment level meter, the time so far, and in the last 30 seconds the time left in amber, then "Sending…". It must never take keyboard focus, because you paste into the app you were dictating into, so it is shown and hidden through Win32 with no-activate flags rather than through the GUI toolkit.
   - **Sounds.** Recording started, recording stopped, one chime when the final text is on the clipboard, and short beeps at 15, 10 and 5 seconds before the safety stop. A notification previews the text.
   - **Settings** live in `%APPDATA%\voice-key-win\config.json`: endpoint, hotkey, device name (stored by name, since device indices renumber), sounds, notifications, recording window, max recording seconds (600), health poll seconds (30), request timeout seconds (120), queue max attempts (10), and the clipboard gap (0.3 s). When a default changes in a new version, a saved value equal to the old default moves to the new one, because the file holds every key and would otherwise pin the old value forever.
   - **Tray menu:** the status line ("Ready", "Server unreachable · 2 queued"); Start or Stop dictation; Recent, the last five dictations, any of which can be copied again (kept in `recent.json`, last 5); Retry N queued; Microphone; Settings…, a small window with the Sounds, Notifications and Recording window switches and buttons for the log and the settings file; and Quit Voice Key. The menu has the same order and wording as the Mac app's.
4. **Mac menu bar app** (the same Python code as the Windows app for recording, sending, the queue and the safety stop; only the parts that touch the system differ).
   - **Menu bar and window.** A menu bar icon with the same states as the Windows tray, drawn as a template image so macOS paints it in the menu bar's own colour. While recording it turns red and its bars follow your voice. The menu matches the Windows tray, with a Private (on this Mac) switch added, and Settings… opens with ⌘,. The recording window is the same, as a panel that never takes focus (PyObjC/AppKit), with the system's red and green. It has no Dock icon.
   - **Hotkey.** `Ctrl+Shift+;`, registered as a Carbon hotkey, which needs no Accessibility or Input Monitoring permission.
   - **Microphone permission and the app's identity.** macOS credits the microphone, the menu bar item and notifications to the app whose executable is running. So the installer builds a small `Voice Key.app` whose executable is a compiled launcher that loads the project's Python into its own process (`dlopen` of libpython, then `Py_BytesMain`, with the virtual environment's Python as `sys.executable`). macOS then lists the app as Voice Key everywhere, not as Python. Without a shared libpython the launcher falls back to starting Python as its child, which still keeps the microphone permission on the app.
   - **Private mode** (Private (on this Mac) in the menu). Dictation runs entirely on the Mac, and nothing is sent to the server. NVIDIA's Parakeet (0.6B, through MLX) transcribes in about 0.3 seconds, and Qwen3.5 2B cleans up with the server's own cleanup prompt in about 1.5 seconds, so a typical note is ready in under 2 seconds. Both were chosen by benchmarking on a MacBook Air M5: on public test sets Parakeet made fewer errors than the cloud Whisper the server uses. The models load when the mode is switched on (about 3 GB of memory) and unload when it is switched off. A failed private dictation is kept on the Mac, never queued for the server. While recording in this mode the window turns violet and the sounds play in a lower register, with a short chime after the start sound, so you can tell the modes apart by eye and by ear.
   - **Clipboard, sounds and notifications** through NSPasteboard, `afplay` and UNUserNotificationCenter (with `osascript` as the fallback when notifications aren't allowed). Settings, log, queue and the recent dictations live in `~/Library/Application Support/voice-key-mac/`.
5. **Browser page** (optional). Records with MediaRecorder, shows the cleaned text with the raw text expandable, and copies it.

Android Settings (shared preferences): server base URL, cleanup on/off (off sends `raw=1`), microphone choice (applied with `setPreferredDevice`), floating mic on/off, and the floating mic's docked edge and height. Settings also shows the recent-dictations list, stored in `filesDir/dictations.tsv` (last 10, survives restarts), and a status log in `filesDir/status-log.tsv` (last 50, with full error detail). Held text lives only in memory and is lost if the app process restarts.

## The request

```
POST /transcribe[?raw=1]
Content-Type: audio/mp4 | audio/flac | audio/webm | audio/ogg
X-Device-Info: <URL-encoded JSON, e.g. {"label":"phone mic"}>
body: raw audio bytes (limit 50 MB)

200 → { "id", "raw", "cleaned", "fmt", "bytes", "stt_s", "cleanup_s", "cleanup_warning" }
error → { "error": "<message>" } with the upstream HTTP status (400 for an empty body)
GET /healthz → { "ok": true }
```

- `raw=1` skips cleanup; `cleaned` then equals `raw`.
- The client uses `cleaned`, falling back to `raw`.
- `fmt=1` asks for spoken formatting ("comma", "new paragraph" said aloud). The original has it switched off on the server, and ignores the flag, because its user never dictated punctuation and the feature cost more than it gave (see "Spoken formatting, and why it's off").

## Audio flow

1. **Record.**
   - Android: MediaRecorder, MPEG-4/AAC, 16 kHz, mono, 48 kbps, to `cacheDir/clip-<epoch ms>.m4a`. The accessibility service must use the `VOICE_RECOGNITION` source, the only one Android lets an accessibility service capture. Statuses shown: "Nothing recorded" (under 1000 bytes), "Recording too short" (MediaRecorder stop failed), and a retry prompt for any failed send.
   - Windows and Mac: 16 kHz mono int16 in memory, encoded to FLAC in memory (lossless, and faster end to end than WAV).
   - Safety stop: 5 minutes on Android, where the timer turns amber in the last 30 seconds; 10 minutes on Windows and Mac, with the warning beeps and the countdown in the recording window.
2. **Send.** One POST with the audio as the body. Android timeouts: 10 s to connect, 120 s to read.
3. **Server saves first.** It mints an id (`<ISO timestamp to the second>_<6 random chars>`) and writes `recordings/<id>.<ext>` before calling anything that can fail.
4. **Speech to text.** Groq `/openai/v1/audio/transcriptions`, model `whisper-large-v3-turbo`, `language=en`, no prompt.
5. **Tidy up later, never on success.**
   - Android prunes when the next recording starts. It keeps the newest 2 clips, any clip armed for retry, and the newest 5 failed clips in the history.
   - Windows writes a clip to disk only if the send fails (`%APPDATA%\voice-key-win\queue\<stamp>.flac` plus a `.json` with attempts and the last error). It deletes the clip only after the cleaned text reaches the clipboard.
   - The server keeps audio and JSON for N days (the original keeps everything, as a test set for prompt changes).

## Text flow

1. **Whisper returns raw text.**
2. **Near-silence check.** If the whole transcript, ignoring case and punctuation, is empty punctuation, "you", "thank you", "thanks for watching" or "thank you for watching", return empty raw and cleaned, so the client takes its "nothing heard" path. These are what Whisper writes for an accidental tap or a silent clip: 15 of 656 clips in the original, none of them real speech. Match the whole transcript only ("Thank you, Sam." is dictation). Groq's `no_speech_prob` was 0 for all of them, and loudness overlapped real one-word dictations, so the text is the only usable signal. Keep what Whisper said in the JSON record.
3. **Cleanup.** Groq `/openai/v1/chat/completions`, model `openai/gpt-oss-20b`, `reasoning_effort: "low"`, temperature 0.2, `max_completion_tokens: 8192`, with the prompt below as a single user message.
   - **Effort.** At the model's default effort it rewrote instead of cleaning.
   - **Room to think.** gpt-oss reasons before it answers, and on Groq's default cap of 2,048 tokens the reasoning sometimes used up the whole allowance. The answer then came back empty, or cut off mid-sentence after about 1,700 words. A typical dictation uses about 400 tokens.
   - **Paragraphs are decided by length, not by the model.** Under 150 words (about a minute of speech) the prompt asks for one paragraph. At 150 or more it asks for breaks where the topic changes, in paragraphs of about 80–150 words. An earlier rule ("paragraph breaks where the speaker clearly paused") produced three different layouts for similar dictations, because the model sees text, not audio.
4. **Judge the answer, retry once, then fall back.**
   - **Unusable answers.** An answer is unusable if the model ran out of room (`finish_reason: "length"`), if it came back empty, or if it kept fewer than 60% of the words Whisper heard (on 40 or more words). The filler rule never took a test clip below 88%.
   - **Text inside the tags.** Take the text between `<cleaned>` tags. With no closing tag, strip any stray tag and use the rest.
   - **Retry, then raw.** If the answer is unusable, call once more. If that fails too, return Whisper's raw text as `cleaned`, with a warning. The user never gets nothing, or half of what they said.
5. **Tidy the layout in code.** Remove trailing spaces at line ends (the model sometimes uses Markdown's two-space line break). A dictation under 150 words becomes one paragraph. In a longer one, a lone line break becomes a space, and a paragraph under 40 words joins the next, so a paragraph per sentence cannot survive. Replace Unicode hyphens (U+2010, U+2011) with plain ones.
6. **Server records** `recordings/<id>.json` with: id, timestamp, content type, bytes, user agent, device label, raw, cleaned, fmt and whether the client asked for it, both model names, both timings, and any cleanup warning or near-silence drop. A failure records `error` and `http_status` instead.
7. **Deliver.**
   - Android: if the focused field is the same one that was focused when recording stopped, commit the text at the cursor. First add a space if the character before the cursor isn't whitespace. Track "same field" with an epoch counter that increments on every non-restarting `onStartInput` and on `onFinishInput`.
   - Windows and Mac: put raw on the clipboard, wait 300 ms, then put cleaned, and play the one "ready" chime. Skip raw if it's identical. The user pastes cleaned with Ctrl+V. Raw is meant to sit one step back in clipboard history (Win+V), which reads the clipboard a moment after each change, so a copy replaced too soon is never recorded. 150 ms was too short. Even at 300 ms the history doesn't always keep both, and the original's user decided that was fine. Never type into a window, and never touch the clipboard for an empty transcript. Dictated text stays in the clipboard (and in Windows' clipboard history) until something replaces it, and a failed clip stays in the queue folder until it is sent or deleted.

## States and recovery

States: `IDLE → RECORDING` (tap) `→ TRANSCRIBING` (tap, or the safety stop) `→ IDLE` (reply, error or cancel). Taps during TRANSCRIBING are ignored; one dictation is in flight at a time.

Exits from TRANSCRIBING:
- **Delivered.** The text is typed in or on the clipboard.
- **Held.** The field changed, or no field is focused. Keep the text in a one-slot recovery and insert it on request into whatever field is focused then. The password check applies both at delivery (a password field drops the text) and at insert time (it won't insert into one).
- **Failed.** Keep the clip on disk and arm a retry. Retry reuses the same file.

Recovery handles:
- Floating mic: an amber outline. A tap always starts a new recording (so a tap never changes meaning). A long-press opens a menu: Insert held text / Retry failed send / Settings.
- Settings: a list of the last 10 dictations (sent, held, failed) with Copy, and Retry for failed clips.

Windows queue:
- Every failed send is queued.
- The queue drains oldest first: when the server becomes reachable again, every 5 minutes while entries exist, or from the tray menu.
- A drain stops on the first retryable failure (no status, ≥500, 408, 429).
- Other 4xx responses move the clip to `queue/failed/`.
- A clip waits for a manual retry after 10 attempts.

## Speed

Median server time per dictation in the original, from its own records (upload time is extra and not recorded):
- **Phone:** 0.55 s, made up of 0.20 s for Whisper and 0.33 s for cleanup. The typical phone dictation is about 40 words.
- **Windows:** 0.99 s. Windows dictations run longer, about 125 words; under 60 words it's 0.63 s.

Cleanup time grows with length, because the model reasons in proportion to how much there is to judge. The filler rule roughly doubled it on long clips, to about 2 s for 300 or more words. Groq is what makes this fast; a slower provider changes how the whole thing feels.

## Connection status

- `GET /healthz` with a 3 s timeout.
- Android checks on demand, not on a timer: when the mic appears and after a failed send. It caches a good result for 30 s and a failure for 5 s. A successful dictation counts as a good result.
- Windows does a 1 s preflight at recording start (it plays an error sound but keeps recording) and polls every 30 s.
- Display:
  - Floating mic outline: solid green when OK, red with a 60° gap at the bottom when unreachable, thin grey while checking.
  - Windows tray icon: a slash through it when unreachable.

## The floating mic (Android)

- **Visibility.** Show it only when all of these hold:
  - the floating mic is enabled;
  - a field is focused (the accessibility `InputMethod`'s `onStartInput`/`onFinishInput`);
  - it's not a password field;
  - a keyboard window is on screen (`getWindows()` contains `AccessibilityWindowInfo.TYPE_INPUT_METHOD`, which needs `canRetrieveWindowContent` plus `flagRetrieveInteractiveWindows`; re-check on `TYPE_WINDOWS_CHANGED`).

  Exception: keep it showing while recording or sending, so the user can always stop.
- **Look.**
  - A 46 dp dark disc with a white mic, docked to a screen edge and draggable (it snaps to the nearer edge).
  - While recording it grows inward into a 132 dp pill with an elapsed timer, a 2.25 s level waveform, and a red stop disc under the thumb.
  - While sending, the outline spins.
  - An overlay window of `TYPE_ACCESSIBILITY_OVERLAY`, never focusable (focus would dismiss the keyboard).
- **Statuses** show as toasts, since the disc has no text slot.

## Spoken formatting, and why it's off

The original once let you say "comma", "full stop" or "new paragraph" and get the mark. That needed two things: a prompt sent to Whisper telling it to write those words out rather than convert them, and a longer cleanup prompt that turned them into punctuation. Whisper treats its prompt as the transcript so far, not as instructions. In quiet audio it sometimes recited the prompt, and in noisy audio (dictating on a train) it filled hard-to-hear stretches with the prompt's own words, such as "you can also convert them into punctuation…". The server caught most recitals by looking for six of the prompt's words in a row and re-transcribing without the prompt, but shorter fragments got through. The user never dictated punctuation, so the feature was switched off. Whisper now gets no prompt, and the problem cannot occur. If you want spoken formatting, expect to build the recital check too.

## Rules worth keeping

1. Write the audio somewhere durable before any network call, and name each clip uniquely.
2. Return raw as well as cleaned; if cleanup fails, return raw alone.
3. Never lose a finished transcript: hold it if the field changed, keep or queue the clip if the send failed.
4. Never put dictated text into a password field.
5. Cleanup punctuates and removes filler; it never rewords, summarises or completes.
6. Don't send Whisper a prompt unless you need to: it can recite it into your text. Return nothing when the whole transcript is a stock near-silence phrase.
7. Give a reasoning model room to think, judge its answer, retry once, then fall back to the raw text.
8. Decide layout in code where you can: the model can't hear pauses.
9. Keep model names configurable: Groq has withdrawn models with a day's notice.
10. On Android, show the floating mic only while a keyboard is on screen. On Windows and Mac, never let the recording window take focus.
11. On a Mac, start Python from a compiled launcher that stays running. Then the microphone permission belongs to your app.

## Server or no server

There are three shapes, from simplest to the original:

- **No server.** Each app calls Groq directly, with a key in its settings: the same two calls and the same prompt. A prompt or model change then means updating every app. The save-the-audio-first rule then applies on the device.
- **A server on the same computer.** One copy of the prompts and models, one recordings folder, and the option of a local Whisper. This is "Build it on one computer" above.
- **A home server.** The original's shape. Every device sends to one always-on computer over a private network, so the phone, the PC and the Mac share the prompts, the models, the key and one archive.

## My home server now

Since this brief was first written, the original's server has become a larger speech service, which will also take meeting recordings. It is not in the reference code, because most of it is about running one particular machine safely. The ideas are what you might borrow:

- **Every recording is kept**, encrypted, with a recovery key kept somewhere else.
- **Old recordings can be found and re-run** with a different model or prompt, and each result is stored as a new version beside the old one, so a change can be judged on real dictations before it goes live.
- **A guard on the cleanup step.** If the cleaned text changes more than a quarter of the words on a dictation of 40 words or more, it counts as a rewrite: the cleanup is tried once more, then Whisper's text is used instead.
- **It runs as its own locked-down service**, checks itself every night, and tells me when something needs attention.

The "How it works" page shows how the devices, this service and the meeting recorder fit together.

## The cleanup prompt

`{{input}}` is replaced by the raw transcript, and `{{paragraphs}}` by one of the two paragraph rules below, chosen by the transcript's word count. `{{names}}` adds a rule listing names and terms to spell correctly, from a file of one name per line (see `prompts.js`); with no file it is replaced by nothing. The original has it switched off: with it on, the cleanup rewrote a 377-word dictation in 2 of 4 runs.

```
You are cleaning up a raw speech-to-text transcript so the speaker can paste it directly into a chat thread. The output will be auto-copied to the clipboard, so the speaker may not re-read carefully.

Make ONLY these changes:
1. Add punctuation (commas, periods, question marks). {{paragraphs}}
2. Capitalize sentence starts and proper nouns.
3. Remove pure filler, and nothing else: "um", "uh", false-start stutters ("the the", "I I"), and these verbal tics:
   - "like" used as a pause or hedge: "it's like a big problem" → "it's a big problem"; "we could like move it" → "we could move it". Keep "like" when it means similar to, such as, enjoy or want: "feels like", "looks like", "something like", "things like taxes", "I'd like".
   - "sort of" and "kind of" used as hedges before a verb, adjective or phrase: "we can kind of talk about it" → "we can talk about it"; "it's sort of too bouncy" → "it's too bouncy". Keep them when they mean a type of: "some kind of widget", "a sort of homebrew version", "this kind of thing".
   - "you know" and "I mean" when meaningless.
   Delete only the tic itself and fix the punctuation around it; never rephrase the sentence to absorb it. Every other word stays, including "maybe", "just", "so", "and", "actually", "I guess", "I think" and sentence-opening "And" or "So": they are how the speaker talks, not filler. If deleting a tic would leave the sentence ungrammatical, keep the tic.
4. Fix obvious Whisper transcription slips where the correction is unambiguous from immediate context (e.g. "rank is the just a list" → "rank is just a list", duplicated words, mis-split words, a contraction missing its ending such as "they don control" → "they don't control" or "that true" → "that's true"). Only fix if you are highly confident.{{names}}

Do NOT:
- Swap any word for a synonym, even if the synonym seems more natural.
- Paraphrase, summarize, condense, or smooth out the speaker's phrasing.
- Complete a sentence the speaker did not finish. If the transcript ends mid-thought, leave it mid-thought — even by a single word. Example: raw ends "I will leave it as your final" → output ends "I will leave it as your final" (NOT "your final decision" or "your final call"). The truncation is the speaker's actual state and must be preserved.
- Reinterpret a phrase even if it sounds odd. If unsure, leave it as-is.
- Add information, examples, or clarifications the speaker did not say.

If you are uncertain whether a change is safe, do not make it. The speaker prefers verbatim with punctuation over a polished rewrite.

<transcript>
{{input}}
</transcript>

Return your result in this exact format:
<cleaned>
[cleaned transcript here]
</cleaned>
```

Under 150 words, `{{paragraphs}}` is:

```
Return a single paragraph: no line breaks at all.
```

At 150 words or more:

```
Split the text into paragraphs where the topic changes, with one blank line between paragraphs. Paragraphs run to about 80-150 words each, so a 300-word transcript usually has 2 or 3 and an 800-word one about 6. Never put each sentence on its own line, and never end a line with spaces.
```

## Reference code

The `code/` folder next to this page has three parts, copied from the original with names and addresses replaced. Each passes its own tests.

**`reference-server/`**, the server for one computer or a home server (`npm ci`, then `node --test`):

- `server.js`: the request and its answer, saving the audio first, the near-silence check, the Whisper and cleanup calls, judging the answer with one retry and the fall-back to raw text, and the JSON record. The settings are environment variables near the top: `VOICE_PORT`, `VOICE_STT_BASE`, `VOICE_CHAT_BASE`, `VOICE_STT_MODEL`, `VOICE_CLEANUP_MODEL`, `VOICE_CLEANUP_REASONING_EFFORT` (empty to leave it out), `VOICE_RETENTION_DAYS`.
- `prompts.js`: the cleanup prompt, the paragraph rule, the layout tidy-up in code, and the check for Whisper reciting a prompt.
- `retention.js`: deleting recordings older than N days (0 keeps everything).
- `public/`: the browser page.

**`desktop-client/`**, the Windows tray app and the Mac menu bar app (`uv sync --extra dev`, then `uv run pytest`):

- `src/voice_key_win/app.py`: the states, the clipboard order, and the queue with its drain and give-up rules.
- `recorder.py`: recording, FLAC encoding, and choosing the microphone by name.
- `queuestore.py`: the queue on disk.
- `config.py`: the settings and how a changed default reaches an existing install.
- `overlay.py`, `tray.py` and `icons.py`: the recording window, the tray menu and the sound-wave icons. `recent.py` keeps the last five dictations.
- `winglue.py`: the Windows hotkey, the clipboard and the window that never takes focus.
- `src/voice_key_mac/`: the Mac front end. `macui.py` is the menu bar, panel and Settings window, `bundle.py` builds `Voice Key.app` and its launcher, `local.py` is the private mode, `private_cues.py` its colour and sounds, and `instance.py` stops a second copy starting. `mac/install.sh` puts it together.
- `sounds/`: four simple tones made for this copy. The original uses library sounds that can't be shared.

**`android/`**, the floating mic (`./gradlew testDebugUnitTest assembleDebug`; set your server's address in the app's Settings):

- `FloatingDictationService.kt`: when the mic shows, tracking which field is focused, and typing the text in.
- `FloatingControl.kt` and `FloatingRules.kt`: the disc, its recording pill and its visibility rules.
- `DictationEngine.kt` and `DictationRules.kt`: recording, the round trip, holding text and retrying failed sends.
- `TranscribeClient.kt` and `Connectivity.kt`: the request and the connection check.
- `FloatingPanel.kt`, `PanelRules.kt` and `DictationHistory.kt`: the long-press panel of recent dictations.
- `Updater.kt`, `UpdateRules.kt` and `UpdateReceiver.kt`: installing a newer build from the app's own Settings.
