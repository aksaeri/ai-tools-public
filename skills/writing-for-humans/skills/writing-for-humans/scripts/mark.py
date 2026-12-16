#!/usr/bin/env python3
"""Record that a piece has had its writing-for-humans pass.

Run it on the final text, after the scanner is clean and the level's steps are done:

  mark.py report.md --level standard --reader "Priya, office manager"
  mark.py - --level quick < message.txt          (text that isn't in a file)
  mark.py notes.md --exempt "his own words, pasted unchanged"

A check before sharing (if one is installed) looks for this record. It matches the text,
not the file name, so the same words sent to a Doc or an email still count. Edit the
text substantially afterwards and it needs marking again.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import passes  # noqa: E402
import scan  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="files to record, or - for stdin")
    ap.add_argument("--level", choices=["quick", "standard", "deep"])
    ap.add_argument("--exempt", metavar="REASON", help="not prose for a reader, or not ours to edit; say why")
    ap.add_argument("--reader", default="")
    ap.add_argument("--grade-target", type=int, default=10)
    a = ap.parse_args(argv)
    if bool(a.level) == bool(a.exempt):
        ap.error("give --level or --exempt REASON (one of them)")
    level = a.level or "exempt"
    for f in a.files:
        if f == "-":
            text, name, html = sys.stdin.read(), "stdin", False
        else:
            p = Path(f).expanduser()
            text, name, html = p.read_text(encoding="utf-8"), p.name, p.suffix.lower() in (".html", ".htm")
        e = passes.record(text, level, html=html, reader=a.reader, note=a.exempt or "",
                          files=[f if f == "-" else str(Path(f).expanduser().absolute())])
        if level == "exempt":
            print(f"Recorded {name} ({e['words']} words) as exempt: {a.exempt}")
            continue
        s = scan.summary(text, html=html, grade_target=a.grade_target)
        grade = f"{s['grade']:.1f}" if s["grade"] is not None else "n/a"
        over = ", ".join(s["over"]) or "nothing"
        print(f"Recorded a {level.capitalize()} pass for {name} ({e['words']} words). "
              f"Scanner: grade {grade} / {a.grade_target}; over budget: {over}.")
        if s["over"]:
            print("  The scanner still flags this text. Fix it and mark again if you change it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
