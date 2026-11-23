import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "mac" / "install.sh"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def test_the_installer_is_valid_bash():
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True)


@pytest.mark.skipif(sys.platform == "darwin", reason="a real Mac would take the real path")
def test_off_a_mac_it_refuses_a_real_run_and_dry_runs_every_step():
    real = subprocess.run(["bash", str(SCRIPT)], capture_output=True, text=True)
    assert real.returncode == 1 and "runs on macOS" in real.stderr

    dry = subprocess.run(["bash", str(SCRIPT), "--dry-run"], capture_output=True, text=True)
    assert dry.returncode == 0, dry.stderr
    out = dry.stdout
    for step in ("1/4", "2/4", "3/4", "4/4"):
        assert step in out
    assert "DRY: " in out and "codesign --force --sign -" in out
    assert "Voice Key.app" in out and "Login Items" in out
    assert not (Path.home() / "Applications" / "Voice Key.app").exists()


def test_unknown_options_are_refused():
    r = subprocess.run(["bash", str(SCRIPT), "--bogus"], capture_output=True, text=True)
    assert r.returncode == 2 and "usage" in r.stderr
