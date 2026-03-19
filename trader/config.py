from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    """Raised when required dashboard configuration is missing."""


@dataclass(frozen=True)
class Settings:
    alpaca_key_id: str
    alpaca_secret_key: str
    paper: bool = True


def load_settings() -> Settings:
    load_dotenv()

    key_id = os.getenv("APCA_API_KEY_ID", "").strip()
    secret_key = os.getenv("APCA_API_SECRET_KEY", "").strip()

    missing = []
    if not key_id:
        missing.append("APCA_API_KEY_ID")
    if not secret_key:
        missing.append("APCA_API_SECRET_KEY")

    if missing:
        joined = ", ".join(missing)
        raise ConfigError(f"Missing required environment variables: {joined}")

    return Settings(alpaca_key_id=key_id, alpaca_secret_key=secret_key)
