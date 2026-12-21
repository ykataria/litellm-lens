"""Every query against a real PostgreSQL, in a throwaway schema.

Set LITELLM_LENS_TEST_DATABASE_URL to a database you can create schemas in, e.g.
``postgresql://postgres:postgres@127.0.0.1:5432/postgres``. Never point it at LiteLLM's
real database: the tests create and drop a schema.
"""

from __future__ import annotations

import os
import secrets
from datetime import datetime, timezone

import psycopg
import pytest

from litellm_lens import db, export, queries
from litellm_lens.config import HEALTH_CHECK_KEY, Settings

# Read at import: the autouse fixture removes LITELLM_LENS_* variables.
TEST_URL = os.environ.get("LITELLM_LENS_TEST_DATABASE_URL", "")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not TEST_URL, reason="set LITELLM_LENS_TEST_DATABASE_URL to run"),
]

NOV = ("2026-11-01", "2026-12-01")
OCT = ("2026-10-01", "2026-11-01")
UNALIASED_KEY = "abcdef0123456789"

SPEND_COLUMNS = """
    date text, {owner} text, api_key text, model text, custom_llm_provider text, spend float8,
    prompt_tokens bigint, completion_tokens bigint, cache_read_input_tokens bigint,
    cache_creation_input_tokens bigint, api_requests bigint
"""
# owner, api_key, model, provider, date, spend, prompt, completion, cache_read, cache_write, requests
USER_ROWS = [
    ("u1", "k1", "claude-sonnet", "anthropic", "2026-11-02", 1.25, 1000, 100, 800, 100, 4),
    ("u1", "k1", "claude-opus", "anthropic", "2026-11-03", 2.5, 2000, 200, 1500, 0, 2),
    ("u2", UNALIASED_KEY, "deepseek-v4", "deepseek", "2026-11-03", 0.5, 500, 50, 400, 0, 10),
    ("u2", UNALIASED_KEY, "gemini-free", "gemini", "2026-11-04", 0.0, 300, 30, 0, 0, 3),  # unpriced
    ("u1", "k1", "bad-model", "", "2026-11-04", 0.0, 0, 0, 0, 0, 5),  # failed requests
    ("u1", HEALTH_CHECK_KEY, "claude-sonnet", "anthropic", "2026-11-05", 100.0, 99999, 999, 0, 0, 1000),
    ("", "k3", "claude-sonnet", "anthropic", "2026-11-06", 0.25, 100, 10, 0, 0, 1),  # no user
    ("u1", "k1", "claude-sonnet", "anthropic", "2026-12-01", 8.0, 10, 1, 0, 0, 1),  # next month
    ("u1", "k1", "claude-sonnet", "anthropic", "2026-10-15", 4.0, 4000, 400, 3000, 500, 8),
    ("u2", UNALIASED_KEY, "deepseek-v4", "deepseek", "2026-10-31", 0.75, 700, 70, 600, 0, 7),
]
TEAM_ROWS = [
    ("t1", "k1", "claude-sonnet", "anthropic", "2026-11-02", 1.25, 1000, 100, 800, 100, 4),
    ("t2", UNALIASED_KEY, "deepseek-v4", "deepseek", "2026-11-03", 0.5, 500, 50, 400, 0, 10),
    (None, "k3", "claude-sonnet", "anthropic", "2026-11-06", 0.25, 100, 10, 0, 0, 1),
    ("t1", HEALTH_CHECK_KEY, "claude-sonnet", "anthropic", "2026-11-05", 100.0, 99999, 999, 0, 0, 1000),
]


@pytest.fixture
def settings():
    schema = "spend_test_" + secrets.token_hex(4)
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
        try:
            seed(conn, schema)
            yield Settings(database_url=TEST_URL, schema=schema)
        finally:
            conn.execute(f'DROP SCHEMA "{schema}" CASCADE')


def seed(conn, schema):
    s = f'"{schema}"'
    conn.execute(f'CREATE TABLE {s}."LiteLLM_DailyUserSpend" ({SPEND_COLUMNS.format(owner="user_id")})')
    conn.execute(f'CREATE TABLE {s}."LiteLLM_DailyTeamSpend" ({SPEND_COLUMNS.format(owner="team_id")})')
    conn.execute(f'CREATE TABLE {s}."LiteLLM_UserTable" (user_id text, user_email text)')
    conn.execute(f'CREATE TABLE {s}."LiteLLM_TeamTable" (team_id text, team_alias text)')
    conn.execute(f'CREATE TABLE {s}."LiteLLM_VerificationToken" (token text, key_alias text)')
    columns = (
        "{owner}, api_key, model, custom_llm_provider, date, spend, prompt_tokens, completion_tokens, "
        "cache_read_input_tokens, cache_creation_input_tokens, api_requests"
    )
    marks = ", ".join(["%s"] * 11)
    with conn.cursor() as cur:
        cur.executemany(
            f'INSERT INTO {s}."LiteLLM_DailyUserSpend" ({columns.format(owner="user_id")}) VALUES ({marks})',
            USER_ROWS,
        )
        cur.executemany(
            f'INSERT INTO {s}."LiteLLM_DailyTeamSpend" ({columns.format(owner="team_id")}) VALUES ({marks})',
            TEAM_ROWS,
        )
        cur.executemany(
            f'INSERT INTO {s}."LiteLLM_UserTable" VALUES (%s, %s)', [("u1", "alice@example.com"), ("u2", None)]
        )
        cur.executemany(f'INSERT INTO {s}."LiteLLM_TeamTable" VALUES (%s, %s)', [("t1", "Squad Alpha"), ("t2", "")])
        cur.executemany(
            f'INSERT INTO {s}."LiteLLM_VerificationToken" VALUES (%s, %s)', [("k1", "alice-laptop"), ("k3", "ci-bot")]
        )


def add_spend(schema, table, rows):
    """Extra rows for one test, in the seed's column order (owner first)."""
    owner = "team_id" if "Team" in table else "user_id"
    columns = (
        f"{owner}, api_key, model, custom_llm_provider, date, spend, prompt_tokens, completion_tokens, "
        "cache_read_input_tokens, cache_creation_input_tokens, api_requests"
    )
    with psycopg.connect(TEST_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.executemany(f'INSERT INTO "{schema}"."{table}" ({columns}) VALUES ({", ".join(["%s"] * 11)})', rows)


def add_names(schema, table, rows):
    with psycopg.connect(TEST_URL, autocommit=True) as conn, conn.cursor() as cur:
        cur.executemany(f'INSERT INTO "{schema}"."{table}" VALUES (%s, %s)', rows)


def brief(rows):
    return [(r["key"], r["usd"], r["requests"]) for r in rows]


def test_summary_by_user(settings):
    rows = queries.spend_summary(settings, *NOV, "user")
    assert brief(rows) == [("alice@example.com", 3.75, 11), ("u2", 0.5, 13), ("unassigned", 0.25, 1)]
    alice = rows[0]
    assert alice["input_tokens"] == 3000
    assert alice["cache_read_tokens"] == 2300
    assert alice["cache_write_tokens"] == 100
    assert alice["output_tokens"] == 300


def test_summary_by_team(settings):
    rows = queries.spend_summary(settings, *NOV, "team")
    assert brief(rows) == [("Squad Alpha", 1.25, 4), ("t2", 0.5, 10), ("unassigned", 0.25, 1)]


def test_summary_by_key(settings):
    rows = queries.spend_summary(settings, *NOV, "key")
    assert brief(rows) == [("alice-laptop", 3.75, 11), ("abcdef0123...", 0.5, 13), ("ci-bot", 0.25, 1)]


def test_summary_by_model(settings):
    rows = queries.spend_summary(settings, *NOV, "model")
    assert brief(rows) == [
        ("claude-opus", 2.5, 2),
        ("claude-sonnet", 1.5, 5),
        ("deepseek-v4", 0.5, 10),
        ("bad-model", 0.0, 5),
        ("gemini-free", 0.0, 3),
    ]


def test_summary_by_provider(settings):
    rows = queries.spend_summary(settings, *NOV, "provider")
    assert brief(rows) == [("anthropic", 4.0, 7), ("deepseek", 0.5, 10), ("gemini", 0.0, 3), ("unknown", 0.0, 5)]


@pytest.mark.parametrize("group_by", ["user", "key", "model", "provider"])  # team reads its own table
def test_user_table_groupings_have_the_same_total(settings, group_by):
    rows = queries.spend_summary(settings, *NOV, group_by)
    assert sum(r["usd"] for r in rows) == 4.5
    assert sum(r["requests"] for r in rows) == 25
    assert sum(r["input_tokens"] for r in rows) == 3900


def test_last_month_and_range_bounds(settings):
    assert brief(queries.spend_summary(settings, *OCT, "user")) == [("alice@example.com", 4.0, 8), ("u2", 0.75, 7)]
    december = queries.spend_summary(settings, "2026-12-01", "2026-12-02", "model")
    assert brief(december) == [("claude-sonnet", 8.0, 1)]


def test_health_check_key_is_excluded_by_default(settings):
    keys = {r["key"] for r in queries.spend_summary(settings, *NOV, "key")}
    assert not any(HEALTH_CHECK_KEY[:10] in k for k in keys)
    everything = Settings(database_url=TEST_URL, schema=settings.schema, exclude_api_keys=())
    assert sum(r["usd"] for r in queries.spend_summary(everything, *NOV, "model")) == 104.5
    only_alice = Settings(database_url=TEST_URL, schema=settings.schema, exclude_api_keys=(HEALTH_CHECK_KEY, "k1"))
    assert brief(queries.spend_summary(only_alice, *NOV, "user")) == [("u2", 0.5, 13), ("unassigned", 0.25, 1)]


def test_model_pattern(settings):
    rows = queries.spend_summary(settings, *NOV, "user", "^CLAUDE")
    assert brief(rows) == [("alice@example.com", 3.75, 6), ("unassigned", 0.25, 1)]
    assert queries.spend_summary(settings, *NOV, "model", "no-such-model") == []


def test_daily_spend(settings):
    rows = queries.daily_spend(settings, *NOV, "^claude")
    assert [(r["day"], r["model"], r["usd"]) for r in rows] == [
        ("2026-11-02", "claude-sonnet", 1.25),
        ("2026-11-03", "claude-opus", 2.5),
        ("2026-11-06", "claude-sonnet", 0.25),
    ]
    assert len(queries.daily_spend(settings, *NOV)) == 6


def test_zero_cost_models(settings):
    assert queries.zero_cost_models(settings, *NOV) == [
        {"model": "gemini-free", "provider": "gemini", "requests": 3, "tokens": 330}
    ]
    assert queries.zero_cost_models(settings, *OCT) == []


@pytest.mark.parametrize(
    "sql",
    [
        'CREATE TABLE "{schema}".intruder (a int)',
        "INSERT INTO \"{schema}\".\"LiteLLM_UserTable\" VALUES ('x', 'x@example.com')",
        'UPDATE "{schema}"."LiteLLM_DailyUserSpend" SET spend = 0',
    ],
)
def test_writes_are_rejected(settings, sql):
    with pytest.raises(db.DatabaseError, match="read-only transaction"):
        db.fetch_all(settings, sql.format(schema=settings.schema), ())
    assert sum(r["usd"] for r in queries.spend_summary(settings, *NOV, "model")) == 4.5


def test_statement_timeout(settings):
    quick = Settings(database_url=TEST_URL, schema=settings.schema, statement_timeout_ms=100)
    with pytest.raises(db.DatabaseError, match="statement timeout"):
        db.fetch_all(quick, "SELECT pg_sleep(5)", ())


def test_teams_sharing_an_alias_are_told_apart(settings):
    add_names(settings.schema, "LiteLLM_TeamTable", [("aaaa1111-team", "Shared"), ("bbbb2222-team", "Shared")])
    add_spend(
        settings.schema,
        "LiteLLM_DailyTeamSpend",
        [
            ("aaaa1111-team", "k1", "m", "p", "2026-11-07", 0.75, 10, 1, 0, 0, 2),
            ("bbbb2222-team", "k1", "m", "p", "2026-11-08", 0.6, 10, 1, 0, 0, 3),
        ],
    )
    rows = queries.spend_summary(settings, *NOV, "team")
    assert brief(rows) == [
        ("Squad Alpha", 1.25, 4),
        ("Shared (aaaa1111)", 0.75, 2),
        ("Shared (bbbb2222)", 0.6, 3),
        ("t2", 0.5, 10),
        ("unassigned", 0.25, 1),
    ]
    assert all("_id" not in r for r in rows)


def test_users_sharing_an_email_are_told_apart(settings):
    add_names(settings.schema, "LiteLLM_UserTable", [("u3-second-id", "alice@example.com")])
    add_spend(
        settings.schema,
        "LiteLLM_DailyUserSpend",
        [("u3-second-id", "k9", "m", "p", "2026-11-07", 0.5, 10, 1, 0, 0, 1)],
    )
    keys = [r["key"] for r in queries.spend_summary(settings, *NOV, "user")]
    assert keys == ["alice@example.com (u1)", "alice@example.com (u3-secon)", "u2", "unassigned"]


def test_empty_and_null_team_ids_merge_into_one_unassigned_row(settings):
    add_spend(
        settings.schema,
        "LiteLLM_DailyTeamSpend",
        [("", "k4", "claude-sonnet", "anthropic", "2026-11-07", 0.5, 200, 20, 0, 0, 2)],
    )
    rows = queries.spend_summary(settings, *NOV, "team")
    assert brief(rows) == [("Squad Alpha", 1.25, 4), ("unassigned", 0.75, 3), ("t2", 0.5, 10)]
    assert rows[1]["input_tokens"] == 300


def test_snapshot_is_read_only_and_repeatable(settings):
    with db.snapshot(settings) as conn:
        assert conn.read_only is True
        assert conn.isolation_level == psycopg.IsolationLevel.REPEATABLE_READ
        before = queries.spend_summary(settings, *NOV, "model", conn=conn)
        add_spend(
            settings.schema,
            "LiteLLM_DailyUserSpend",
            [("u1", "k1", "claude-opus", "anthropic", "2026-11-09", 50.0, 10, 1, 0, 0, 1)],
        )
        assert queries.spend_summary(settings, *NOV, "model", conn=conn) == before
    assert sum(r["usd"] for r in queries.spend_summary(settings, *NOV, "model")) == 54.5


def test_snapshot_rejects_writes(settings):
    with pytest.raises(db.DatabaseError, match="read-only transaction"), db.snapshot(settings) as conn:
        db.fetch_all(settings, f'UPDATE "{settings.schema}"."LiteLLM_DailyUserSpend" SET spend = 0', (), conn)


def test_build_data_against_the_database(settings):
    data = export.build_data(settings, now=datetime(2026, 11, 20, tzinfo=timezone.utc))
    assert data["periods"]["history"] == {"start": "2026-08-01", "end": "2026-11-21"}

    def nov(rows):
        return [r for r in rows if NOV[0] <= r["day"] < NOV[1]]

    for group in queries.GROUP_BY:
        assert sum(r["usd"] for r in nov(data["daily"][group])) == pytest.approx(4.5), group
        assert sum(r["requests"] for r in nov(data["daily"][group])) == 25, group
    no_team = [r for r in nov(data["daily"]["team"]) if r["key"] == export.NO_TEAM_ROW]
    assert sum(r["usd"] for r in no_team) == pytest.approx(2.5)
    assert sum(r["requests"] for r in no_team) == 10
    assert {r["key"] for r in nov(data["premium_daily_by_user"])} == {"alice@example.com", "unassigned"}
    um_nov = nov(data["user_model_daily"])
    assert sum(r["usd"] for r in um_nov) == pytest.approx(4.5)
    assert sum(r["requests"] for r in um_nov) == 25
    assert {(r["user"], r["model"]) for r in um_nov if r["user"] == "alice@example.com"} == {
        ("alice@example.com", "claude-sonnet"),
        ("alice@example.com", "claude-opus"),
    }
    free = [r for r in nov(data["daily"]["model"]) if r["key"] == "gemini-free"]
    assert free and sum(r["usd"] for r in free) == 0 and sum(r["input_tokens"] for r in free) > 0
    # October is inside the history range too
    assert sum(r["usd"] for r in data["daily"]["user"] if OCT[0] <= r["day"] < OCT[1]) == pytest.approx(4.75)


@pytest.mark.parametrize("group_by", queries.GROUP_BY)
def test_spend_by_day_adds_up_to_spend_summary(settings, group_by):
    daily = queries.spend_by_day(settings, *NOV, group_by)
    assert [r["day"] for r in daily] == sorted(r["day"] for r in daily)
    assert all(NOV[0] <= r["day"] < NOV[1] for r in daily)
    per_key = {}
    for r in daily:
        acc = per_key.setdefault(r["key"], [0.0, 0])
        acc[0] += r["usd"]
        acc[1] += r["requests"]
    summary = {r["key"]: [r["usd"], r["requests"]] for r in queries.spend_summary(settings, *NOV, group_by)}
    assert per_key.keys() == summary.keys()
    for key, (usd, requests) in summary.items():
        assert per_key[key][0] == pytest.approx(usd) and per_key[key][1] == requests, key


def test_spend_by_day_keeps_shared_labels_apart(settings):
    add_names(settings.schema, "LiteLLM_UserTable", [("u3-second-id", "alice@example.com")])
    add_spend(
        settings.schema,
        "LiteLLM_DailyUserSpend",
        [("u3-second-id", "k9", "m", "p", "2026-11-07", 0.5, 10, 1, 0, 0, 1)],
    )
    keys = {r["key"] for r in queries.spend_by_day(settings, *NOV, "user")}
    assert {"alice@example.com (u1)", "alice@example.com (u3-secon)"} <= keys
    assert "alice@example.com" not in keys
