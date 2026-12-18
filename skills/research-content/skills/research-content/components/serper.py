#!/usr/bin/env python3
"""Google web, news, Scholar and places results through Serper (serper.dev). Needs a key.

Usage:
  serper.py "QUERY" [-n 10] [--site example.com] [--gl id] [--hl id]
  serper.py "QUERY" --news | --scholar | --places

--site limits the search to one site. --gl is the country and --hl the language,
which is how you get the results a local searcher would see (eg --gl id --hl id
for Indonesia). Each page of ten results is one search (one Serper credit); -n
above 10 pages through. --dry-run prints the requests and spends nothing.

Prints a JSON array. Web and news rows are {title, url, snippet, date, source};
Scholar rows add year, cited_by and pdf; places rows are {title, address, rating,
reviews, category, website}. Fields a result lacks are left out.

Reads SERPER_API_KEY from the environment or ~/.claude/.env. Without one it exits
3 and says so; treat that as "this source is unavailable". Stops at 100 searches
per run (RESEARCH_MAX_CALLS can lower that) and keeps what it has. Other errors
exit 1 with the reason on stderr.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

KINDS = {"web": ("/search", "organic"), "news": ("/news", "news"),
         "scholar": ("/scholar", "organic"), "places": ("/places", "places")}
PAGE = 10
MAX_CALLS = 100               # searches per command; RESEARCH_MAX_CALLS can lower it, never raise it


class Fail(Exception):
    pass


def env_value(name: str) -> str:
    if name in os.environ:
        return os.environ[name]
    try:
        for line in (Path.home() / ".claude" / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"\'')
    except OSError:
        pass
    return ""


def cap_from_env() -> int:
    raw = os.environ.get("RESEARCH_MAX_CALLS", "")
    try:
        cap = int(raw) if raw else MAX_CALLS
    except ValueError:
        cap = MAX_CALLS
    if cap > MAX_CALLS:
        print(f"serper: the call cap is {MAX_CALLS} at most; using {MAX_CALLS}", file=sys.stderr)
    return max(1, min(cap, MAX_CALLS))


def base() -> str:
    return os.environ.get("SERPER_BASE", "https://google.serper.dev")


def request(path: str, key: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base() + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"X-API-KEY": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode(errors="replace")
        if "credit" in detail.lower():
            raise Fail(f"Serper: out of credit (HTTP {e.code}). Top up at serper.dev.")
        if e.code in (401, 403):
            raise Fail(f"Serper rejected the key (HTTP {e.code}). Check SERPER_API_KEY.")
        raise Fail(f"Serper returned HTTP {e.code} for {path}: {detail}")
    except urllib.error.URLError as e:
        raise Fail(f"could not reach Serper: {e.reason}")


def account(key: str) -> dict:
    """Credit left on the key. Free."""
    d = request("/account", key)
    return {"balance": d.get("balance"), "rate_limit": d.get("rateLimit")}


def row(kind: str, r: dict) -> dict:
    if kind == "places":
        out = {"title": r.get("title"), "address": r.get("address"), "rating": r.get("rating"),
               "reviews": r.get("ratingCount"), "category": r.get("category"), "website": r.get("website")}
    else:
        out = {"title": r.get("title"), "url": r.get("link"), "snippet": r.get("snippet"), "date": r.get("date"),
               "source": r.get("publicationInfo") or r.get("source"), "year": r.get("year"),
               "cited_by": r.get("citedBy"), "pdf": r.get("pdfUrl")}
    return {k: v for k, v in out.items() if v is not None}


def body_for(a, page: int) -> dict:
    q = f"site:{a.site} {a.query}" if a.site else a.query
    b = {"q": q, "num": PAGE, "page": page, "gl": a.gl, "hl": a.hl}
    return {k: v for k, v in b.items() if v is not None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("query")
    kind = ap.add_mutually_exclusive_group()
    kind.add_argument("--news", dest="kind", action="store_const", const="news")
    kind.add_argument("--scholar", dest="kind", action="store_const", const="scholar")
    kind.add_argument("--places", dest="kind", action="store_const", const="places")
    ap.add_argument("-n", type=int, default=10, help="results wanted (ten per search)")
    ap.add_argument("--site", help="only this site, eg example.com or linkedin.com/in")
    ap.add_argument("--gl", help="country code")
    ap.add_argument("--hl", help="language code")
    ap.add_argument("--dry-run", action="store_true", help="print the requests, spend nothing")
    a = ap.parse_args(argv)
    kind = a.kind or "web"
    path, field = KINDS[kind]
    pages = max(1, -(-a.n // PAGE))
    cap = cap_from_env()

    try:
        sys.stdout.reconfigure(encoding="utf-8")      # Windows consoles default to a code page
    except AttributeError:
        pass
    if a.dry_run:
        print(json.dumps({"first_requests": [{"path": path, "body": body_for(a, 1)}],
                          "most_paid_calls": min(pages, cap)}, ensure_ascii=False, indent=1))
        return 0
    key = env_value("SERPER_API_KEY")
    if not key:
        print("Serper unavailable: no SERPER_API_KEY in the environment or ~/.claude/.env", file=sys.stderr)
        return 3

    rows, calls, capped = [], 0, False
    try:
        for page in range(1, pages + 1):
            if calls >= cap:
                capped = True
                break
            got = request(path, key, body_for(a, page)).get(field) or []
            calls += 1
            rows += [row(kind, r) for r in got]
            if not got:                     # Google often returns nine on a full page; stop only when empty
                break
    except Fail as e:
        print(e, file=sys.stderr)
        if calls:
            print(f"serper: {calls} searches before the error", file=sys.stderr)
        return 1
    print(json.dumps(rows[:a.n], ensure_ascii=False, indent=1))
    print(f"serper: {calls} search{'es' if calls != 1 else ''} ({calls} credit{'s' if calls != 1 else ''})", file=sys.stderr)
    if capped:
        print(f"serper: stopped at the {cap}-call cap; results are partial", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
