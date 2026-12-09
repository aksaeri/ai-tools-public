"""People added in muesli's own earlier sessions, newest first."""


def recent_people(store, exclude_ids=(), limit=20) -> list[dict]:
    seen: dict[str, dict] = {}
    for sid in store.ids():
        try:
            m = store.manifest(sid)
        except Exception:
            continue
        when = m.get("started_at") or ""
        for p in m.get("people") or []:
            name = (p.get("name") or "").strip()
            if not name or p.get("id") in exclude_ids:
                continue
            key = p.get("id") or name.lower()
            if key not in seen or when > seen[key]["last_used"]:
                seen[key] = {"id": p.get("id"), "name": name, "last_used": when}
    return sorted(seen.values(), key=lambda p: p["last_used"], reverse=True)[:limit]
