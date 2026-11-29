from __future__ import annotations

import asyncio
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings

from litellm_lens import __version__, queries, server
from litellm_lens.config import Settings
from litellm_lens.db import DatabaseError

RANGE = {"start_date": "2026-10-01", "end_date": "2026-11-01"}
ROWS = [{"key": "alice@example.com", "usd": 1.5, "requests": 2}]


@pytest.fixture
def calls(monkeypatch):
    """Default settings, and canned rows instead of a database."""
    seen = []

    def fake_fetch_all(settings, sql, params, conn=None):
        seen.append(params)
        return ROWS

    monkeypatch.setattr(server, "settings", lambda: Settings())
    monkeypatch.setattr(queries, "fetch_all", fake_fetch_all)
    return seen


def call(name, arguments):
    return asyncio.run(server.mcp.call_tool(name, arguments))


def call_error(name, arguments) -> str:
    with pytest.raises(ToolError) as info:
        call(name, arguments)
    assert not isinstance(info.value, UnexpectedToolError)
    return str(info.value)


def test_three_read_only_tools():
    tools = asyncio.run(server.mcp.list_tools())
    assert sorted(t.name for t in tools) == ["daily_spend", "spend_summary", "zero_cost_models"]
    for t in tools:
        assert t.annotations.read_only_hint is True
        assert t.annotations.destructive_hint is False
        assert t.annotations.open_world_hint is False
        assert "start_date" in t.input_schema["properties"]


@pytest.mark.parametrize(
    ("name", "extra"),
    [
        ("spend_summary", {"group_by": "model", "model_pattern": "^claude"}),
        ("daily_spend", {}),
        ("zero_cost_models", {}),
    ],
)
def test_tools_return_rows(calls, name, extra):
    result = call(name, {**RANGE, **extra})
    assert not result.is_error
    assert result.structured_content == {"result": ROWS}
    assert calls[0][:2] == ("2026-10-01", "2026-11-01")


def test_bad_group_by_reaches_caller(calls):
    message = call_error("spend_summary", {**RANGE, "group_by": "email"})
    assert "group_by must be one of: user, team, key, model, provider" in message
    assert calls == []


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"start_date": "2026-13-01", "end_date": "2026-11-01"}, "dates must be YYYY-MM-DD"),
        ({"start_date": "2026-11-01", "end_date": "2026-10-01"}, "end_date must be after start_date"),
    ],
)
def test_bad_dates_reach_caller(calls, arguments, expected):
    assert expected in call_error("daily_spend", arguments)
    assert calls == []


def test_bad_pattern_reaches_caller(calls):
    assert "not a valid regular expression" in call_error("daily_spend", {**RANGE, "model_pattern": "("})


def test_database_error_passes_through(monkeypatch):
    def broken(settings, sql, params, conn=None):
        raise DatabaseError("query failed: permission denied for table LiteLLM_DailyUserSpend")

    monkeypatch.setattr(server, "settings", lambda: Settings())
    monkeypatch.setattr(queries, "fetch_all", broken)
    message = call_error("zero_cost_models", RANGE)
    assert "query failed: permission denied for table LiteLLM_DailyUserSpend" in message


def test_stdio_server_hides_connection_details(clean_env, tmp_path):
    env = {
        **clean_env,
        "PGHOST": "127.0.0.1",
        "PGPORT": "1",
        "PGDATABASE": "nothing",
        "PGUSER": "nobody",
        "PGPASSFILE": str(tmp_path / "no-pgpass"),
        "LITELLM_LENS_CONNECT_TIMEOUT": "1",
    }
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "litellm_lens", "serve"], env=env, cwd=str(tmp_path)
    )

    async def run():
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            tools = await session.list_tools()
            assert len(tools.tools) == 3
            return await session.call_tool("spend_summary", RANGE)

    result = asyncio.run(run())
    assert result.is_error
    text = result.content[0].text
    assert "cannot connect" in text
    assert "127.0.0.1" not in text
    assert "nobody" not in text


def test_server_reports_package_version():
    assert server.mcp.version == __version__


@pytest.fixture
def captured_run(monkeypatch):
    seen = []
    monkeypatch.setattr(server.mcp, "run", lambda *args, **kwargs: seen.append((args, kwargs)))
    return seen


def test_http_always_enables_dns_rebinding_protection(monkeypatch, captured_run):
    s = Settings(allowed_hosts=("spend.example.com",), allowed_origins=("https://spend.example.com",))
    monkeypatch.setattr(server, "settings", lambda: s)
    server.run("http", host="0.0.0.0", port=9000)
    ((args, kwargs),) = captured_run
    assert args == ("streamable-http",)
    assert kwargs["host"] == "0.0.0.0" and kwargs["port"] == 9000
    security = kwargs["transport_security"]
    assert isinstance(security, TransportSecuritySettings)
    assert security.enable_dns_rebinding_protection is True
    assert security.allowed_hosts == ["spend.example.com"]
    assert security.allowed_origins == ["https://spend.example.com"]


def test_http_default_allows_only_localhost(monkeypatch, captured_run):
    monkeypatch.setattr(server, "settings", lambda: Settings())
    server.run("http")
    security = captured_run[0][1]["transport_security"]
    assert security.allowed_hosts == list(Settings().allowed_hosts)
    assert all(h.startswith(("127.0.0.1", "localhost", "[::1]")) for h in security.allowed_hosts)


def test_stdio_and_unknown_transport(captured_run):
    server.run("stdio")
    assert captured_run == [(("stdio",), {})]
    with pytest.raises(ValueError, match="unknown transport"):
        server.run("sse")
