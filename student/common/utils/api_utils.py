import os
from functools import lru_cache

from common.config import Provider
from common.models import NoCodeBlockFound


@lru_cache(maxsize=1)
def _load_dotenv() -> None:
    from dotenv import load_dotenv
    load_dotenv()


def get_env_var(var_name: str) -> str | None:
    _load_dotenv()
    return os.getenv(var_name)


def getAPIkeys(provider: Provider) -> tuple[str, ...]:
    _load_dotenv()
    raw_keys = os.getenv("API_KEYS", "")
    keys = tuple(dict.fromkeys(key.strip() for key in raw_keys.split(",") if key.strip()))
    if not keys:
        single_key = os.getenv(provider.API_KEY_NAME, "").strip()
        keys = (single_key,) if single_key else ()
    if not keys:
        raise ValueError(f"{provider.API_KEY_NAME} is not set as env variable")
    return keys


def getAPIkey(provider: Provider) -> str:
    """Return the first configured key for legacy callers."""
    return getAPIkeys(provider)[0]


def extractCode(message: str) -> str:
    start = message.find("```python")
    if start < 0:
        raise NoCodeBlockFound("no ```python block")
    start += len("```python")
    end = message.find("```", start)
    if end < 0:
        raise NoCodeBlockFound("unclosed code block")
    return message[start:end].strip()
