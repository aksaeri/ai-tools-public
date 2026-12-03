import json
import os
import logging
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from voice_key_mac import local
from voice_key_win.client import TranscribeError

LOG = logging.getLogger("test")
# The speech service's checkout, to compare the exported prompt with the
# service's own: set VOICE_NOTES_DIR to run that test (skipped otherwise).
VOICE_NOTES = Path(os.environ.get("VOICE_NOTES_DIR", "/nonexistent"))


def test_short_and_long_prompts_wrap_the_transcript_once():
    short = local.build_prompt("hello there")
    assert short.count("hello there") == 1 and "@@TRANSCRIPT@@" not in short
    long_text = " ".join(["word"] * 200)
    assert local.build_prompt(long_text) != local.build_prompt("word word")
    assert "<cleaned>" in short, "asks for the service's answer format"


@pytest.mark.skipif(not (shutil.which("node") and (VOICE_NOTES / "prompts.js").exists()),
                    reason="needs the speech service's prompts.js")
@pytest.mark.parametrize("text", ["um so this is a short note", " ".join(["and then we talked"] * 60)])
def test_prompt_is_exactly_the_services(text):
    js = ('import("./prompts.js").then(m => process.stdout.write('
          'm.buildCleanupPrompt(require("fs").readFileSync(0, "utf8"), false, m.loadTerms("terms.txt"))))')
    want = subprocess.run(["node", "-e", js], input=text, capture_output=True, text=True,
                          cwd=VOICE_NOTES, check=True).stdout
    assert local.build_prompt(text) == want


def test_extract_reads_tags_unclosed_tags_bare_replies_and_drops_thinking():
    assert local.extract("<cleaned>\nHi there.\n</cleaned>") == "Hi there."
    assert local.extract("<cleaned>Hi there.") == "Hi there."
    assert local.extract("Hi there.") == "Hi there."
    assert local.extract("<think>hmm</think><cleaned>Hi.</cleaned>") == "Hi."


def test_judge_keeps_a_tidy_cleanup_and_refuses_a_rewrite_or_truncation():
    raw = " ".join(f"w{i}" for i in range(50))
    assert local.judge(raw, raw + ".") == (raw + ".", None)
    assert local.judge(raw, "w1 w2")[1] == "cleanup dropped words"
    rewritten = " ".join(f"x{i}" for i in range(50))
    assert local.judge(raw, rewritten)[1] == "cleanup rewrote too much"
    assert local.judge("hi", "")[1] == "cleanup gave no answer"


def engine(asr="um hello there", reply="<cleaned>Hello there.</cleaned>", fail_load=False):
    def asr_load():
        if fail_load:
            raise RuntimeError("no network")
        return lambda path: asr
    return local.LocalEngine(LOG, asr_load=asr_load, llm_load=lambda: (lambda prompt: reply))


def test_engine_transcribes_and_cleans_on_its_worker():
    e = engine()
    r = e.transcribe("ignored", b"fLaC....", "mac", timeout=5)
    assert (r.raw, r.cleaned, r.cleanup_warning) == ("um hello there", "Hello there.", None)
    assert r.id.startswith("local-") and e.state == "ready"


def test_engine_pastes_raw_with_a_warning_when_the_cleanup_is_unusable():
    r = engine(asr="one two three four five", reply="<cleaned>one</cleaned>").transcribe("", b"x", "mac")
    assert r.cleaned == "one two three four five" and r.cleanup_warning == "cleanup dropped words"


def test_a_failed_model_load_is_a_transcribe_error_not_a_hang():
    e = engine(fail_load=True)
    done = threading.Event()
    e.start(on_ready=lambda state, err: done.set())
    assert done.wait(5) and e.state == "failed"
    with pytest.raises(TranscribeError, match="failed to load"):
        e.transcribe("", b"x", "mac")


def test_stop_unloads_and_a_later_dictation_loads_again():
    e = engine()
    e.transcribe("", b"x", "mac")
    e.stop()
    assert e.transcribe("", b"x", "mac").cleaned == "Hello there."


def test_the_cleanup_prompt_export_is_current():
    d = json.loads((Path(local.__file__).with_name("cleanup_prompt.json")).read_text())
    assert d["slot"] in d["short"] and d["slot"] in d["long"] and d["long_words"] == 150


def test_homebrew_is_added_to_a_login_items_path():
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
    added = local.ensure_tool_path(env, exists=lambda d: d == "/opt/homebrew/bin")
    assert added == ["/opt/homebrew/bin"]
    assert env["PATH"] == "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    assert local.ensure_tool_path(env, exists=lambda d: True) == ["/usr/local/bin"], "only what's missing"
    assert local.ensure_tool_path(env, exists=lambda d: True) == [], "idempotent"


def test_a_missing_ffmpeg_says_how_to_fix_it(monkeypatch):
    monkeypatch.setenv("PATH", "/nonexistent")
    assert "brew install ffmpeg" in local.ffmpeg_missing()
