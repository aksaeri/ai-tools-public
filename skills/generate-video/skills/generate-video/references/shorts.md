# Shorts: a filmed gag with a title card

A short is a vertical clip of 12 to 15 seconds for a phone feed: one scene from a video model, played straight, then frozen on its best moment while a title card slams in, ending on its own first frame so it loops. It suits invitations, announcements and campaigns made as a set of comic spots. The joke is in the scene; the card says who it's from and what to do.

Script paths here are relative to the skill's folder: `scripts/film.js` is the one whose full path `SKILL.md` gives.

## 1. Write the scene

One prompt per spot, kept in a file, used word for word for the first take. The structure that worked:

- **Format and look first.** "12-second vertical 9:16 live-action video with synchronised audio." Then the era and the medium it imitates (a 1987 televised pageant, a 2007 reality show, a 1986 prom film), with three or four concrete texture words (soft diffusion, analogue video bloom, handheld documentary camera, anamorphic 35 mm).
- **Timed beats.** "0–4 seconds. Medium close-up. ..." then "4–7 seconds. ..." then "7–12 seconds. Smash cut to ...". Three beats fit 12 seconds. Give the camera move in each.
- **Stage directions.** Say where everyone is and where the camera is in each beat: who stands where, who faces whom, what is in the foreground and what behind, what fills the frame. A scene with several people and no blocking comes out muddled. An ensemble scene of a family facing one man was the weakest take in one set; a two-person close-up and a single reveal were the strongest.
- **Dialogue in quotes, with who says it and how** ("says in a soft Australian accent, ..."). One or two short lines at most; a line over about 15 words gets cut off or rushed.
- **The reveal in the last beat**, so the freeze can land on it.
- **Sound**, beat by beat: the music, a silence where it helps, the effect on the reveal.
- **What to avoid**: "No captions, no titles, no legible writing. No modern objects. No ironic acting or exaggerated comedy faces." Sincere performances make the joke; mugging kills it.
- **Props by shape, not brand**: describe what a real object looks like ("a flat black rectangular body with rounded shoulders, a large circular gold touch sensor"), and say it is rigid and has no face, arms or legs, or the model may animate it.

Keep the campaign's own copy (taglines, dates, the call to action) out of the prompt. It goes on the card, where it can be changed for free.

## 2. Make the take

```bash
node scripts/film.js "$(cat prompts/07.txt)" --seconds 12 --aspect 9:16 --resolution 720p --tag campaign/07 --out takes/07.mp4
```

| Model | 12 s vertical with sound | Notes from use |
|---|---|---|
| `omni` (default) | $0.83 at 720p, $0.28 at 360p | Sharp, good speech, follows timed beats closely. Refused an arrest scene twice (no charge). |
| `wan` (HappyWan) | $0.60 at 480p, $1.20 at 720p | Took the scene Omni refused; bigger, more period hair and props. Speech timing drifts by a second or so. |
| `meta/muse-video-2` | $0.96 at 720p | Top of the leaderboards, but a viewer comparing all three preferred Omni or HappyWan: its faces looked strangely over-sharpened. Timed the dialogue exactly. Its "smash cut" came out as a burnt-out white flash. |

Run `--dry-run` first for the price. Make one take; review it before making another, since most fixes are cheaper in the edit.

## 3. Check the take

- **Speech:** transcribe the clip's sound (`ffmpeg -i takes/07.mp4 -vn -ac 1 -ar 16000 takes/07.wav`, then the transcribe skill or any speech-to-text) and compare it with the prompt. Models drop words ("Dad." went missing from one line) and shift timings. A dropped word that the joke needs is worth a second take; one that it doesn't need isn't.
- **Pictures:** a contact sheet, `render.js takes/07.mp4 --sheet every=1 --out takes/07-sheet.jpg`. Does each beat happen, does the prop keep its shape, is there any writing in the frame?
- **Level:** measure loudness (`ffmpeg -i takes/07.mp4 -af ebur128 -f null -`). Takes vary by 5 dB or more; `render.js` masters the finished short, so the set comes out matched.

## 4. Choose the freeze

The freeze is the first frame of the end card: everything after it in the take is dropped. Look at the last three seconds frame by frame: `render.js takes/07.mp4 --strip 9:12 --out takes/07-strip.jpg`. Choose a frame:

- after the last spoken word and the joke have landed (a head tilt, a smile, the light coming on);
- where the face and the prop sit below the title, which covers the top third of the frame (down to about 400 of 1280), and above the ribbon near the bottom (from about 1050). When the camera has pushed in and the face fills the top, choose an earlier frame rather than moving the title far;
- that is sharp: avoid a blink or a frame mid-move.

## 5. Build the end card

```bash
node scripts/short.js takes/07.mp4 --freeze 11.5 --title "CYBER PARTY" --tagline "IT'S TIME FOR A CHANGE." --out-dir spots/07
node scripts/render.js spots/07/short.html --frame 12.2 --out spots/07/title.png    # the title frame: the freeze + 0.7 s (short.js prints the exact command)
node scripts/render.js spots/07/short.html --out spots/07/short.mp4
```

What `short.js` makes: the clip runs to the freeze and holds it (its sound fades out in 0.1 s); the title's two lines and the ribbon each land with a quick overshoot (52%, 86%, 106%, 103%, 100% over five frames) four and nine frames apart; a three-note sting with a sparkle plays under them; glints flash on the title; after two and a half seconds a white flash covers a cut to the clip's first frame, so a looping player restarts cleanly. The card adds 2.9 seconds.

- **Title:** one or two short lines. Each line is stretched to the same box, so lines of similar length look best.
- **Tagline:** the ribbon holds 42 characters, but over about 26 the letters squeeze and are hard to read on a phone. Shorter is better.
- **Moving things:** `--title-y 40` moves the title down (negative moves it up), `--ribbon-y 1000` moves the ribbon up, both in a 720 x 1280 frame. Move them only when the subject needs it, and keep `--title-y` between about -60 and 100: further up, the title leaves the frame.
- **Glints:** `--glints '[[x, y, frame], ...]'` places sparkles, on the prize or the crown, say; `[]` turns them off.
- **The look:** colours, font, tilt and slant are CSS variables and settings at the top of `short.html`. Change them there for a different campaign, and keep them the same across a set.

## 6. Review

- **The title frame** (`--frame`): no face or the key prop under the title or ribbon, no glint on a face, and no writing from the take showing.
- **`render.js spot/short.html --check`** finds a tagline running off the ribbon or the frame. It always reports the two title lines as overlapping; that is the design (their letters interlock), so ignore it.
- **The finished file**: a contact sheet, and a strip across the end (`--strip` from the freeze to the end) to check the flash and the return to the first frame.
- **Sound**: `render.js` reports the level and any warning. You can't hear it: say so, and that speech was checked by transcript.
- **Phone size**: look at the title frame scaled to about 360 px wide. Can the tagline be read?
- **The first frame** is also the thumbnail in chat apps. It is the take's opening shot, so make that shot a good picture.

## 7. A set of spots

Keep one folder per spot (the prompt, the take, the freeze time, the tagline and the cost). Use the same title, look and sting on every spot; vary the scene, the era and the tagline. Put the finished spots on one review page, playing in a loop, so they can be judged side by side.
