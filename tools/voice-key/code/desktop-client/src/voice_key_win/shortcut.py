"""Create or update the "Voice Key" desktop shortcut, with the app's icon.

Run on Windows from the project folder:

    .venv\\Scripts\\python -m voice_key_win.shortcut            # create/update
    .venv\\Scripts\\python -m voice_key_win.shortcut --dry-run  # show, change nothing

The shortcut starts run.vbs through wscript.exe, so no console window opens.
Its icon is voice-key.ico in the app's data folder, which the app rewrites
at every start; this command writes it too, so the icon shows straight away.
"""
import argparse
import os
import sys
from pathlib import Path

NAME = "Voice Key.lnk"


def spec(project_dir, icon_path, windir="C:\\Windows") -> dict:
    """What the shortcut should hold. Pure, so it can be tested off Windows."""
    project_dir = Path(project_dir)
    return {
        "target": str(Path(windir) / "System32" / "wscript.exe"),
        "arguments": f'"{project_dir / "run.vbs"}"',
        "working_dir": str(project_dir),
        "icon": f"{icon_path},0",
        "description": "Voice Key: dictation to the clipboard",
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="voice_key_win.shortcut")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the shortcut it would write, change nothing")
    args = parser.parse_args(argv)
    if sys.platform != "win32":
        print("shortcut makes a Windows desktop shortcut; run it on Windows.")
        return 1

    import win32com.client

    from . import config
    from .tray import write_app_icon

    shell = win32com.client.Dispatch("WScript.Shell")
    desktop = Path(shell.SpecialFolders("Desktop"))  # follows OneDrive redirection
    lnk_path = desktop / NAME
    icon_path = config.home() / "voice-key.ico"
    project_dir = Path(__file__).resolve().parents[2]
    want = spec(project_dir, icon_path, os.environ.get("WINDIR", "C:\\Windows"))

    print(f"{'Would write' if args.dry_run else 'Writing'} {lnk_path}")
    for key, value in want.items():
        print(f"  {key}: {value}")
    if args.dry_run:
        return 0

    write_app_icon(icon_path)
    lnk = shell.CreateShortcut(str(lnk_path))
    lnk.TargetPath = want["target"]
    lnk.Arguments = want["arguments"]
    lnk.WorkingDirectory = want["working_dir"]
    lnk.IconLocation = want["icon"]
    lnk.Description = want["description"]
    lnk.Save()
    print("Done. If the old blank icon still shows, refresh the desktop (F5).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
