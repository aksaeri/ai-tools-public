"""Names for the Add-person box. muesli's own recents come first (UI decision:
no last-seen labels from Obsidian); the rest come from a separate note-enrichment
tool's list of people via GET /api/people, cached on disk so the box works offline."""
import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class Suggestion:
    name: str
    id: str | None = None
    hint: str = ""
    new: bool = False


def _read(path: Path, default):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _key(id: str | None, name: str) -> str:
    return id or name.strip().lower()


def _domain_hint(aliases: list[str]) -> str:
    for a in aliases:
        if "@" in a:
            return a.split("@", 1)[1]
    return ""


class People:
    def __init__(self, cache_path: Path, recents_path: Path, max_recents: int = 20):
        self.cache_path = Path(cache_path)
        self.recents_path = Path(recents_path)
        self.max_recents = max_recents

    def update_from_server(self, data: dict) -> None:
        if isinstance(data, dict) and isinstance(data.get("people"), list):
            _write(self.cache_path, {"people": data["people"], "recent": data.get("recent") or []})

    def _cache(self) -> dict:
        return _read(self.cache_path, {})

    def add_recent(self, id: str | None, name: str, when: datetime) -> None:
        k = _key(id, name)
        rec = [r for r in _read(self.recents_path, []) if _key(r.get("id"), r.get("name", "")) != k]
        rec.insert(0, {"id": id, "name": name, "last_used": when.isoformat(timespec="seconds")})
        _write(self.recents_path, rec[: self.max_recents])

    def recents(self) -> list[dict]:
        out, seen = [], set()
        for r in _read(self.recents_path, []) + list(self._cache().get("recent", [])):
            if not isinstance(r, dict) or not r.get("name"):
                continue
            k = _key(r.get("id"), r["name"])
            if k not in seen:
                seen.add(k)
                out.append(r)
        return out

    def suggestions(self, query: str, exclude=(), limit: int = 4) -> tuple[str, list[Suggestion]]:
        ex = {n.strip().lower() for n in exclude}
        reg = {p["id"]: p for p in self._cache().get("people", [])
               if isinstance(p, dict) and p.get("id") and p.get("name")}
        recents = self.recents()
        entries = [(r["name"], r.get("id"), reg.get(r.get("id"), {}).get("aliases", [])) for r in recents]
        entries += [(p["name"], p["id"], p.get("aliases", [])) for p in reg.values()]
        uniq, seen, seen_names = [], set(), set()
        for name, pid, aliases in entries:
            k = _key(pid, name)
            if k in seen or name.strip().lower() in ex or (pid is None and name.lower() in seen_names):
                continue
            seen.add(k)
            seen_names.add(name.lower())
            uniq.append((name, pid, aliases))
        q = query.strip().lower()
        if not q:
            rk = {_key(r.get("id"), r["name"]) for r in recents}
            return "Recent", self._hinted([e for e in uniq if _key(e[1], e[0]) in rk][:3])

        def hit(e) -> bool:
            words = e[0].lower().split() + [w for a in e[2] if "@" not in a for w in a.lower().split()]
            return e[0].lower().startswith(q) or any(w.startswith(q) for w in words)

        out = self._hinted([e for e in uniq if hit(e)][:limit])
        if len(q) >= 2 and not any(s.name.lower() == q for s in out):
            out.append(Suggestion(query.strip(), None, new=True))
        return "", out

    @staticmethod
    def _hinted(items) -> list[Suggestion]:
        lower = [e[0].lower() for e in items]
        return [Suggestion(e[0], e[1], hint=(_domain_hint(e[2]) or (e[1] or "")) if lower.count(e[0].lower()) > 1 else "")
                for e in items]
