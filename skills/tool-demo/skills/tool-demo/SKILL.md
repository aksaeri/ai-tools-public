---
name: tool-demo
description: Package a tool or skill so other people can see what it does and rebuild it themselves - a page of use cases, a rebuild brief, and short narrated demo videos with mocked-up screens, all checked for private details. Use when asked to demo, showcase, document or package a tool or skill for friends, colleagues or a public page, or to make "a video for each use case".
allowed-tools:
- Bash(python3 ${CLAUDE_SKILL_DIR}/scripts/scaffold.py *)
metadata:
  platforms:
  - claude-code
  complexity: medium
  prereqs:
  - python3
  - 'the generate-video skill (for videos): Node 22+, ffmpeg, Google Chrome, GEMINI_API_KEY'
  provenance:
    author: aksaeri
    written: 2026-11
---

# tool-demo

Turns a tool you've built into a package someone else can learn from: what it's for, how you use it, how they could build their own, and a short video for each use case. It isn't a release: nothing here installs or tests the tool on other machines.

**If `local.md` exists next to this file, read it first.** It says where packages go on this machine, which site they're published to, and who owns which tools.

## What a package holds

```
demo/
  <tool>-brief.md        a brief for rebuilding it (references/brief-template.md)
  page.md                the use cases, how you use it, and the videos (or the site's own page file)
  video/<id>.mp4 + .jpg  one short video per use case, with a poster frame
  VIDEO-BRIEF-COMMON.md  the shared rules every video follows
```

`python3 ${CLAUDE_SKILL_DIR}/scripts/scaffold.py <tool> --out <folder> [--uses N] [--dry-run]` creates this skeleton, with one numbered slot per use case. `--dry-run` lists what it would write.

## Steps

1. **Read the tool, not your memory of it.** Its SKILL.md or README, its scripts, and its changelog. Note what it needs: software, keys, accounts, costs, and what it hasn't been tested on.
2. **Get the owner's own words.** "How I use it" is in the owner's voice, so never invent it. Ask the owner (or the session that owns the tool) for two or three sentences based only on what they've actually done with it, and show the result to them before it goes public.
3. **List the use cases.** One line each, concrete: "turns a folder of receipts into a spreadsheet", not "helps with finance". Four to ten is plenty. Each use case gets a paragraph and a video.
4. **Check facts that aren't yours.** When the page compares the tool with someone else's product, check those claims against that product's current official docs, and write "I found nothing in the docs about X" rather than "it can't do X".
5. **Write the brief** from `references/brief-template.md`: the problem, what it does, components, decisions worth keeping, what you need. It describes behaviour and decisions, so a reader can rebuild it on their own setup. When the code is published too, end with a **Reference code** section that links it as the implementation to start from and says which file settles which decision. The brief explains why; the code shows how.
6. **Make the videos** (below).
7. **Check for private details** (below) across the page, the brief and every video frame.
8. **Publish** where `local.md` says, and get the owner's yes before anything goes public.

## Videos

Use the **generate-video** skill's compose route: an animated HTML page with narration, rendered to mp4. Never film real screens, and never use a video model for these. Mocked-up screens are what keep private data out.

Two shapes: **one video per use case** (about 25 seconds each), or **one explainer per tool** (45 to 90 seconds) when a page or a site needs a single overview. Pass `--length` to scaffold.py.

1. Copy `references/video-brief-common.md` into the package as `VIDEO-BRIEF-COMMON.md`, and fill in the page's title, its audience, the look, the length and one voice for the whole series.
2. **Write the narration yourself**, with the exact lines and what's on screen for each, using invented data. The narration is where the facts are, so don't leave it to the video agent. What worked (see "Writing the narration" below):
   - open on the viewer's situation, as a question;
   - name the trade-off the tool resolves;
   - give every step its benefit;
   - keep vivid detail in the pictures;
   - show the flexible use as well as the default;
   - end on "So now you can…".
3. **Get the script checked before any video is made**, because a script is far cheaper to change than a video. Send each line list to the tool's owner (or the session that owns it) for a facts-only check. Share the scripts with the person on a page they can comment on and edit line by line. Treat their comments as seeds, not final wording. Fold every general lesson back into `VIDEO-BRIEF-COMMON.md`, so the next script starts from it.
4. Give each video to its own subagent with the shared brief path and its own brief, all working in separate folders. Tell each to make a `rebuild.sh`, so that a script edit later costs one command.
5. **One video first.** Get a reaction to it, then make the rest in the same look. After that, run them all at once if the person asks; on an 8-core machine eight at a time works, just slower.
6. When each one comes back, look at its poster and contact sheet yourself, for privacy and for whether it shows the point. Note anything the agent couldn't check, such as a word the speech check misheard. Nobody in the loop can hear the result, so ask the person to listen for distortion.
7. **Show the finished set together** on one review page, unless the person asks to see each as it lands.

Defaults the person chose the first time, kept as the template's defaults: no music, subtitles as a `.vtt` track in the player (not burned in), and the final render at `--loudness -18` (the -14 default made the limiter crunch loud syllables).

Cost: about 1 to 2 cents a video for narration without music (music adds 8 cents). Give each agent a cap, and total the usage log by tag at the end.

### Writing the narration

- Open with a question that names the viewer's problem in their terms ("Getting close to the context limit…?"), not a statement about the tool.
- Name the trade-off the tool resolves ("clearing keeps context lean, but drops what you were in the middle of").
- When a line shows a mechanism, say what it does for the viewer in the same line ("a subagent, so your conversation's context stays clear"). Leave out implementation details (ranking rules, file formats) unless they change what the viewer does.
- State outcomes plainly. Leave vivid specifics, such as a timestamp or a quoted comment, to the pictures.
- Show the flexible use alongside the default when a tool has both, and say what decides it (for example, which keys are set up).
- End on what the viewer can now do: "So now you can…". Don't end on requirements, which belong on the page, and don't overpromise.
- Check each tool's real behaviour with its owner. Common slips: claiming the tool does something by itself that needs setup (a hook, the user's own samples), and overstating uniformity ("the same shape" when only the format is shared).

## Checking for private details

Run this before anything leaves the machine, every time.

- Names of people, employers, clients and organisations; email addresses, account names and handles.
- Hostnames, IP addresses, private-network names and internal URLs. Describe the need generally instead, such as "a small home server".
- Home-folder paths, keys and tokens.
- Internal project details beyond a one-line generic description. A project the owner has already published may be named.
- Every video poster and contact sheet: no real calendars, inboxes, file lists or browser tabs.

Search the files with a pattern list of your own names, hosts and domains (`local.md` says where this machine's list is), then read the page once more as a stranger would.

## Writing the page

- Lead with the answer: what the tool is for, in two sentences.
- One heading per use case, each with a concrete example, then its video as a poster image linked to the mp4. Many markdown renderers drop raw `<video>` tags, and a linked poster works everywhere.
- Define each term where it first appears, in plain words. Keep the reading level around school year 8.
- When the page compares tools, say where each one fits, with the evidence, and don't sell.
