"""Settings from the process environment, falling back to the .env file at the repository root."""
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_PUBLIC_BASE = "https://your-server.example/muesli"

REPO_ENV = Path(__file__).resolve().parents[2] / ".env"


def _read_env_file(path: Path) -> dict:
    out = {}
    if path and path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _allowed_hosts(merged: dict) -> tuple:
    """MUESLI_ALLOWED_HOSTS (comma-separated), or the public base's host, its short
    name (its first label) and localhost."""
    if merged.get("MUESLI_ALLOWED_HOSTS"):
        return tuple(h.strip() for h in merged["MUESLI_ALLOWED_HOSTS"].split(",") if h.strip())
    host = urlsplit(merged.get("MUESLI_PUBLIC_BASE", DEFAULT_PUBLIC_BASE)).hostname or ""
    return tuple(dict.fromkeys(h for h in (host, host.split(".")[0], "127.0.0.1", "localhost") if h))


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    vault_dir: Path
    registry_path: Path
    soniox_api_key: str = field(repr=False)
    openrouter_api_key: str | None = field(repr=False)
    title_model: str
    public_base: str
    public_path: str
    port: int
    auto_file_minutes: int
    me_name: str
    me_id: str
    context_page: bool = False   # /context, the Soniox-context preview; off unless MUESLI_CONTEXT_PAGE=1
    allowed_hosts: tuple = ()    # Host header values answered; others get 400 (DNS rebinding)
    transcriber: str = "soniox"  # "local" on the Mac's own server: on-device, no cloud calls at all
    local_engine: str | None = None   # muesli.app's executable, which has the `transcribe` command
    local_token: str | None = field(default=None, repr=False)   # per-launch secret from the Mac client

    @property
    def sessions_dir(self) -> Path:
        return self.data_dir / "sessions"

    @classmethod
    def from_env(cls, env: dict | None = None, env_file: Path | None = REPO_ENV) -> "Settings":
        proc = dict(os.environ) if env is None else env
        if proc.get("MUESLI_TRANSCRIBER") == "local":
            env_file = None          # the Mac's own server uses no API keys: don't even load them
        merged = {**_read_env_file(env_file), **proc}
        home = Path(merged.get("HOME", str(Path.home())))
        transcriber = merged.get("MUESLI_TRANSCRIBER", "soniox")
        key = merged.get("SONIOX_API_KEY") or ""
        if transcriber == "local":
            if not merged.get("MUESLI_LOCAL_ENGINE"):
                raise RuntimeError("MUESLI_TRANSCRIBER=local needs MUESLI_LOCAL_ENGINE (muesli.app's executable)")
        elif not key:
            raise RuntimeError("SONIOX_API_KEY not set (process env or the repository's .env)")
        vault = Path(merged.get("MUESLI_VAULT_DIR", home / "Obsidian" / "Vault"))
        return cls(
            data_dir=Path(merged.get("MUESLI_DATA_DIR", home / "muesli-data")),
            vault_dir=vault,
            registry_path=Path(merged.get("MUESLI_REGISTRY", vault / "Meetings" / "_registry" / "entities.md")),
            soniox_api_key=key,
            openrouter_api_key=merged.get("OPENROUTER_API_KEY") or None,
            title_model=merged.get("MUESLI_TITLE_MODEL", "google/gemini-3.5-flash"),
            public_base=merged.get("MUESLI_PUBLIC_BASE", DEFAULT_PUBLIC_BASE).rstrip("/"),
            public_path=merged.get("MUESLI_PUBLIC_PATH", "").rstrip("/"),
            port=int(merged.get("MUESLI_PORT", "8108")),
            auto_file_minutes=int(merged.get("MUESLI_AUTO_FILE_MINUTES", "60")),
            me_name=merged.get("MUESLI_ME_NAME", "Me"),
            me_id=merged.get("MUESLI_ME_ID", "me"),
            context_page=merged.get("MUESLI_CONTEXT_PAGE", "") == "1",
            allowed_hosts=_allowed_hosts(merged),
            transcriber=transcriber,
            local_engine=merged.get("MUESLI_LOCAL_ENGINE"),
            local_token=merged.get("MUESLI_LOCAL_TOKEN") or None,
        )
