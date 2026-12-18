# Common rules for every demo video

You are making one narrated demo video for a page titled "{PAGE_TITLE}". Its viewers: {AUDIENCE}. Many will watch with the sound off and turn on the player's subtitles. The narrator speaks to the viewer as "you"; the owner's own words stay on the page.

## How
- Use the generate-video skill's **compose** route only: an animated HTML page rendered to mp4. Never use film.js (no video-model clips).
- Read ~/.claude/skills/generate-video/SKILL.md, its local.md and references/composing.md first, and follow them: storyboard, template, narrate.js, `render.js --check`, contact sheets, then the final render.
- The narration lines in your video brief are final. Don't change their wording. If a line won't voice cleanly after two `--redo` takes, report it.
- Length: {LENGTH} (about 25 seconds for one use case; 45 to 90 seconds for one explainer per tool).
- Voice: {VOICE}, the same for every video in the series.
- **No music** unless the brief asks for it. At most three quiet effects, each with a cause on screen.
- **No burned-in captions.** Hide the template's captions element, and deliver `audio/captions.vtt` as `out/<id>.vtt` for the player to offer as subtitles.
- **Render the final at `--loudness -18`.** At the default -14, a voice-only mix pushes loud syllables into the limiter, and they sound crunchy on speakers.
- Make a `rebuild.sh` that re-voices changed lines, then checks, renders, and writes the poster, contact sheet and .vtt in one pass, so a script edit costs one command.
- Tag every paid call `--tag {TAG}/<your video id>`. Spending cap: US$0.60 for your video.

## The look (one series)
- Match the look of the series: {LOOK}. If other videos in this package are finished, copy their shared styles (a `series.css` and `series.js`, or their `comp.html` and `stage.css`). Read them; don't edit them.
- Two kinds of scene work well together: a generic window of the tool where the user asks and gets the answer, and schematics on a plain background that show what happens underneath (files fanning out, text being filtered, items sorting). The schematics do the explaining.
- Fixed camera. One idea per scene. Bring each picture in as its word is spoken (`data-at="n03:word"`), never after.

## Privacy (strict: this page is public)
- No real names of people or organisations, and no hostnames, IP addresses, URLs, emails, account names or session ids.
- No real screenshots: draw everything on screen in HTML, with invented generic data.
- Product names you may show: {ALLOWED_NAMES}.
- Don't copy any company's logo or exact interface. A generic, friendly look is enough.

## Accuracy
Show only what the narration and scene list describe. Don't add claims about features.

## Deliver
- The final video at `<your folder>/out/<id>.mp4`, and its subtitles at `<your folder>/out/<id>.vtt`.
- A poster at `<your folder>/out/<id>.jpg`: a clear frame that shows the idea, 1280x720 (render with `--frame`, then scale it with ffmpeg).
- The contact sheet of the finished mp4 at `<your folder>/out/final-sheet.jpg`.
- A report back in under 150 words: the duration, the total cost for your tag from the usage log, the `--check` result, what you looked at on the contact sheet and changed, any line the speech check flagged, the true peak, and anything you couldn't do.
