from muesli_win.ulid import ULID_RE, new_ulid


def test_format():
    u = new_ulid()
    assert len(u) == 26 and ULID_RE.match(u)


def test_sorts_by_time():
    a = new_ulid(now_ms=1_000, rand=b"\xff" * 10)
    b = new_ulid(now_ms=1_001, rand=b"\x00" * 10)
    assert a < b


def test_known_value():
    assert new_ulid(now_ms=0, rand=b"\x00" * 10) == "0" * 26
