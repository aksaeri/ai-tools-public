"""Wrap a project's venv Python in a minimal macOS .app bundle.

Why: macOS asks for the microphone on behalf of the *app* that runs the
code. Started from Terminal, the permission goes to Terminal; started from
this bundle, macOS asks "Voice Key would like to access the microphone",
using the reason in Info.plist, and the app can go in Login Items. The
bundle holds no code of its own beyond a ~40-line C launcher, compiled here
with `cc`. The launcher cds into the project and starts the venv Python as
its *child*, then waits for it. macOS checks the microphone permission
against the responsible process; a launcher that exec'd Python would turn
that process into the Python binary, which has no microphone reason, so
the prompt could name Python or not appear at all. A child keeps it on the
bundle, the way Terminal's child processes are Terminal's. Without a C
compiler (Xcode Command Line Tools) it falls back to a bash script that
execs Python, and says so.

Standalone on purpose: standard library only (Pillow only for the default
Voice Key icon), so another desk (muesli) can copy this file and pass its own
name, id, module and Info.plist keys. It runs anywhere; only the codesign and
icon-conversion steps in mac/install.sh need a Mac.

    python -m voice_key_mac.bundle --dest ~/Applications [--dry-run]
"""
from __future__ import annotations

import argparse
import io
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NAME = "Voice Key"
BUNDLE_ID = "com.aksaeri.voicekey"
EXECUTABLE = "voice-key"
MODULE = "voice_key_mac"
MIC_REASON = ("Voice Key records your voice while you dictate, and sends the recording "
              "to your server to be transcribed. It uses the microphone only between "
              "the start and stop of a dictation.")
DEFAULT_ICON = object()   # sentinel: draw Voice Key's own icon


class BundleError(Exception):
    pass


def info_plist(name, bundle_id, executable, version, extra=None, icon=True) -> dict:
    info = {
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": bundle_id,
        "CFBundleExecutable": executable,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSMinimumSystemVersion": "13.0",
        "LSUIElement": True,             # menu bar only, no Dock icon
        "NSHighResolutionCapable": True,
        "NSMicrophoneUsageDescription": MIC_REASON,
    }
    if icon:
        info["CFBundleIconFile"] = executable   # install.sh makes <executable>.icns
    info.update(extra or {})
    return info


def launcher_script(repo: Path, python: Path, module: str) -> str:
    return (
        "#!/bin/bash\n"
        "# Starts the app from its project folder. Written by mac/install.sh:\n"
        "# run that again if the folder moves.\n"
        f"cd {shlex.quote(str(repo))} || exit 1\n"
        f"exec {shlex.quote(str(python))} -m {module} \"$@\"\n"
    )


def c_string(text: str) -> str:
    """A C string literal for [text] (paths may hold spaces and quotes)."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


LAUNCHER_C = r"""/* Launcher for a Python menu bar app: written by bundle.py, compiled by cc. */
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static const char *REPO = @REPO@;
static const char *PYTHON = @PYTHON@;
static const char *MODULE = @MODULE@;
static volatile pid_t child = 0;

static void forward(int sig) { if (child > 0) kill(child, sig); }

int main(int argc, char **argv) {
    if (chdir(REPO) != 0) { perror(REPO); return 1; }
    char **args = calloc((size_t)argc + 3, sizeof(char *));
    if (!args) return 1;
    args[0] = (char *)PYTHON; args[1] = "-m"; args[2] = (char *)MODULE;
    for (int i = 1; i < argc; i++) args[i + 2] = argv[i];
    signal(SIGTERM, forward); signal(SIGINT, forward); signal(SIGHUP, forward);
    pid_t pid;
    int rc = posix_spawn(&pid, PYTHON, NULL, NULL, args, environ);
    if (rc != 0) { fprintf(stderr, "%s: %s\n", PYTHON, strerror(rc)); return 1; }
    child = pid;
    int status;
    while (waitpid(pid, &status, 0) < 0) { if (errno != EINTR) return 1; }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 1;
}
"""


def launcher_c(repo: Path, python: Path, module: str) -> str:
    return (LAUNCHER_C.replace("@REPO@", c_string(str(repo)))
            .replace("@PYTHON@", c_string(str(python))).replace("@MODULE@", c_string(module)))


def _compile(source: str, out: Path, cc: str) -> str | None:
    """Compile [source] to [out]; None on success, else why not."""
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "launcher.c"
        src.write_text(source)
        try:
            r = subprocess.run([cc, "-O2", "-Wall", "-o", str(out), str(src)],
                               capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as err:
            return str(err)
    return None if r.returncode == 0 and out.exists() else (r.stderr.strip() or f"cc exited {r.returncode}")[:300]


def _voice_key_icon() -> bytes | None:
    try:
        from voice_key_win.tray import make_icon
    except Exception:
        return None
    buf = io.BytesIO()
    make_icon("idle", False, 512).save(buf, format="PNG")
    return buf.getvalue()


def build(dest_dir: Path, repo: Path, python: Path, version: str, *, name=NAME,
          bundle_id=BUNDLE_ID, executable=EXECUTABLE, module=MODULE, extra_plist=None,
          icon_png=DEFAULT_ICON, cc="cc", dry_run=False, say=print) -> Path:
    """Write <dest_dir>/<name>.app. Replaces an earlier build of the same
    bundle id; refuses to touch any other app of that name."""
    app = Path(dest_dir) / f"{name}.app"
    old = app / "Contents" / "Info.plist"
    if old.exists():
        try:
            old_id = plistlib.loads(old.read_bytes()).get("CFBundleIdentifier")
        except Exception:
            old_id = None
        if old_id != bundle_id:
            raise BundleError(f"{app} is not {name} ({old_id!r}); move it away first")
    elif app.exists():
        raise BundleError(f"{app} exists and is not {name}; move it away first")

    png = _voice_key_icon() if icon_png is DEFAULT_ICON else icon_png
    info = info_plist(name, bundle_id, executable, version, extra_plist, icon=png is not None)
    contents = app / "Contents"
    steps = [f"write {contents / 'Info.plist'}",
             f"compile {contents / 'MacOS' / executable} with {cc or 'no compiler'}: "
             f"cd {repo}; run {python} -m {module} as its child"]
    if png is not None:
        steps.append(f"write {contents / 'Resources' / (executable + '.png')}")
    if dry_run:
        say(f"DRY: build {app}" + (" (replacing the earlier build)" if old.exists() else ""))
        for s in steps:
            say(f"DRY: {s}")
        return app

    if app.exists():
        shutil.rmtree(app)
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    exe = contents / "MacOS" / executable
    compiler = shutil.which(cc) if cc else None
    why = _compile(launcher_c(repo, python, module), exe, compiler) if compiler else "no C compiler found"
    if why is None:
        exe.chmod(0o755)
    else:
        exe.write_text(launcher_script(repo, python, module))
        exe.chmod(0o755)
        say(f"warning: couldn't compile the launcher ({why}), so the app uses a shell script. "
            "macOS may then ask for the microphone under Python's name, or not at all. "
            "Install the Xcode Command Line Tools (xcode-select --install) and run the installer again.")
    if png is not None:
        (contents / "Resources").mkdir()
        (contents / "Resources" / f"{executable}.png").write_bytes(png)
    say(f"built {app}")
    return app


def _version() -> str:
    try:
        from importlib.metadata import version
        return version("voice-key-win")
    except Exception:
        return "0.0.0"


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Build Voice Key.app around this project's venv Python.")
    p.add_argument("--dest", default=str(Path.home() / "Applications"))
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args(argv)
    repo = Path(__file__).resolve().parents[2]      # src/voice_key_mac/bundle.py -> repo root
    python = Path(sys.executable)
    try:
        build(Path(a.dest).expanduser(), repo, python, _version(), dry_run=a.dry_run)
    except BundleError as err:
        print(f"bundle: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
