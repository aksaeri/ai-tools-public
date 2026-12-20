#!/usr/bin/env python3
"""research: one command for Google, Twitter, Reddit, LinkedIn, papers and YouTube.

Usage: research COMMAND [args] [--dry-run] [--max-calls N]

Google (Serper, 1 credit a search)
  google "QUERY" [--news|--scholar|--places] [-n 10] [--site example.com] [--gl id] [--hl id]
Twitter (TikHub: search US$0.003 a page, US$0.02 on its fallback; other reads US$0.001)
  twitter-search "QUERY" --group NAME | --from a,b [--since YYYY-MM-DD]   Twitter's own search
  twitter-scan "QUERY" --group NAME [--since YYYY-MM-DD]   reads recent posts, matches quoted posts too
  twitter-posts HANDLE [-n 50]                              one account's latest posts
  twitter-thread URL                                        a post and its replies
Reddit (TikHub)
  reddit "QUERY" [--subreddit NAME] [--comments]            posts, or comments
  reddit-thread URL                                         a post and all its comments
LinkedIn (find with Serper, read with TikHub; no people search exists)
  linkedin-find "Jane Doe Anthropic"                        profile and company page URLs (1 Serper credit)
  linkedin-profile URL                                      jobs with dates, education, recent posts (US$0.008)
  linkedin-posts URL [--type posts|comments|reactions]      their 20 latest posts in full (US$0.05)
  linkedin-comments POST_URL [--page 1]                     comments on a post (US$0.05)
  linkedin-company URL                                      industry, size, followers, about (US$0.008)
  If a LinkedIn read fails or is thin, open the URL in a browser instead
  (the skill page says which, under "When something fails").
TikTok and Instagram (TikHub)
  tiktok "QUERY" [-n 20] [--sort likes] [--within week|month|...] [--region AU]   videos (US$0.001 a page)
  instagram "QUERY" [-n 24]                                 reels, flags paid partnerships (US$0.002 a page)
Papers (OpenAlex, free)
  papers "QUERY" [-n 10] [--from-year 2018] [--keyword]     search by meaning, or exact words
  cites WORK_ID · refs WORK_ID                              what cites a work; what it cites
YouTube (free)
  youtube "QUERY" [-n 10] · transcript URL [--lang en]
Other (free)
  groups                                                    the Twitter account groups
  balance                                                   TikHub and Serper credit left

Every command prints JSON on stdout and its cost on stderr. --dry-run shows what
would be sent and spends nothing. A paid command stops at 100 calls and keeps what
it has; --max-calls N lowers that. TikHub commands also stop at US$0.50
(--max-usd lowers it). Exit 3 means a key is missing: say so, and don't
go looking for keys. `research COMMAND -h` shows a command's own options.
"""
import contextlib
import io
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))      # works through the ~/.local/bin link

MAX_CALLS = 100
MAX_USD = 0.50
PAID = {
    "google": ("serper", []),
    "twitter-search": ("tikhub", ["x-search"]), "twitter-scan": ("tikhub", ["x-scan"]),
    "twitter-posts": ("tikhub", ["x-posts"]), "twitter-thread": ("tikhub", ["x-thread"]),
    "reddit": ("tikhub", ["reddit-search"]), "reddit-thread": ("tikhub", ["reddit-thread"]),
    "linkedin-profile": ("tikhub", ["li-profile"]), "linkedin-posts": ("tikhub", ["li-posts"]),
    "linkedin-comments": ("tikhub", ["li-comments"]), "linkedin-company": ("tikhub", ["li-company"]),
    "tiktok": ("tikhub", ["tt-search"]), "instagram": ("tikhub", ["ig-search"]),
}
FREE = {
    "papers": ("openalex", ["search"]), "cites": ("openalex", ["cites"]), "refs": ("openalex", ["refs"]),
    "youtube": ("youtube_search", []), "transcript": ("youtube_transcript", []),
}
OWN = ("groups", "balance", "linkedin-find")
LINKEDIN_SITES = "(site:linkedin.com/in OR site:linkedin.com/company)"


def take_flag(argv, flag):
    """Remove `flag N` (or `flag=N`) from anywhere in argv; return (argv, N or None)."""
    out, n, i = [], None, 0
    while i < len(argv):
        if argv[i] == flag and i + 1 < len(argv):
            n, i = argv[i + 1], i + 2
        elif argv[i].startswith(flag + "="):
            n, i = argv[i].split("=", 1)[1], i + 1
        else:
            out.append(argv[i])
            i += 1
    return out, n


def set_cap(n, flag, var, most, kind):
    if n is None:
        return
    try:
        cap = kind(n)
    except ValueError:
        print(f"research: {flag} takes a number, not {n!r}", file=sys.stderr)
        raise SystemExit(2)
    if cap > most:
        print(f"research: the {flag[2:].replace('-', ' ')} cap is {most} at most; using {most}", file=sys.stderr)
    os.environ[var] = str(max(kind(0) if kind is float else 1, min(cap, most)))


def groups():
    import tikhub
    data = json.loads(tikhub.ACCOUNTS.read_text(encoding="utf-8")).get("groups", {})
    return {name: {"about": g.get("about"), "accounts": g.get("accounts", [])} for name, g in data.items()}


def balance():
    import serper
    import tikhub
    out = {}
    if tikhub.env_value("TIKHUB_API_KEY"):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = tikhub.main(["balance"])
        out["tikhub"] = json.loads(buf.getvalue()) if code == 0 else {"error": "TikHub balance failed; see stderr"}
    else:
        out["tikhub"] = {"unavailable": "no TIKHUB_API_KEY"}
    key = serper.env_value("SERPER_API_KEY")
    if key:
        try:
            out["serper"] = serper.account(key)
        except serper.Fail as e:
            out["serper"] = {"error": str(e)}
    else:
        out["serper"] = {"unavailable": "no SERPER_API_KEY"}
    return out


def linkedin_find(rest):
    import serper
    if not rest or rest[0].startswith("-"):
        print('research: linkedin-find takes a name or query, eg "Jane Doe Anthropic"', file=sys.stderr)
        return 2
    args = [f"{LINKEDIN_SITES} {rest[0]}", *rest[1:]]
    if "--dry-run" in rest:
        return serper.main(args)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = serper.main(args)
    if code != 0:
        return code
    rows = [r for r in json.loads(buf.getvalue()) if "linkedin.com/" in (r.get("url") or "")]
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


def main(argv=None) -> int:
    argv, n = take_flag(list(sys.argv[1:] if argv is None else argv), "--max-calls")
    argv, usd = take_flag(argv, "--max-usd")
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    known = list(PAID) + list(FREE) + list(OWN)
    if cmd not in known:
        print(f"research: no command {cmd!r}. Commands: {', '.join(known)}", file=sys.stderr)
        return 2
    set_cap(n, "--max-calls", "RESEARCH_MAX_CALLS", MAX_CALLS, int)
    set_cap(usd, "--max-usd", "RESEARCH_MAX_USD", MAX_USD, float)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    if cmd == "linkedin-find":
        return linkedin_find(rest)
    if cmd in OWN:
        if "--dry-run" in rest:
            print(json.dumps({"dry_run": True, "cost": "free", "runs": [cmd]}))
            return 0
        print(json.dumps(groups() if cmd == "groups" else balance(), ensure_ascii=False, indent=1))
        return 0
    module, prefix = PAID.get(cmd) or FREE[cmd]
    if cmd in FREE and "--dry-run" in rest:
        print(json.dumps({"dry_run": True, "cost": "free", "runs": [module, *prefix, *[x for x in rest if x != "--dry-run"]]},
                         ensure_ascii=False))
        return 0
    mod = __import__(module)
    return mod.main([*prefix, *rest])


if __name__ == "__main__":
    raise SystemExit(main())
