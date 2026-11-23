from voice_key_win.queuestore import RetryQueue

def test_add_persists_audio_and_meta(tmp_path):
    q = RetryQueue(tmp_path)
    e = q.add(b"FLACDATA", "voice-key-win: Yeti")
    assert e.audio_path.read_bytes() == b"FLACDATA"
    assert e.meta["device_label"] == "voice-key-win: Yeti"
    assert e.meta["attempts"] == 0
    assert q.count() == 1

def test_pending_oldest_first_and_survives_restart(tmp_path):
    q = RetryQueue(tmp_path)
    a = q.add(b"a", "l"); b = q.add(b"b", "l")
    ids = [e.id for e in RetryQueue(tmp_path).pending()]
    assert ids == [a.id, b.id]

def test_mark_failure_retryable_bumps_attempts(tmp_path):
    q = RetryQueue(tmp_path, max_attempts=2)
    e = q.add(b"a", "l")
    q.mark_failure(e, "http 500", retryable=True)
    assert q.pending()[0].meta["attempts"] == 1
    q.mark_failure(q.pending()[0], "http 500", retryable=True)
    assert q.pending() == []          # gave up
    assert q.count() == 1             # but audio still there
    assert len(q.all_retryable()) == 1  # manual retry still offered

def test_mark_failure_not_retryable_moves_to_failed(tmp_path):
    q = RetryQueue(tmp_path)
    e = q.add(b"a", "l")
    q.mark_failure(e, "http 400: empty body", retryable=False)
    assert q.pending() == [] and q.count() == 0
    assert (tmp_path / "failed" / f"{e.id}.flac").exists()
    assert (tmp_path / "failed" / f"{e.id}.json").exists()

def test_resolve_deletes(tmp_path):
    q = RetryQueue(tmp_path)
    e = q.add(b"a", "l")
    q.resolve(e)
    assert q.count() == 0 and not e.audio_path.exists() and not e.meta_path.exists()


def test_ordering_survives_a_coarse_clock(tmp_path, monkeypatch):
    # Windows wall clocks tick ~1ms; freeze the stamp entirely so two adds
    # are byte-identical on the timestamp and only the counter can order them.
    from voice_key_win import queuestore

    class FrozenDatetime:
        @staticmethod
        def now(tz=None):
            import datetime as _dt
            return _dt.datetime(2026, 9, 9, 5, 0, 0, 123456, tzinfo=tz)

    monkeypatch.setattr(queuestore, "datetime", FrozenDatetime)
    q = queuestore.RetryQueue(tmp_path)
    ids = [q.add(bytes([i]), "l").id for i in range(5)]
    assert [e.id for e in q.pending()] == ids
