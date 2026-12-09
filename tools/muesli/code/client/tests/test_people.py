from datetime import datetime, timedelta, timezone

from muesli_win.people import People, Suggestion

T = datetime(2026, 10, 14, 9, 0, tzinfo=timezone(timedelta(hours=11)))
REG = {"people": [
    {"id": "hugo-lindqvist", "name": "Hugo Lindqvist", "aliases": ["Huey", "hl@lab.example"]},
    {"id": "hulda-novak", "name": "Hulda Novak", "aliases": []},
    {"id": "sam-lee", "name": "Sam Lee", "aliases": ["sam@acme.example"]},
    {"id": "sam-lee-2", "name": "Sam Lee", "aliases": ["slee@uni.example"]},
    {"id": "ana-moreira", "name": "Ana Moreira", "aliases": []}],
    "recent": [{"id": "ana-moreira", "name": "Ana Moreira", "last_used": "2026-10-10T10:00:00+11:00"}]}


def ppl(tmp_path, reg=REG):
    p = People(tmp_path / "people-cache.json", tmp_path / "recents.json")
    if reg:
        p.update_from_server(reg)
    return p


def names(items):
    return [s.name for s in items]


def test_empty_query_shows_recents_local_first(tmp_path):
    p = ppl(tmp_path)
    p.add_recent("hugo-lindqvist", "Hugo Lindqvist", T)
    head, items = p.suggestions("")
    assert head == "Recent" and names(items) == ["Hugo Lindqvist", "Ana Moreira"]


def test_already_added_people_are_excluded(tmp_path):
    p = ppl(tmp_path)
    p.add_recent("hugo-lindqvist", "Hugo Lindqvist", T)
    assert names(p.suggestions("", exclude=["Hugo Lindqvist"])[1]) == ["Ana Moreira"]


def test_prefix_of_any_word_or_alias(tmp_path):
    p = ppl(tmp_path)
    assert names(p.suggestions("hu")[1])[:2] == ["Hugo Lindqvist", "Hulda Novak"]
    assert names(p.suggestions("lin")[1])[0] == "Hugo Lindqvist"
    got = p.suggestions("huey")[1]
    assert got[0].name == "Hugo Lindqvist" and got[0].id == "hugo-lindqvist"


def test_new_entry_for_two_or_more_characters_without_exact_match(tmp_path):
    p = ppl(tmp_path)
    assert p.suggestions("ro")[1][-1] == Suggestion("ro", None, new=True)
    assert not any(s.new for s in p.suggestions("r")[1])
    assert not any(s.new for s in p.suggestions("Ana Moreira")[1])


def test_hint_only_when_names_collide(tmp_path):
    p = ppl(tmp_path)
    items = [s for s in p.suggestions("sam")[1] if not s.new]
    assert [(s.name, s.hint) for s in items] == [("Sam Lee", "acme.example"), ("Sam Lee", "uni.example")]
    assert p.suggestions("petra")[1][0].hint == ""


def test_recents_dedupe_move_to_front_and_cap(tmp_path):
    p = ppl(tmp_path, reg=None)
    for i in range(25):
        p.add_recent(None, f"Person {i}", T + timedelta(minutes=i))
    p.add_recent(None, "Person 3", T + timedelta(hours=1))
    r = p.recents()
    assert len(r) == 20 and r[0]["name"] == "Person 3"
    assert sum(1 for x in r if x["name"] == "Person 3") == 1


def test_typed_names_without_registry_id_are_suggested(tmp_path):
    p = ppl(tmp_path)
    p.add_recent(None, "Rob from Acme", T)
    first = p.suggestions("rob")[1][0]
    assert first == Suggestion("Rob from Acme", None)


def test_garbage_cache_still_works_offline(tmp_path):
    (tmp_path / "people-cache.json").write_text("{nope")
    p = People(tmp_path / "people-cache.json", tmp_path / "recents.json")
    p.add_recent(None, "Rob", T)
    assert names(p.suggestions("")[1]) == ["Rob"]
