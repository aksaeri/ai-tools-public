import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="flock is POSIX-only")


def _try_in_child(home) -> bool:
    code = textwrap.dedent(f"""
        import sys
        from pathlib import Path
        from voice_key_mac.instance import acquire_single_instance
        sys.exit(0 if acquire_single_instance(Path({str(home)!r})) else 3)
    """)
    return subprocess.run([sys.executable, "-c", code]).returncode == 0


def test_first_copy_gets_the_lock_and_a_second_does_not(tmp_path):
    from voice_key_mac import instance

    assert instance.acquire_single_instance(tmp_path)
    try:
        assert not _try_in_child(tmp_path), "a second copy must be refused while the first runs"
    finally:
        instance.release()
    assert _try_in_child(tmp_path), "once the first copy has gone, a new one may start"


def test_the_lock_file_is_made_in_a_home_that_does_not_exist_yet(tmp_path):
    from voice_key_mac import instance

    home = tmp_path / "Application Support" / "voice-key-mac"
    try:
        assert instance.acquire_single_instance(home)
        assert (home / "voice-key.lock").exists()
    finally:
        instance.release()
