"""People and terms from an optional registry file (markdown with YAML blocks; read-only).
A missing registry file is an empty registry."""
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_BLOCK = re.compile(r"```ya?ml\s*\n(.*?)```", re.S)


@dataclass
class Person:
    id: str
    name: str
    aliases: list[str] = field(default_factory=list)


class Registry:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._mtime = None
        self._entities: list[dict] = []

    def _load(self):
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            self._entities, self._mtime = [], None
            return
        if mtime == self._mtime:
            return
        ents = []
        try:
            for block in _BLOCK.findall(self.path.read_text()):
                data = yaml.safe_load(block)
                if isinstance(data, list):
                    ents.extend(e for e in data if isinstance(e, dict) and e.get("id") and e.get("canonical_name"))
        except (yaml.YAMLError, OSError, UnicodeDecodeError):
            ents = []
        self._entities, self._mtime = ents, mtime

    def get(self, eid: str) -> dict | None:
        self._load()
        return next((e for e in self._entities if e["id"] == eid), None)

    def aliases(self, eid: str) -> list[str]:
        """Spoken nicknames only: no email addresses or "(2)" duplicates."""
        e = self.get(eid) or {}
        return [a for a in (e.get("aliases") or []) if isinstance(a, str) and "@" not in a and "(" not in a]

    def people(self) -> list[Person]:
        self._load()
        out = [Person(e["id"], e["canonical_name"],
                      [a for a in (e.get("aliases") or []) if isinstance(a, str) and "@" not in a])
               for e in self._entities if e.get("type") == "person"]
        return sorted(out, key=lambda p: p.name.lower())

    def terms(self) -> list[str]:
        self._load()
        return [e["canonical_name"] for e in self._entities
                if e.get("type") in ("person", "project", "organisation")]

    def find(self, name: str):
        key = name.strip().lower()
        for p in self.people():
            if p.name.lower() == key or key in (a.lower() for a in p.aliases):
                return p
        return None
