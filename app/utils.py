import asyncio
import random
from datetime import datetime
from typing import Any


async def random_sleep(min_seconds: float = 1.0, max_seconds: float = 2.0) -> None:
    await asyncio.sleep(random.uniform(min_seconds, max_seconds))


async def safe_get(data: Any, *keys: Any, default: Any = None) -> Any:
    current = data
    for key in keys:
        try:
            if isinstance(current, dict):
                current = current[key]
            elif isinstance(current, list) and isinstance(key, int):
                current = current[key]
            else:
                return default
        except (KeyError, IndexError, TypeError):
            return default
    return current


def format_publish_time(timestamp: Any) -> str:
    text = str(timestamp or "")
    if not text.isdigit():
        return ""
    try:
        return datetime.fromtimestamp(int(text) / 1000).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError):
        return ""


def normalize_goofish_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    return raw_url.replace("fleamarket://", "https://www.goofish.com/")
