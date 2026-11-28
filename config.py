import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from errors import AgentError

ROOT = Path(__file__).resolve().parent
REQUIRED = ("AI_API_KEY", "AI_BASE_URL", "AI_MODEL")


def _flag(name, default):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _number(name, default):
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise AgentError(
            "E_CONFIG_INVALID",
            f"{name}={raw!r} is not a whole number",
            hint=f"Set {name} to a plain number in .env, or delete the line to use {default}.",
        )


@dataclass
class Config:
    api_key: str
    base_url: str
    model: str
    primary_is_vision: bool = True
    free_api_key: str = ""
    free_base_url: str = "https://openrouter.ai/api/v1"
    free_models: list = field(default_factory=list)
    llm_timeout: int = 90
    max_actions: int = 200
    max_actions_per_step: int = 12
    screenshot_max_side: int = 1280
    command_timeout: int = 120
    dry_run: bool = False
    memory_path: Path = ROOT / "data" / "memory.sqlite3"
    history_path: Path = ROOT / "data" / "history.txt"


def load_config():
    load_dotenv(ROOT / ".env")

    missing = [key for key in REQUIRED if not os.getenv(key, "").strip()]
    if missing:
        raise AgentError(
            "E_CONFIG_MISSING",
            "missing " + ", ".join(missing),
            hint="Copy .env.example to .env and fill in the listed variables.",
        )

    base = os.environ["AI_BASE_URL"].strip()
    free_base = os.getenv("AI_FREE_BASE_URL", "https://openrouter.ai/api/v1").strip()
    for name, url in (("AI_BASE_URL", base), ("AI_FREE_BASE_URL", free_base)):
        if not url.startswith(("http://", "https://")):
            raise AgentError(
                "E_CONFIG_INVALID",
                f"{name}={url!r} does not start with https://",
                hint="Example: https://openrouter.ai/api/v1",
            )

    free_models = [m.strip() for m in os.getenv("AI_FREE_MODELS", "").split(",") if m.strip()]
    free_key = os.getenv("AI_FREE_API_KEY", "").strip()
    if free_models and not free_key:
        raise AgentError(
            "E_CONFIG_INVALID",
            "AI_FREE_MODELS is set but AI_FREE_API_KEY is empty",
            hint="Add your OpenRouter key to AI_FREE_API_KEY, or clear AI_FREE_MODELS.",
        )

    return Config(
        api_key=os.environ["AI_API_KEY"].strip(),
        base_url=base,
        model=os.environ["AI_MODEL"].strip(),
        primary_is_vision=_flag("AI_PRIMARY_IS_VISION", True),
        free_api_key=free_key,
        free_base_url=free_base,
        free_models=free_models,
        llm_timeout=_number("AGENT_LLM_TIMEOUT", 90),
        max_actions=_number("AGENT_MAX_ACTIONS", 200),
        max_actions_per_step=_number("AGENT_MAX_ACTIONS_PER_STEP", 12),
        screenshot_max_side=_number("AGENT_SCREENSHOT_MAX_SIDE", 1280),
        command_timeout=_number("AGENT_COMMAND_TIMEOUT", 120),
        dry_run=_flag("AGENT_DRY_RUN", False),
    )