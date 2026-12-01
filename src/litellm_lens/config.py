"""Settings, read from environment variables and an optional .env file.

The database connection follows the usual libpq conventions:

1. ``LITELLM_LENS_DATABASE_URL``: a ``postgresql://`` URI or a ``key=value``
   connection string. (The generic ``DATABASE_URL`` is deliberately ignored: it
   usually belongs to some other application.)
2. Otherwise an empty connection string, so libpq applies its own defaults:
   ``PGHOST``, ``PGPORT``, ``PGDATABASE``, ``PGUSER``, ``PGPASSWORD``,
   ``PGSSLMODE``, ``PGSERVICE``, ``~/.pgpass`` and the rest.

A ``.env`` file is loaded first: ``LITELLM_LENS_ENV_FILE`` if set, else ``.env``
in the working directory (parent folders are not searched). Real environment
variables always win over values in the file.
"""

from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# LiteLLM logs its background health checks under this literal api_key value.
HEALTH_CHECK_KEY = "litellm-internal-health-check"

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
# Hosts the HTTP transport answers to, as Host header patterns (DNS-rebinding protection).
LOCAL_HOSTS = ("127.0.0.1:*", "localhost:*", "[::1]:*")
MAX_HISTORY_MONTHS = 24


class ConfigError(ValueError):
    """A setting has a value that cannot be used."""


@dataclass(frozen=True)
class ModelGroup:
    """A named set of models, matched case-insensitively by a regular expression."""

    label: str
    pattern: str


@dataclass(frozen=True)
class ReferencePrices:
    """List prices (USD per million tokens) used to estimate what cheaper models save."""

    model: str
    input: float
    cache_write: float
    cache_read: float
    output: float


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    schema: str = "public"
    exclude_api_keys: tuple[str, ...] = (HEALTH_CHECK_KEY,)
    connect_timeout: int = 10
    statement_timeout_ms: int = 30_000
    # Dashboard export: months of history before the current one.
    history_months: int = 3
    # Dashboard groups: "premium" is the costly family whose caching matters most,
    # "flagship" its most expensive tier, "savings" the cheaper models whose
    # savings are estimated against the reference prices.
    premium: ModelGroup = field(default_factory=lambda: ModelGroup("Claude", r"claude"))
    flagship: ModelGroup = field(default_factory=lambda: ModelGroup("Opus", r"opus"))
    savings: ModelGroup = field(
        default_factory=lambda: ModelGroup("open models", r"deepseek|glm|qwen|kimi|minimax|llama|mistral|gemma|gpt-oss")
    )
    reference: ReferencePrices = field(
        default_factory=lambda: ReferencePrices("Claude Sonnet 5.5", 2.0, 2.5, 0.10, 10.0)
    )
    # HTTP transport only: Host and Origin header patterns to accept.
    allowed_hosts: tuple[str, ...] = LOCAL_HOSTS
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*")

    def __post_init__(self) -> None:
        if not _IDENTIFIER.match(self.schema):
            raise ConfigError(f"LITELLM_LENS_SCHEMA must be a plain identifier, got {self.schema!r}")
        if not 1 <= self.history_months <= MAX_HISTORY_MONTHS:
            raise ConfigError(
                f"LITELLM_LENS_HISTORY_MONTHS must be from 1 to {MAX_HISTORY_MONTHS}, got {self.history_months}"
            )


def _group(env: Mapping[str, str], name: str, default: ModelGroup) -> ModelGroup:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    label, sep, pattern = raw.partition("=")
    if not sep or not label.strip() or not pattern.strip():
        raise ConfigError(f"{name} must look like 'Label=regex', got {raw!r}")
    try:
        re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ConfigError(f"{name} has an invalid regular expression: {exc}") from exc
    return ModelGroup(label.strip(), pattern.strip())


def _prices(env: Mapping[str, str], name: str, default: ReferencePrices) -> ReferencePrices:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    model, sep, numbers = raw.partition("=")
    parts = [p.strip() for p in numbers.split(",")]
    try:
        values = [float(p) for p in parts]
    except ValueError:
        values = []
    if not sep or not model.strip() or len(values) != 4 or not all(math.isfinite(v) and v >= 0 for v in values):
        raise ConfigError(
            f"{name} must look like 'Model name=input,cache_write,cache_read,output' "
            f"(USD per million tokens), got {raw!r}"
        )
    return ReferencePrices(model.strip(), *values)


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc
    if value < 0:
        raise ConfigError(f"{name} must not be negative, got {raw!r}")
    return value


def settings_from(env: Mapping[str, str]) -> Settings:
    """Build settings from a mapping of environment variables (no file loading)."""
    defaults = Settings()
    schema = env.get("LITELLM_LENS_SCHEMA", "").strip() or defaults.schema
    raw_keys = env.get("LITELLM_LENS_EXCLUDE_API_KEYS")
    keys = defaults.exclude_api_keys if raw_keys is None else tuple(k.strip() for k in raw_keys.split(",") if k.strip())
    return Settings(
        database_url=(env.get("LITELLM_LENS_DATABASE_URL") or "").strip(),
        schema=schema,
        exclude_api_keys=keys,
        connect_timeout=_int(env, "LITELLM_LENS_CONNECT_TIMEOUT", defaults.connect_timeout),
        statement_timeout_ms=_int(env, "LITELLM_LENS_STATEMENT_TIMEOUT", defaults.statement_timeout_ms // 1000) * 1000,
        history_months=_int(env, "LITELLM_LENS_HISTORY_MONTHS", defaults.history_months),
        premium=_group(env, "LITELLM_LENS_PREMIUM_MODELS", defaults.premium),
        flagship=_group(env, "LITELLM_LENS_FLAGSHIP_MODELS", defaults.flagship),
        savings=_group(env, "LITELLM_LENS_SAVINGS_MODELS", defaults.savings),
        reference=_prices(env, "LITELLM_LENS_REFERENCE_PRICES", defaults.reference),
        allowed_hosts=_list(env, "LITELLM_LENS_ALLOWED_HOSTS", defaults.allowed_hosts),
        allowed_origins=_list(env, "LITELLM_LENS_ALLOWED_ORIGINS", defaults.allowed_origins),
    )


def _list(env: Mapping[str, str], name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    values = tuple(v.strip() for v in env.get(name, "").split(",") if v.strip())
    return values or default


def load_settings() -> Settings:
    """Load ``.env`` (without overriding real variables), then read the environment."""
    explicit = os.environ.get("LITELLM_LENS_ENV_FILE")
    path = Path(explicit) if explicit else Path.cwd() / ".env"
    if path.is_file():
        try:
            load_dotenv(path, override=False)
        except OSError as exc:
            raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc
    return settings_from(os.environ)
