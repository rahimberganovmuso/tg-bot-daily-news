from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv, set_key

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"
DATA_DIR = BASE_DIR / "data"
SESSION_PATH = DATA_DIR / "telethon"
DB_PATH = DATA_DIR / "bot.db"

load_dotenv(ENV_PATH, override=False)


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    api_id: int
    api_hash: str
    phone: str
    timezone: str
    llm_api_key: str
    llm_base_url: str
    llm_model: str
    llm_timeout: float

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_api_key)


def load_settings() -> Settings:
    api_id_raw = (os.environ.get("API_ID") or "").strip()
    api_hash = (os.environ.get("API_HASH") or "").strip()
    try:
        api_id = int(api_id_raw)
    except ValueError:
        api_id = 0
    if api_id <= 0 or not api_hash:
        raise ConfigError(
            "API_ID va API_HASH .env faylida ko'rsatilmagan. "
            "Ularni https://my.telegram.org dan oling."
        )
    try:
        llm_timeout = float(os.environ.get("LLM_TIMEOUT") or "90")
    except ValueError:
        llm_timeout = 90.0
    return Settings(
        api_id=api_id,
        api_hash=api_hash,
        phone=(os.environ.get("PHONE") or "").strip(),
        timezone=(os.environ.get("TIMEZONE") or "Asia/Tashkent").strip(),
        llm_api_key=(os.environ.get("LLM_API_KEY") or "").strip(),
        llm_base_url=(os.environ.get("LLM_BASE_URL") or "https://api.openai.com/v1")
        .strip()
        .rstrip("/"),
        llm_model=(os.environ.get("LLM_MODEL") or "gpt-4o-mini").strip(),
        llm_timeout=llm_timeout,
    )


def get_tz(name: str | None = None) -> tzinfo:
    tz_name = (name or os.environ.get("TIMEZONE") or "Asia/Tashkent").strip()
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo("UTC")


def next_midnight(tz: tzinfo | None = None, now: datetime | None = None) -> datetime:
    tz = tz or get_tz()
    now = now or datetime.now(tz)
    return datetime.combine(now.date() + timedelta(days=1), time(0, 0), tzinfo=tz)


def set_env_value(key: str, value: str) -> None:
    """Write a value to .env (creating it if missing) and update os.environ."""
    if not ENV_PATH.exists():
        ENV_PATH.write_text("", encoding="utf-8")
    set_key(str(ENV_PATH), key, value, quote_mode="always")
    os.environ[key] = value
