---
name: research
description: Search Google, Twitter, Reddit, LinkedIn, TikTok, Instagram, OpenAlex papers and YouTube from one command, with keys loaded for you and a cap of 100 calls or US$0.50 per request.
---

# research

If `local.md` exists next to this file, read it first; where it differs, it wins.

Run `research COMMAND [args]`. If `research` isn't on the PATH, run
`python3 ${CLAUDE_SKILL_DIR}/components/research_cli.py COMMAND [args]` instead
(`python` on Windows). The scripts load their own keys from the environment or
`~/.claude/.env`: never open that file or go looking for keys. Output is JSON on
stdout; cost goes to stderr.

| Command | Gives | Cost |
|---|---|---|
| `research google "query" [-n 10] [--site example.com] [--gl id --hl id]` | Google results | 1 Serper credit per 10 |
| `research google "query" --news` · `--scholar` · `--places` | news; papers with citation counts and PDFs; places | same |
| `research twitter-search "query" --group NAME [--since 2026-12-01]` | Twitter's own search over a group of accounts (`--from a,b` for handles) | US$0.003 a page; US$0.02 if it falls back |
| `research twitter-scan "query" --group NAME --since DATE` | each account's recent posts, matching what they quote too | US$0.001 per 20 posts per account |
| `research twitter-posts HANDLE -n 50` · `research twitter-thread URL` | an account's latest posts; a post and its replies | US$0.001 a call |
| `research reddit "query" [--subreddit NAME] [--comments]` · `research reddit-thread URL` | posts or comments; a whole thread | US$0.001 a call |
| `research linkedin-find "Jane Doe Anthropic"` | LinkedIn profile and company page URLs (Google) | 1 Serper credit |
| `research linkedin-profile URL` | jobs with dates, education, recent posts | US$0.008 |
| `research linkedin-posts URL [--type comments]` · `research linkedin-comments POST_URL [--page 2]` | 20 latest posts in full; ten comments a page (page until empty) | US$0.05 |
| `research linkedin-company URL` | industry, size, followers, about | US$0.008 |
| `research tiktok "query" [--sort likes] [--within week] [--region AU]` | TikTok videos with plays, likes, comments, saves | US$0.001 per ~10 |
| `research instagram "query"` | Instagram reels with plays, likes, comments; `paid_partnership` when labelled (also read captions for discount codes) | US$0.002 per ~24 |
| `research papers "plain question" [--from-year 2020] [--keyword]` · `research cites W123` · `research refs W123` | OpenAlex works; what cites one; what it cites | free |
| `research youtube "query"` · `research transcript URL [--lang id]` | videos; a transcript in the video's language | free |
| `research groups` · `research balance` | the Twitter account groups; TikHub and Serper credit | free |

`research COMMAND -h` shows a command's own options. `--dry-run` shows what would be
sent and spends nothing. Prices are TikHub's and Serper's as of December 2026.

## Setup

- `TIKHUB_API_KEY` (tikhub.io, paid) for Twitter, Reddit, LinkedIn, TikTok and Instagram reads.
- `SERPER_API_KEY` (serper.dev) for Google and `linkedin-find`.
- Optional: `OPENALEX_API_KEY` for more paper searches a day; `GROQ_API_KEY` and the
  transcribe skill to transcribe videos that have no captions; `yt-dlp` for YouTube.
- `x_accounts.json` holds the Twitter account groups that `--group` names. Replace the
  example group with accounts you trust.

## Limits

Each command stops at 100 paid calls or US$0.50, whichever comes first, and keeps
what it found; stderr says it stopped. `--max-calls N` and `--max-usd X` lower the
caps; they can't raise them. Check `research balance` before a long run.

## When something fails

- **Exit 3:** a key is missing. Tell the user which one; don't look for it.
- **"TikHub busy":** it retries for about 2½ minutes on its own. If Twitter search
  still fails, `twitter-scan` reads timelines by another route.
- **A LinkedIn or Twitter read fails or is thin:** open the URL in a browser you can
  drive, if the user has one set up for you, and ask them to log in where a site
  needs it. Keep logged-in LinkedIn browsing to a few pages per request: LinkedIn
  restricts automated use of accounts.
- **Reddit** has no browser fallback: it blocks real browsers too.
- **"Nothing parsed" or "didn't have the shape we expected":** TikHub's docs and its
  real responses don't always match. Read the raw response file named on stderr
  (JSON) and work from it, then tell the user the parser needs fixing.

TikHub logs queries and keeps responses for a day: keep confidential topics off it.
