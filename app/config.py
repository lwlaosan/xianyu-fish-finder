import os
from dataclasses import dataclass

from dotenv import load_dotenv


load_dotenv()


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    llm_provider: str = os.getenv("LLM_PROVIDER", "openai_compatible")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "").rstrip("/")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_temperature: float = _float_env("LLM_TEMPERATURE", 0.1)
    llm_timeout_seconds: int = _int_env("LLM_TIMEOUT_SECONDS", 60)

    state_file: str = os.getenv("XIAN_YU_STATE_FILE", "state/xianyu_state.json")
    run_headless: bool = _bool_env("RUN_HEADLESS", True)
    browser_channel: str = os.getenv("BROWSER_CHANNEL", "").strip()
    max_pages: int = _int_env("MAX_PAGES", 2)
    max_items: int = _int_env("MAX_ITEMS", 30)


settings = Settings()
