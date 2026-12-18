# generate-video changelog

## 2026-12-19

- **Shorts** (`scripts/short.js`, `references/shorts.md`): a vertical clip from a video model, frozen on its best moment, with a title card that slams in (two lines and a tagline ribbon, each landing with an overshoot), glints, a sting, and a white flash back to the opening frame so the short loops. The look follows a campaign of comic invitation spots made with this skill; colours, font and positions are settings in the generated page. The guide covers writing the scene, choosing the freeze and checking the result.
- **`data-end`** on `<audio>` and `<video>`: the sound stops there (with a 0.1 s fade), and a video holds that frame. The preview honours it too.
- **Fixed: a black first frame.** A render whose first frame shows a video clip could come out with that frame black, because the browser's first screenshot sometimes missed the clip's picture. The renderer now waits until each clip frame is on screen and warms up before the first capture.
- **Fixed:** `--sheet` and `--strip` on a finished video no longer end on a blank tile when its sound runs past its last picture.
- **Dry runs price more models:** `film.js --dry-run` now reads each provider's price fields (per second, in cents, or per video token), so Meta's Muse Video 2, FLUX and Seedance get an estimate too.
- **`sfx.js make sting`**: the end-card sting (three rising notes, a chord and a sparkle, then a breath under the flash).

## 2026-12-18, later

- **The first frame is no longer blank.** Chat apps and embeds use it as the thumbnail, and the template's title used to arrive with the narration, half a second in. It is now there from frame 0. Anything a composition times at 0 appears on the first frame with no fade (before, that was a race the fade sometimes won). `--check` reports a first frame with no text or picture.
- **`--model wan` is now Alibaba's HappyWan**, Wan 3.0's successor: the same price (10 cents a second at 720p), clips up to 45 s, and in a test it took a scene the default model refused. Wan 3.0 is still available as `--model alibaba/wan-3.0`.

## 2026-12-18

- **Voice-only videos no longer crunch.** The master level is now chosen per video (`--loudness auto`, the default): -14 LUFS when there is music, -16 for a voice alone, and quieter (down to -18) when reaching that would make the limiter take more than 1 dB off the loudest peak. A listener heard distortion on loud syllables of a voice-only video mastered to -14, where the limiter was cutting 2 to 4 dB. `render.js` now reports `loudness_target`, `loudness_how` and `limiter_db`, and warns when limiting goes over 1 dB. `--loudness -14` still forces a level.
- **`rebuild.mjs` in the template:** one command after any change narrates only what changed, checks, renders, and writes a poster, a contact sheet and the caption file. Adapted from a series of eleven explainers made with this skill.
- **Guide:** when to burn captions in and when to ship them as a player track (with the `<track>` markup), and how to keep several videos looking like one series.

## 2026-12-09

- **Moved lines keep their sound.** `narrate.js` matches sound to a line by its text, voice and style rather than its number, so cutting, adding or reordering lines no longer re-voices every line after the change. The result counts these as `moved`. Sound for lines no longer in the script is kept in `audio/spare/`, so a line that comes back costs nothing.
- **Word times that come back empty are asked for again.** When the transcription gives most words a time of 0 s, `narrate.js` asks twice more; if that still fails, it spaces the words evenly and lists the line under `word_times_estimated`.
- **Captions.** Every narration run writes `captions.vtt` and `captions.srt`: cues of at most two lines of 42 characters, split at the word times, with spoken spellings put back into reading form ("A I" to "AI", "twenty twenty-seven" to "2027"). A JSON script line can give its own `caption`. `scripts/captions.js` remakes them from any `narration.json`. The template's on-screen captions use the reading form too, and no longer show speech tags such as `<short pause>`.
- **Live preview** (`scripts/preview.js`): a small local server that plays a composition in the browser on the render clock, with sound, a scrubber, frame stepping and a button that saves the current frame as a PNG named by its time. It can draw the caption file and a placeholder circle for a picture-in-picture speaker over the picture, and takes a script for a layer of your own.
- **Brand profiles** (`scripts/brand.js`): turns a brand profile (JSON of colours, fonts, caption style, and a stylesheet, fonts and logos) into `brand/brand.css` for a composition, copies its files in, and prints its rules.
- **Timing-only lines.** `stage.js` plays no sound for a narration line without a `file`, so a timeline made elsewhere (from a recorded take, say) can drive a composition.

## 2026-11-21

- **Voices come from a pool.** `assets/voices.json` lists fourteen narration voices, chosen by ear in a blind test of 30 from Google's voice library (Australian, British, American, Irish, New Zealand, South African and Kenyan; eight women and six men), each with a short name. The default `--voice pool` picks one at random for a new output folder, in proportion to each voice's `weight` (how often the listener preferred it in paired comparisons), and the folder keeps it on later runs. `--voice Walnut` chooses one by name. Google's named voices and library ids still work. The result reports `voice_name` and `voice_how`. The old default, `en-au-storyteller-1`, is in the pool as Hollow, and folders narrated before this update keep their voice.

## 2026-11-10, second update

Sound, brought in line with a second research round (voice, music, effects, mixing). Existing compositions still render; their sound will measure differently.

- **Narration lines are trimmed and levelled.** Each line loses the silence at its ends and is brought to -20 LUFS, so lines start on time and match in loudness. All lines are made again once after this update. `--redo 03,07` makes named lines again.
- **The mix is set by measurement.** Music marked `data-role="music"` is levelled 12 LU under the voice and lowered a further 8 dB while the voice speaks. The finished sound is brought to -14 LUFS with peaks under -1 dB (`--loudness` changes or disables that). `render.js` reports loudness, peak and how far the music sits under the voice, with warnings.
- **Default voice** is now `en-au-storyteller-1` (Australian, low and calm), picked by ear from 44; it was `Kore`. `--voice` takes any named voice or any id from Google's voice library.
- **Sound effects** (`scripts/sfx.js`): a synthesised set (whoosh, pop, tick, thud, puff, riser, chime), and a search of Openverse for short public-domain recordings.
- **Music** is asked for as a bed under a voice by default (`--plain` turns that off), with the ending placed; a note of the prompt and terms is saved beside the file.
- **Guide:** a Sound section in `references/composing.md`: voices and style, music, effects, and how to check a mix nobody can hear.

## 2026-11-10

First version.

- **Film** (`scripts/film.js`): a clip from a video model. Default is Gemini Omni 1.2 Flash through the Gemini key (3 to 15 seconds, sound included, about 7 cents a second at 720p). Other models go through OpenRouter by id; `wan` and `seedance` are short names. `--image`, `--last-frame` and `--ref` start from or match pictures. `--dry-run` checks the request and estimates the cost.
- **Compose** (`scripts/render.js`): turns an animated HTML page into an mp4 with headless Chrome and ffmpeg. The page's clock is controlled, so renders are identical every time. Also makes contact sheets, frame strips and single frames, and `--check` reports text that is cut off, clipped, overlapping, partly hidden, too small or shown too briefly. `--sheet`, `--strip` and `--frame` also read a finished video file.
- **Narrate** (`scripts/narrate.js`): one sound file per script line with Gemini TTS, a timeline, word times and a speech check (the last two through Groq Whisper). Unchanged lines are not generated again.
- **Music** (`scripts/music.js`): an instrumental piece from Google's Lyria, 8 cents. Sound tracks in a composition can fade out at the end (`data-fade-out`) and repeat (`data-loop`).
- **Template** (`assets/template/`): `stage.js` times scenes and elements from attributes, including times tied to narration lines and words.
- **Guides**: `references/composing.md` and `references/filming.md`.
- Usage log: `~/skills-output/generate-video/usage.jsonl`.

A fresh agent made a video from these instructions alone before release; its ten findings are fixed in this version (rate-limit retries, timeline kept in step with the sound files after a failed run, British spellings in the speech check, contact sheets from a finished mp4, SVG transforms left alone, clearer length and pause guidance).

Not tested on Windows.
