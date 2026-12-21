"""SQL over LiteLLM's daily spend tables.

The queries read ``LiteLLM_DailyUserSpend`` and ``LiteLLM_DailyTeamSpend``, which
hold one row per day, user or team, API key and model. They contain no prompt or
response text, and unlike ``LiteLLM_SpendLogs`` they are not purged by
``maximum_spend_logs_retention_period``. Names come from the ID and display-name
columns of ``LiteLLM_UserTable``, ``LiteLLM_TeamTable`` and ``LiteLLM_VerificationToken``.

Caller input never becomes SQL text: grouping columns come from a whitelist and
every value is a bound parameter.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from litellm_lens.config import Settings
from litellm_lens.db import Connection, fetch_all

MAX_PATTERN_LENGTH = 500


def _tables(schema: str) -> dict[str, str]:
    return {
        "user_spend": f'"{schema}"."LiteLLM_DailyUserSpend"',
        "team_spend": f'"{schema}"."LiteLLM_DailyTeamSpend"',
        "users": f'"{schema}"."LiteLLM_UserTable"',
        "teams": f'"{schema}"."LiteLLM_TeamTable"',
        "keys": f'"{schema}"."LiteLLM_VerificationToken"',
    }


# input_tokens is LiteLLM's prompt_tokens, which already includes the cache read and
# cache write tokens: fresh input = input - cache_read - cache_write.
METRICS = """SUM(d.spend)::float8 AS usd,
       SUM(d.prompt_tokens)::bigint AS input_tokens,
       SUM(d.cache_read_input_tokens)::bigint AS cache_read_tokens,
       SUM(d.cache_creation_input_tokens)::bigint AS cache_write_tokens,
       SUM(d.completion_tokens)::bigint AS output_tokens,
       SUM(d.api_requests)::bigint AS requests"""

GROUP_BY = ("user", "team", "key", "model", "provider")


def _source(schema: str, group_by: str) -> tuple[str, str, str | None]:
    """FROM clause, label expression and id expression for one whitelisted grouping.

    Display names (emails, team and key aliases) are not unique in LiteLLM, so rows are
    grouped by id as well; ``spend_summary`` tells apart labels that repeat.
    """
    t = _tables(schema)
    return {
        "user": (
            f"{t['user_spend']} d LEFT JOIN {t['users']} u ON u.user_id = d.user_id",
            "COALESCE(NULLIF(u.user_email, ''), NULLIF(d.user_id, ''), 'unassigned')",
            "d.user_id",
        ),
        "team": (
            f"{t['team_spend']} d LEFT JOIN {t['teams']} tm ON tm.team_id = d.team_id",
            "COALESCE(NULLIF(tm.team_alias, ''), NULLIF(d.team_id, ''), 'unassigned')",
            "d.team_id",
        ),
        "key": (
            f"{t['user_spend']} d LEFT JOIN {t['keys']} k ON k.token = d.api_key",
            "COALESCE(NULLIF(k.key_alias, ''), left(d.api_key, 10) || '...', 'no key')",
            "d.api_key",
        ),
        "model": (f"{t['user_spend']} d", "COALESCE(NULLIF(d.model, ''), 'unknown')", None),
        "provider": (f"{t['user_spend']} d", "COALESCE(NULLIF(d.custom_llm_provider, ''), 'unknown')", None),
    }[group_by]


def _distinct_labels(rows: list[dict[str, Any]], *, extra_keys: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Drop the internal id; where two ids share a label, add a short id to each.

    Labels are worked out over all ``rows`` at once, so with per-day rows a group keeps
    the same label on every day. ``extra_keys`` lists any additional grouping columns
    (such as ``model``) that should stay separate when merging duplicate labels.
    """
    ids: dict[str, set[str]] = {}
    for r in rows:
        ids.setdefault(r["key"], set()).add(str(r.get("_id") or ""))
    skip = {"key", "day", *extra_keys}
    merged: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in rows:
        rid = str(r.pop("_id", None) or "")
        same = ids[r["key"]]
        if len(same) > 1 and rid:
            # The shortest prefix (8 characters or more) that tells these ids apart.
            n = next((n for n in range(8, max(map(len, same)) + 1) if len({i[:n] for i in same}) == len(same)), None)
            r["key"] = f"{r['key']} ({rid[:n] if n else rid})"
        slot = (r.get("day"), r["key"], *(r.get(k) for k in extra_keys))
        if slot in merged:  # e.g. an empty and a NULL id, both shown as 'unassigned'
            acc = merged[slot]
            for k, v in r.items():
                if k not in skip and v is not None:
                    acc[k] = (acc.get(k) or 0) + v
        else:
            merged[slot] = r
    return sorted(
        merged.values(),
        key=lambda r: (r.get("day") or "", -(r.get("usd") or 0), r["key"], *(r.get(k) or "" for k in extra_keys)),
    )


def check_range(start_date: str, end_date: str) -> tuple[str, str]:
    """Validate a half-open [start, end) range of YYYY-MM-DD dates."""
    try:
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"dates must be YYYY-MM-DD: {exc}") from exc
    if end <= start:
        raise ValueError("end_date must be after start_date (the range is [start_date, end_date))")
    # The tables store the day as text, so compare as ISO strings.
    return start.isoformat(), end.isoformat()


def check_pattern(model_pattern: str | None) -> str | None:
    if model_pattern is None or not model_pattern.strip():
        return None
    if len(model_pattern) > MAX_PATTERN_LENGTH:
        raise ValueError(f"model_pattern must be at most {MAX_PATTERN_LENGTH} characters")
    try:
        re.compile(model_pattern, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"model_pattern is not a valid regular expression: {exc}") from exc
    return model_pattern


def _where(settings: Settings, start_date: str, end_date: str, model_pattern: str | None):
    start, end = check_range(start_date, end_date)
    pattern = check_pattern(model_pattern)
    sql = "d.date >= %s AND d.date < %s AND COALESCE(d.api_key, '') <> ALL(%s::text[])"
    params: list[Any] = [start, end, list(settings.exclude_api_keys)]
    if pattern:
        sql += " AND d.model ~* %s"
        params.append(pattern)
    return sql, tuple(params)


def _grouped(
    settings: Settings,
    start_date: str,
    end_date: str,
    group_by: str,
    model_pattern: str | None,
    conn: Connection | None,
    by_day: bool,
) -> list[dict[str, Any]]:
    if group_by not in GROUP_BY:
        raise ValueError(f"group_by must be one of: {', '.join(GROUP_BY)}")
    source, label, ident = _source(settings.schema, group_by)
    where, params = _where(settings, start_date, end_date, model_pattern)
    cols = [f"{label} AS key"] + ([f"{ident} AS _id"] if ident else [])
    if by_day:
        cols.insert(0, "d.date AS day")
    n = ", ".join(str(i) for i in range(1, len(cols) + 1))
    order = ("1, usd DESC, " + ", ".join(str(i) for i in range(2, len(cols) + 1))) if by_day else f"usd DESC, {n}"
    sql = f"SELECT {', '.join(cols)}, {METRICS} FROM {source} WHERE {where} GROUP BY {n} ORDER BY {order}"
    rows = fetch_all(settings, sql, params, conn)
    return _distinct_labels(rows) if ident else rows


def spend_summary(
    settings: Settings,
    start_date: str,
    end_date: str,
    group_by: str = "user",
    model_pattern: str | None = None,
    conn: Connection | None = None,
) -> list[dict[str, Any]]:
    """Spend, tokens and requests per user, team, key, model or provider, biggest first."""
    return _grouped(settings, start_date, end_date, group_by, model_pattern, conn, by_day=False)


def spend_by_day(
    settings: Settings,
    start_date: str,
    end_date: str,
    group_by: str = "user",
    model_pattern: str | None = None,
    conn: Connection | None = None,
) -> list[dict[str, Any]]:
    """Like ``spend_summary``, with one row per UTC day (``day``) and group, by day then spend."""
    return _grouped(settings, start_date, end_date, group_by, model_pattern, conn, by_day=True)


def spend_by_day_user_model(
    settings: Settings,
    start_date: str,
    end_date: str,
    conn: Connection | None = None,
) -> list[dict[str, Any]]:
    """Spend, tokens and requests per UTC day, user and model, by day then spend."""
    source, label, ident = _source(settings.schema, "user")
    where, params = _where(settings, start_date, end_date, None)
    sql = (
        f"SELECT d.date AS day, {label} AS key, {ident} AS _id, "
        f"COALESCE(NULLIF(d.model, ''), 'unknown') AS model, {METRICS} "
        f"FROM {source} WHERE {where} GROUP BY 1, 2, 3, 4"
    )
    rows = _distinct_labels(fetch_all(settings, sql, params, conn), extra_keys=("model",))
    return [
        {"day": r["day"], "user": r["key"], **{k: v for k, v in r.items() if k not in ("day", "key")}} for r in rows
    ]


def daily_spend(
    settings: Settings,
    start_date: str,
    end_date: str,
    model_pattern: str | None = None,
    conn: Connection | None = None,
) -> list[dict[str, Any]]:
    """Spend, tokens and requests per UTC day and model."""
    source, _, _ = _source(settings.schema, "model")
    where, params = _where(settings, start_date, end_date, model_pattern)
    sql = (
        f"SELECT d.date AS day, COALESCE(NULLIF(d.model, ''), 'unknown') AS model, {METRICS} "
        f"FROM {source} WHERE {where} GROUP BY 1, 2 ORDER BY 1, usd DESC, 2"
    )
    return fetch_all(settings, sql, params, conn)


def zero_cost_models(
    settings: Settings, start_date: str, end_date: str, conn: Connection | None = None
) -> list[dict[str, Any]]:
    """Models that used tokens but logged $0: usually a model with no price in LiteLLM."""
    source, _, _ = _source(settings.schema, "model")
    where, params = _where(settings, start_date, end_date, None)
    sql = (
        "SELECT d.model, COALESCE(NULLIF(d.custom_llm_provider, ''), 'unknown') AS provider, "
        "SUM(d.api_requests)::bigint AS requests, "
        "SUM(d.prompt_tokens + d.completion_tokens)::bigint AS tokens "
        f"FROM {source} WHERE {where} GROUP BY 1, 2 "
        "HAVING SUM(d.spend) = 0 AND SUM(d.prompt_tokens + d.completion_tokens) > 0 "
        "ORDER BY tokens DESC, 1"
    )
    return fetch_all(settings, sql, params, conn)
