"""The MCP server: three read-only tools over LiteLLM spend aggregates.

There is deliberately no tool that accepts free-form SQL.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError  # its message reaches the caller
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from litellm_lens import __version__, queries
from litellm_lens.config import ConfigError, Settings, load_settings
from litellm_lens.db import DatabaseError

INSTRUCTIONS = (
    "Read-only spend aggregates from a LiteLLM proxy's daily spend tables. Amounts are USD as "
    "LiteLLM calculates them; dates are UTC days and every range is [start_date, end_date). "
    "input_tokens already includes cache_read_tokens and cache_write_tokens."
)

mcp = MCPServer("litellm-lens", version=__version__, instructions=INSTRUCTIONS)

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


@lru_cache(maxsize=1)
def settings() -> Settings:
    return load_settings()


def _call(fn, *args: Any) -> list[dict[str, Any]]:
    try:
        return fn(settings(), *args)
    except (ValueError, ConfigError, DatabaseError) as exc:
        raise ToolError(str(exc)) from exc


@mcp.tool(annotations=READ_ONLY)
def spend_summary(
    start_date: str, end_date: str, group_by: str = "user", model_pattern: str | None = None
) -> list[dict[str, Any]]:
    """Total spend (USD), tokens and requests from start_date up to but not including
    end_date (YYYY-MM-DD, UTC), grouped by one of: user (email), team (name), key (alias),
    model, provider. Rows are sorted by spend, biggest first. Optional model_pattern is a
    case-insensitive regular expression on the model name, e.g. "claude" for Claude models.
    input_tokens already includes cache_read_tokens and cache_write_tokens."""
    return _call(queries.spend_summary, start_date, end_date, group_by, model_pattern)


@mcp.tool(annotations=READ_ONLY)
def daily_spend(start_date: str, end_date: str, model_pattern: str | None = None) -> list[dict[str, Any]]:
    """Spend (USD), tokens and requests per UTC day and model, from start_date up to but not
    including end_date (YYYY-MM-DD). Optional model_pattern filters models by a
    case-insensitive regular expression."""
    return _call(queries.daily_spend, start_date, end_date, model_pattern)


@mcp.tool(annotations=READ_ONLY)
def zero_cost_models(start_date: str, end_date: str) -> list[dict[str, Any]]:
    """Models that used tokens but logged $0 spend in the period (YYYY-MM-DD, UTC,
    end exclusive). A result usually means LiteLLM has no price configured for that model,
    so its cost is missing from every total."""
    return _call(queries.zero_cost_models, start_date, end_date)


def run(transport: str = "stdio", host: str = "127.0.0.1", port: int = 8000) -> None:
    """Serve over stdio (local clients such as Claude Code) or streamable HTTP (a server)."""
    if transport == "stdio":
        mcp.run("stdio")
    elif transport == "http":
        s = settings()
        # Always check Host and Origin (DNS-rebinding protection), whatever address we bind:
        # behind a reverse proxy, add its public host name to LITELLM_LENS_ALLOWED_HOSTS.
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(s.allowed_hosts),
            allowed_origins=list(s.allowed_origins),
        )
        mcp.run("streamable-http", host=host, port=port, transport_security=security)
    else:
        raise ValueError(f"unknown transport {transport!r}: use 'stdio' or 'http'")
