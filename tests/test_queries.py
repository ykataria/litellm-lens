from __future__ import annotations

import pytest

from litellm_lens import queries
from litellm_lens.config import Settings

START, END = "2026-10-01", "2026-11-01"


@pytest.fixture
def calls(monkeypatch):
    """Capture (sql, params) instead of running the query."""
    seen: list[tuple[str, tuple]] = []

    def fake_fetch_all(settings, sql, params, conn=None):
        seen.append((sql, params))
        return []

    monkeypatch.setattr(queries, "fetch_all", fake_fetch_all)
    return seen


@pytest.mark.parametrize(
    ("start", "end"),
    [("nope", END), (START, "2026-13-01"), ("2026-02-30", END), (None, END), ("", END)],
)
def test_check_range_rejects_bad_dates(start, end):
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        queries.check_range(start, end)


@pytest.mark.parametrize("end", [START, "2026-09-30"])
def test_check_range_needs_end_after_start(end):
    with pytest.raises(ValueError, match="end_date must be after start_date"):
        queries.check_range(START, end)


def test_check_range_returns_iso_strings():
    assert queries.check_range(START, END) == (START, END)


@pytest.mark.parametrize("pattern", [None, "", "   "])
def test_check_pattern_blank_means_no_filter(pattern):
    assert queries.check_pattern(pattern) is None


def test_check_pattern_too_long():
    assert queries.check_pattern("a" * queries.MAX_PATTERN_LENGTH)
    with pytest.raises(ValueError, match="at most"):
        queries.check_pattern("a" * (queries.MAX_PATTERN_LENGTH + 1))


def test_check_pattern_bad_regex():
    with pytest.raises(ValueError, match="not a valid regular expression"):
        queries.check_pattern("claude(")


@pytest.mark.parametrize("group_by", ["users", "email", "1", "user; drop table x", ""])
def test_group_by_whitelist(calls, group_by):
    with pytest.raises(ValueError, match="group_by must be one of"):
        queries.spend_summary(Settings(), START, END, group_by)
    assert calls == []


@pytest.mark.parametrize("group_by", queries.GROUP_BY)
def test_every_group_by_builds(calls, group_by):
    queries.spend_summary(Settings(), START, END, group_by)
    ((sql, params),) = calls
    assert sql.startswith("SELECT ")
    assert " AS key, " in sql
    assert params == (START, END, ["litellm-internal-health-check"])


@pytest.mark.parametrize("group_by", ["user", "team", "key"])
def test_named_groupings_also_group_by_id(calls, group_by):
    queries.spend_summary(Settings(), START, END, group_by)
    ((sql, _),) = calls
    assert " AS _id, " in sql
    assert "GROUP BY 1, 2 ORDER BY usd DESC" in sql


@pytest.mark.parametrize("group_by", ["model", "provider"])
def test_model_and_provider_group_by_label_only(calls, group_by):
    queries.spend_summary(Settings(), START, END, group_by)
    ((sql, _),) = calls
    assert "_id" not in sql
    assert "GROUP BY 1 ORDER BY usd DESC" in sql


def run_all(settings, start, end, pattern):
    queries.spend_summary(settings, start, end, "key", pattern)
    queries.daily_spend(settings, start, end, pattern)
    queries.zero_cost_models(settings, start, end)


def test_caller_input_only_ever_in_params(calls):
    pattern = "^claude'--"
    key = "sk-secret-key';drop"
    run_all(Settings(exclude_api_keys=(key,)), START, END, pattern)
    assert len(calls) == 3
    for sql, params in calls:
        for value in (START, END, pattern, key):
            assert value not in sql
        assert params[:3] == (START, END, [key])
        assert "%s" in sql
    assert calls[0][1][3] == pattern
    assert calls[1][1][3] == pattern


def test_model_pattern_adds_case_insensitive_match(calls):
    queries.spend_summary(Settings(), START, END, "model", "^claude")
    queries.spend_summary(Settings(), START, END, "model", None)
    (with_sql, with_params), (without_sql, without_params) = calls
    assert "d.model ~* %s" in with_sql
    assert with_params[-1] == "^claude"
    assert "~*" not in without_sql
    assert len(without_params) == 3


def test_zero_cost_models_ignores_pattern(calls):
    queries.zero_cost_models(Settings(), START, END)
    ((sql, _),) = calls
    assert "~*" not in sql
    assert "HAVING SUM(d.spend) = 0" in sql


def test_no_excluded_keys_passes_empty_array(calls):
    queries.daily_spend(Settings(exclude_api_keys=()), START, END)
    assert calls[0][1] == (START, END, [])


def test_schema_is_quoted(calls):
    run_all(Settings(schema="litellm"), START, END, None)
    for sql, _ in calls:
        assert '"litellm"."LiteLLM_DailyUserSpend"' in sql
        assert '"public"' not in sql
    queries.spend_summary(Settings(schema="litellm"), START, END, "team")
    assert '"litellm"."LiteLLM_DailyTeamSpend"' in calls[-1][0]
    assert '"litellm"."LiteLLM_TeamTable"' in calls[-1][0]


@pytest.mark.parametrize(
    ("group_by", "table"),
    [
        ("user", '"public"."LiteLLM_UserTable"'),
        ("team", '"public"."LiteLLM_TeamTable"'),
        ("key", '"public"."LiteLLM_VerificationToken"'),
    ],
)
def test_label_joins(calls, group_by, table):
    queries.spend_summary(Settings(), START, END, group_by)
    assert f"LEFT JOIN {table}" in calls[0][0]


def test_invalid_input_never_queries(calls):
    with pytest.raises(ValueError):
        queries.daily_spend(Settings(), END, START)
    with pytest.raises(ValueError):
        queries.daily_spend(Settings(), START, END, "(")
    assert calls == []


@pytest.mark.parametrize("group_by", queries.GROUP_BY)
def test_connection_is_passed_through(monkeypatch, group_by):
    conn = object()
    seen = []

    def fake_fetch_all(settings, sql, params, conn=None):
        seen.append(conn)
        return []

    monkeypatch.setattr(queries, "fetch_all", fake_fetch_all)
    queries.spend_summary(Settings(), START, END, group_by, conn=conn)
    queries.daily_spend(Settings(), START, END, conn=conn)
    queries.zero_cost_models(Settings(), START, END, conn=conn)
    queries.daily_spend(Settings(), START, END)
    assert seen == [conn, conn, conn, None]


def label_row(key, rid, usd, requests=1, inp=None):
    return {"key": key, "_id": rid, "usd": usd, "requests": requests, "input_tokens": inp}


def test_distinct_labels_drops_id_and_keeps_unique_labels():
    rows = [label_row("Squad Alpha", "team-aaaa-1111", 2.0), label_row("Data", "team-bbbb-2222", 1.0)]
    out = queries._distinct_labels(rows)
    assert [r["key"] for r in out] == ["Squad Alpha", "Data"]
    assert all("_id" not in r for r in out)


def test_distinct_labels_suffixes_labels_shared_by_different_ids():
    rows = [
        label_row("Squad Alpha", "1111aaaa-team", 1.0),
        label_row("Squad Alpha", "2222bbbb-team", 3.0),
        label_row("Other", "3333cccc-team", 2.0),
    ]
    out = queries._distinct_labels(rows)
    assert [(r["key"], r["usd"]) for r in out] == [
        ("Squad Alpha (2222bbbb)", 3.0),
        ("Other", 2.0),
        ("Squad Alpha (1111aaaa)", 1.0),
    ]


def test_distinct_labels_merges_empty_and_null_ids():
    rows = [
        label_row("unassigned", "", 0.5, requests=2, inp=10),
        label_row("unassigned", None, 0.25, requests=3, inp=None),
        label_row("alice@example.com", "u1", 0.1),
    ]
    out = queries._distinct_labels(rows)
    assert out == [
        {"key": "unassigned", "usd": 0.75, "requests": 5, "input_tokens": 10},
        {"key": "alice@example.com", "usd": 0.1, "requests": 1, "input_tokens": None},
    ]


def test_spend_summary_applies_distinct_labels(monkeypatch):
    rows = [label_row("same", "id-one-xx", 1.0), label_row("same", "id-two-xx", 2.0)]
    monkeypatch.setattr(queries, "fetch_all", lambda settings, sql, params, conn=None: [dict(r) for r in rows])
    assert [r["key"] for r in queries.spend_summary(Settings(), START, END, "user")] == [
        "same (id-two-x)",
        "same (id-one-x)",
    ]


@pytest.mark.parametrize("group_by", queries.GROUP_BY)
def test_spend_by_day_groups_by_day_first(calls, group_by):
    queries.spend_by_day(Settings(), START, END, group_by)
    ((sql, params),) = calls
    assert sql.startswith("SELECT d.date AS day, ")
    named = group_by in ("user", "team", "key")
    assert ("GROUP BY 1, 2, 3 ORDER BY 1, usd DESC, 2, 3" if named else "GROUP BY 1, 2 ORDER BY 1, usd DESC, 2") in sql
    assert params == (START, END, ["litellm-internal-health-check"])


def test_spend_by_day_checks_input(calls):
    with pytest.raises(ValueError, match="group_by must be one of"):
        queries.spend_by_day(Settings(), START, END, "day")
    with pytest.raises(ValueError, match="end_date must be after"):
        queries.spend_by_day(Settings(), END, START)
    assert calls == []


def test_spend_by_day_labels_are_the_same_on_every_day(monkeypatch):
    """A label shared by two ids gets its suffix on every day, even a day only one id was active."""
    rows = [
        {"day": "2026-10-02", **label_row("same", "id-one-xx", 1.0)},
        {"day": "2026-10-01", **label_row("same", "id-one-xx", 1.0)},
        {"day": "2026-10-02", **label_row("same", "id-two-xx", 2.0)},
        {"day": "2026-10-01", **label_row("unassigned", "", 0.5)},
        {"day": "2026-10-01", **label_row("unassigned", None, 0.25)},
    ]
    monkeypatch.setattr(queries, "fetch_all", lambda settings, sql, params, conn=None: [dict(r) for r in rows])
    out = queries.spend_by_day(Settings(), START, END, "user")
    assert [(r["day"], r["key"], r["usd"]) for r in out] == [
        ("2026-10-01", "same (id-one-x)", 1.0),
        ("2026-10-01", "unassigned", 0.75),
        ("2026-10-02", "same (id-two-x)", 2.0),
        ("2026-10-02", "same (id-one-x)", 1.0),
    ]


def test_spend_by_day_user_model_sql_and_params(calls):
    queries.spend_by_day_user_model(Settings(), START, END)
    ((sql, params),) = calls
    assert sql.startswith("SELECT d.date AS day, ")
    assert " AS model, " in sql
    assert sql.endswith("GROUP BY 1, 2, 3, 4")
    assert params == (START, END, ["litellm-internal-health-check"])


def test_spend_by_day_user_model_keeps_shared_user_labels_and_models_apart(monkeypatch):
    rows = [
        {"day": "2026-10-01", "model": "claude-opus", **label_row("same", "id-one-xx", 2.0)},
        {"day": "2026-10-01", "model": "claude-sonnet", **label_row("same", "id-one-xx", 1.0)},
        {"day": "2026-10-02", "model": "claude-opus", **label_row("same", "id-two-xx", 3.0)},
        {"day": "2026-10-01", "model": "claude-sonnet", **label_row("unassigned", "", 0.5, requests=2)},
        {"day": "2026-10-01", "model": "claude-sonnet", **label_row("unassigned", None, 0.25, requests=3)},
    ]
    monkeypatch.setattr(queries, "fetch_all", lambda settings, sql, params, conn=None: [dict(r) for r in rows])
    out = queries.spend_by_day_user_model(Settings(), START, END)
    assert [(r["day"], r["user"], r["model"], r["usd"], r["requests"]) for r in out] == [
        ("2026-10-01", "same (id-one-x)", "claude-opus", 2.0, 1),
        ("2026-10-01", "same (id-one-x)", "claude-sonnet", 1.0, 1),
        ("2026-10-01", "unassigned", "claude-sonnet", 0.75, 5),
        ("2026-10-02", "same (id-two-x)", "claude-opus", 3.0, 1),
    ]
    assert all("key" not in r and "_id" not in r for r in out)
