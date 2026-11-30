import json
import os
import shutil

import numpy as np
import soundfile as sf

from muesli_win.chunker import TrackChunker, recover_parts


def blk(n, v=1000):
    return np.full(n, v, dtype=np.int16)


def lines(p):
    return [json.loads(l) for l in p.read_text().splitlines()]


def test_cuts_at_chunk_length_on_callback_boundary(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=1.0)
    for i in range(25):                     # 25 x 800 frames at 8000 Hz = 2.5 s
        c.write(blk(800), t=10.0 + i * 0.1, rate=8000)
    c.close()
    assert c.count == 3
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "0000.flac", "0000.jsonl", "0001.flac", "0001.jsonl", "0002.flac", "0002.jsonl"]
    for n, frames in (("0000", 8000), ("0001", 8000), ("0002", 4000)):
        info = sf.info(tmp_path / f"{n}.flac")
        assert info.frames == frames and info.samplerate == 8000 and info.channels == 1
        assert info.subtype == "PCM_16"
        assert sum(l["frames"] for l in lines(tmp_path / f"{n}.jsonl")) == frames


def test_log_lines_keep_callback_times(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    c.write(blk(480), t=1.5, rate=48000)
    c.write(blk(480), t=1.51, rate=48000)
    c.close()
    assert lines(tmp_path / "0000.jsonl") == [{"t": 1.5, "frames": 480}, {"t": 1.51, "frames": 480}]


def test_open_chunk_is_part_files_only(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["0000.jsonl.part", "0000.pcm.part", "0000.rate.part"]
    c.close()


def test_rate_change_starts_new_chunk(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    c.write(blk(441), t=1.01, rate=44100)
    c.close()
    assert sf.info(tmp_path / "0000.flac").samplerate == 48000
    assert sf.info(tmp_path / "0001.flac").samplerate == 44100


def test_cut_on_device_reopen_starts_new_chunk_even_at_same_rate(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    c.cut()
    c.write(blk(480), t=1.2, rate=48000)
    c.close()
    assert c.count == 2


def test_no_frames_no_files(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    c.cut()
    c.close()
    assert list(tmp_path.iterdir()) == [] and c.count == 0


def test_audio_round_trips(tmp_path):
    c = TrackChunker(tmp_path, chunk_seconds=60)
    x = (np.sin(np.arange(4800) / 10) * 8000).astype(np.int16)
    c.write(x, t=0.1, rate=48000)
    c.close()
    y, _ = sf.read(tmp_path / "0000.flac", dtype="int16")
    assert np.array_equal(x, y)


def killed(tmp_path, chunker_dir, name="killed"):
    """What a process kill leaves on disk: a copy of the folder taken while the
    chunker still holds its files open (only flushed bytes are in it)."""
    dest = tmp_path / name
    shutil.copytree(chunker_dir, dest)
    return dest


def test_open_chunk_survives_a_kill(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    x = (np.sin(np.arange(4800) / 10) * 8000).astype(np.int16)
    for i in range(10):
        c.write(x[i * 480:(i + 1) * 480], t=1.0 + i * 0.01, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    assert recover_parts(d) == ["0000"]
    assert sorted(p.name for p in d.iterdir()) == ["0000.flac", "0000.jsonl"]
    info = sf.info(d / "0000.flac")
    assert info.samplerate == 48000 and info.frames == 4800 and info.subtype == "PCM_16"
    assert sum(l["frames"] for l in lines(d / "0000.jsonl")) == 4800
    y, _ = sf.read(d / "0000.flac", dtype="int16")
    assert np.array_equal(x, y)
    c.close()


def test_kill_after_a_cut_recovers_the_next_number(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=0.1)
    for i in range(15):                      # 1200 frames: one 800-frame chunk, then 400 open
        c.write(blk(80), t=i * 0.01, rate=8000)
    d = killed(tmp_path, tmp_path / "live")
    assert recover_parts(d) == ["0001"]
    assert sorted(p.name for p in d.iterdir()) == ["0000.flac", "0000.jsonl", "0001.flac", "0001.jsonl"]
    assert sf.info(d / "0001.flac").frames == 400
    c.close()


def test_recovery_drops_a_partial_last_callback(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    for i in range(3):
        c.write(blk(480), t=1.0 + i * 0.01, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    pcm = d / "0000.pcm.part"
    pcm.write_bytes(pcm.read_bytes()[:-301])          # the kill landed mid-write of the third callback
    with open(d / "0000.jsonl.part", "a") as f:
        f.write('{"t": 1.03, "fra')                    # and of a log line
    recover_parts(d)
    assert sf.info(d / "0000.flac").frames == 960
    assert lines(d / "0000.jsonl") == [{"t": 1.0, "frames": 480}, {"t": 1.01, "frames": 480}]
    c.close()


def test_recovery_trims_audio_the_log_never_described(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    c.write(blk(480), t=1.01, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    lg = d / "0000.jsonl.part"
    lg.write_text(lg.read_text().splitlines(keepends=True)[0])   # killed between the audio and its log line
    recover_parts(d)
    assert sf.info(d / "0000.flac").frames == 480
    assert lines(d / "0000.jsonl") == [{"t": 1.0, "frames": 480}]
    c.close()


def test_part_with_no_usable_frames_is_removed(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    (d / "0000.pcm.part").write_bytes(b"\x01")
    assert recover_parts(d) == []
    assert list(d.iterdir()) == []
    c.close()


def test_unrecoverable_leftovers_are_removed(tmp_path):
    (tmp_path / "0001.flac.part").write_bytes(b"half")       # the old chunker's open chunk
    (tmp_path / "0001.jsonl.part").write_text('{"t": 1, "frames": 480}\n')
    assert recover_parts(tmp_path) == []
    assert list(tmp_path.iterdir()) == []


def test_recovery_is_idempotent(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    for i in range(4):
        c.write(blk(480, v=i), t=1.0 + i * 0.01, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    recover_parts(d)
    first = {p.name: p.read_bytes() for p in d.iterdir()}
    assert recover_parts(d) == []
    assert {p.name: p.read_bytes() for p in d.iterdir()} == first
    c.close()


def test_recovery_finishes_a_close_cut_short_after_the_log_rename(tmp_path):
    c = TrackChunker(tmp_path / "live", chunk_seconds=60)
    c.write(blk(480), t=1.0, rate=48000)
    d = killed(tmp_path, tmp_path / "live")
    os.replace(d / "0000.jsonl.part", d / "0000.jsonl")     # the close got this far
    assert recover_parts(d) == ["0000"]
    assert sorted(p.name for p in d.iterdir()) == ["0000.flac", "0000.jsonl"]
    assert sf.info(d / "0000.flac").frames == 480
    c.close()
