# research: a brief for rebuilding it

This describes a Claude Code skill that gives Claude one command for searching sources that ordinary web search handles badly. It describes behaviour and decisions, so you can rebuild it for your own setup. The original is a SKILL.md, a list of Twitter account groups, and a handful of small Python scripts, one per source, behind a single command.

## The problem

When a session needs one source, such as Google results, a Reddit thread or what a set of Twitter accounts said this week, Claude tends to write a fresh wrapper for that API on the spot and then go looking for a key. Each session does this again, each wrapper is slightly different, and nothing stops a loop from running up a bill.

## What it does

`research COMMAND [args]` covers every source, and prints JSON on stdout and the cost on stderr.

| Source | How | Cost |
|---|---|---|
| Google web, news, Scholar and places | Serper | one credit per ten results |
| Twitter search, an account's posts, a thread | TikHub | US$0.001 to US$0.02 a call |
| Reddit posts, comments and threads | TikHub | US$0.001 a call |
| TikTok videos and Instagram reels, with plays and likes | TikHub | US$0.001 to US$0.002 a page |
| LinkedIn profiles, company pages, posts and comments | found through Google, read through TikHub | US$0.008 to US$0.05 a call |
| Papers, and what cites them | OpenAlex | free |
| YouTube search and transcripts | yt-dlp | free |

Twitter search runs over a group of accounts you choose (`--group`), not all of Twitter. The groups live in `x_accounts.json`.

## Decisions worth keeping

1. **One command, one format.** Every source returns JSON (the fields differ by source), so Claude learns one pattern, and a scouting skill such as research-content can call it without knowing the APIs.
2. **The scripts load their own keys.** Claude is told never to open the key file or go looking for keys. A missing key exits with code 3, and Claude names the missing key to the user.
3. **A hard cap per command.** Each command stops at 100 paid calls or US$0.50, whichever comes first, and keeps what it found. Flags can lower the caps, never raise them.
4. **A dry run everywhere.** `--dry-run` shows what would be sent and spends nothing.
5. **Retry the busy source, then switch.** TikHub sometimes answers "busy". The script retries for about two and a half minutes, then Claude can read the same accounts' timelines by another route.
6. **Keep confidential topics off it.** TikHub logs queries and keeps responses for a day.

## Rebuilding it

- Start with the sources you use most, each as a small script that prints JSON and exits 3 without its key.
- Put them behind one command with the cap and the dry run built in.
- Write the SKILL.md last: the command table, the costs, and what to do when a source fails.

## Reference code

The published skill is the reference implementation: [research on GitHub](https://github.com/aksaeri/ai-tools-public/tree/main/skills/research/skills/research). Start from it and change what your setup needs. Where to look:

- `SKILL.md`: the command table, the setup, the limits and the failure cases.
- `components/research_cli.py`: the single command, the caps and the dry run.
- `components/serper.py`, `components/tikhub.py`, `components/openalex.py`, `components/youtube_search.py`, `components/youtube_transcript.py`: one client per source.
- `x_accounts.json`: the Twitter account groups.
