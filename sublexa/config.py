"""Settings, read from the environment (systemd loads them from an EnvironmentFile)."""

import os
from dataclasses import dataclass


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    subsonic_url: str  # how this service reaches Airsonic, e.g. http://127.0.0.1:4040
    public_url: str  # how the Echo reaches Airsonic for streams, e.g. https://music.example.org
    user: str
    password: str
    api_version: str
    skill_id: str | None
    state_dir: str
    verify_requests: bool
    log_level: str


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set")
    return value


def load() -> Config:
    return Config(
        subsonic_url=os.environ.get("SUBSONIC_URL", "http://127.0.0.1:4040").rstrip("/"),
        public_url=_required("SUBSONIC_PUBLIC_URL").rstrip("/"),
        user=_required("SUBSONIC_USER"),
        password=_required("SUBSONIC_PASSWORD"),
        # Airsonic-Advanced 11.x speaks 1.15.0; asking for more gets "Incompatible ... version".
        api_version=os.environ.get("SUBSONIC_API_VERSION", "1.15.0"),
        skill_id=os.environ.get("ALEXA_SKILL_ID") or None,
        state_dir=os.environ.get("STATE_DIRECTORY") or os.environ.get("SUBLEXA_STATE_DIR", "."),
        verify_requests=os.environ.get("ALEXA_VERIFY_REQUESTS", "true").lower() != "false",
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    )
