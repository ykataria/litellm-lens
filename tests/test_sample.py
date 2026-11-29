from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest
from contract import METRICS, MONTHS, assert_contract

from litellm_lens.config import Settings
from litellm_lens.export import NO_TEAM_ROW, to_json
from litellm_lens.queries import GROUP_BY
from litellm_lens.sample import MODELS, USERS, build_sample

# Late in the month, so the occasional unpriced-model request has had time to show up.
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
UNPRICED = [m for m, (_, prices, _) in MODELS.items() if not any(prices)]


@pytest.fixture(scope="module")
def data():
    return build_sample(Settings(), now=NOW)


def totals(rows):
    return {m: sum(r[m] for r in rows) for m in METRICS}


def test_contract(data):
    assert_contract(data)
    assert data["meta"]["sample"] is True
    assert data["generated_at"] == "2026-11-20T12:00:00Z"
    assert data["periods"]["this_month"] == {"start": "2026-11-01", "end": "2026-12-01"}


def test_deterministic(data):
    assert build_sample(Settings(), now=NOW) == data
    assert build_sample(Settings(), now=NOW, seed=8) != data


def test_json_round_trip(data):
    assert json.loads(to_json(data)) == data


@pytest.mark.parametrize("month", MONTHS)
def test_groups_agree(data, month):
    by_group = {g: totals(data["summary"][month][g]) for g in GROUP_BY}
    reference = by_group["model"]
    assert reference["requests"] > 0
    for group, t in by_group.items():
        assert t["requests"] == reference["requests"], group
        assert t["usd"] == pytest.approx(reference["usd"], abs=1e-4), group
        assert t["input_tokens"] == reference["input_tokens"], group


@pytest.mark.parametrize("month", MONTHS)
def test_daily_rows_add_up_to_the_month(data, month):
    period = data["periods"][month]
    days = [r for r in data["daily"] if period["start"] <= r["day"] < period["end"]]
    month_total = totals(data["summary"][month]["model"])
    assert totals(days)["requests"] == month_total["requests"]
    assert totals(days)["usd"] == pytest.approx(month_total["usd"], abs=1e-3)


@pytest.mark.parametrize("month", MONTHS)
def test_premium_by_user_is_premium_only_and_within_user_totals(data, month):
    premium = re.compile(Settings().premium.pattern, re.IGNORECASE)
    models = data["summary"][month]["model"]
    premium_total = totals([r for r in models if premium.search(r["key"])])
    assert totals(data["premium_by_user"][month])["requests"] == premium_total["requests"]

    users = {r["key"]: r for r in data["summary"][month]["user"]}
    for r in data["premium_by_user"][month]:
        assert r["usd"] <= users[r["key"]]["usd"] + 1e-6
        assert r["requests"] <= users[r["key"]]["requests"]


def test_unpriced_model_is_reported(data):
    assert UNPRICED
    reported = {z["model"] for z in data["zero_cost_models"]["this_month"]}
    assert set(UNPRICED) <= reported
    for z in data["zero_cost_models"]["this_month"]:
        assert z["tokens"] > 0 and z["requests"] > 0


def test_some_user_has_poor_premium_caching(data):
    """The dashboard flags users under 50% cache-read share on premium models."""
    shares = {
        r["key"]: r["cache_read_tokens"] / r["input_tokens"]
        for r in data["premium_by_user"]["this_month"]
        if r["input_tokens"]
    }
    assert min(shares.values()) < 0.5
    assert max(shares.values()) > 0.5


def test_names_are_invented(data):
    emails = {r["key"] for r in data["summary"]["this_month"]["user"] if "@" in r["key"]}
    assert emails
    assert all(e.endswith("@example.com") for e in emails)


@pytest.mark.parametrize("month", MONTHS)
def test_users_without_a_team_show_as_no_team(data, month):
    """Like LiteLLM, the sample writes no team row for them; "(no team)" closes the gap."""
    teamless = {u for u, (team, *_) in USERS.items() if team is None}
    assert teamless
    teams = {r["key"]: r for r in data["summary"][month]["team"]}
    assert teams[NO_TEAM_ROW]["usd"] > 0 and teams[NO_TEAM_ROW]["requests"] > 0
    users = {r["key"]: r for r in data["summary"][month]["user"]}
    assert teams[NO_TEAM_ROW]["requests"] == sum(users[u]["requests"] for u in teamless)
    assert totals(teams.values())["requests"] == totals(users.values())["requests"]
    assert totals(teams.values())["usd"] == pytest.approx(totals(users.values())["usd"], abs=1e-4)
