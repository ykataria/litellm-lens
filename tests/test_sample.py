from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest
from contract import METRICS, assert_contract

from litellm_lens.config import Settings
from litellm_lens.export import NO_TEAM_ROW, OTHER_MODELS_ROW, USER_MODEL_TOP, to_json
from litellm_lens.queries import GROUP_BY
from litellm_lens.sample import MODELS, USERS, build_sample

# Late in the month, so the occasional unpriced-model request has had time to show up.
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
UNPRICED = [m for m, (_, prices, _) in MODELS.items() if not any(prices)]
# Months, the whole history, and one day: any range the page can pick must add up.
RANGES = [
    ("2026-11-01", "2026-12-01"),
    ("2026-10-01", "2026-11-01"),
    ("2026-08-01", "2026-11-21"),
    ("2026-10-14", "2026-10-15"),
]


@pytest.fixture(scope="module")
def data():
    return build_sample(Settings(), now=NOW)


def within(rows, rng):
    return [r for r in rows if rng[0] <= r["day"] < rng[1]]


def totals(rows):
    return {m: sum(r[m] for r in rows) for m in METRICS}


def by_key(rows):
    out = {}
    for r in rows:
        acc = out.setdefault(r["key"], dict.fromkeys(METRICS, 0))
        for m in METRICS:
            acc[m] += r[m]
    return out


def test_contract(data):
    assert_contract(data)
    assert data["meta"]["sample"] is True
    assert data["generated_at"] == "2026-11-20T12:00:00Z"
    assert data["periods"]["this_month"] == {"start": "2026-11-01", "end": "2026-12-01"}
    assert data["periods"]["history"] == {"start": "2026-08-01", "end": "2026-11-21"}
    assert min(r["day"] for r in data["daily"]["model"]) == "2026-08-01"
    assert max(r["day"] for r in data["daily"]["model"]) == "2026-11-20"


def test_history_follows_the_setting():
    data = build_sample(Settings(history_months=1), now=NOW)
    assert data["periods"]["history"] == {"start": "2026-10-01", "end": "2026-11-21"}
    assert min(r["day"] for r in data["daily"]["user"]) == "2026-10-01"


def test_deterministic(data):
    assert build_sample(Settings(), now=NOW) == data
    assert build_sample(Settings(), now=NOW, seed=8) != data


def test_json_round_trip(data):
    assert json.loads(to_json(data)) == data


@pytest.mark.parametrize("rng", RANGES)
def test_groups_agree(data, rng):
    by_group = {g: totals(within(data["daily"][g], rng)) for g in GROUP_BY}
    reference = by_group["model"]
    assert reference["requests"] > 0
    for group, t in by_group.items():
        assert t["requests"] == reference["requests"], group
        assert t["usd"] == pytest.approx(reference["usd"], abs=1e-4), group
        assert t["input_tokens"] == reference["input_tokens"], group


def test_one_row_per_day_and_key(data):
    for rows in [*data["daily"].values(), data["premium_daily_by_user"]]:
        slots = [(r["day"], r["key"]) for r in rows]
        assert len(slots) == len(set(slots))


@pytest.mark.parametrize("rng", RANGES[:3])
def test_premium_is_premium_only_and_within_user_totals(data, rng):
    premium = re.compile(Settings().premium.pattern, re.IGNORECASE)
    models = within(data["daily"]["model"], rng)
    premium_total = totals([r for r in models if premium.search(r["key"])])
    assert totals(within(data["premium_daily_by_user"], rng))["requests"] == premium_total["requests"]

    users = by_key(within(data["daily"]["user"], rng))
    for key, r in by_key(within(data["premium_daily_by_user"], rng)).items():
        assert r["usd"] <= users[key]["usd"] + 1e-6
        assert r["requests"] <= users[key]["requests"]


def test_unpriced_model_shows_tokens_at_no_cost(data):
    assert UNPRICED
    models = by_key(within(data["daily"]["model"], RANGES[0]))
    for m in UNPRICED:
        assert models[m]["usd"] == 0
        assert models[m]["input_tokens"] + models[m]["output_tokens"] > 0 and models[m]["requests"] > 0


def test_some_user_has_poor_premium_caching(data):
    """The dashboard flags users under 50% cache-read share on premium models."""
    shares = {
        k: r["cache_read_tokens"] / r["input_tokens"]
        for k, r in by_key(within(data["premium_daily_by_user"], RANGES[0])).items()
        if r["input_tokens"]
    }
    assert min(shares.values()) < 0.5
    assert max(shares.values()) > 0.5


def test_names_are_invented(data):
    emails = {r["key"] for r in data["daily"]["user"] if "@" in r["key"]}
    assert emails
    assert all(e.endswith("@example.com") for e in emails)


@pytest.mark.parametrize("rng", RANGES)
def test_user_model_daily_matches_users_and_models(data, rng):
    um = within(data["user_model_daily"], rng)
    slots = [(r["day"], r["user"], r["model"]) for r in um]
    assert len(slots) == len(set(slots))

    by_user = {}
    by_model = {}
    for r in um:
        for bucket, k in ((by_user, r["user"]), (by_model, r["model"])):
            acc = bucket.setdefault(k, dict.fromkeys(METRICS, 0))
            for m in METRICS:
                acc[m] += r[m]

    users = by_key(within(data["daily"]["user"], rng))
    models = by_key(within(data["daily"]["model"], rng))
    assert by_user.keys() == users.keys()
    for k, u in users.items():
        assert by_user[k]["usd"] == pytest.approx(u["usd"], abs=1e-4)
        assert by_user[k]["requests"] == u["requests"]
    # Models past each user's top USER_MODEL_TOP fold into one row, so per model it is at most the total.
    assert by_model.keys() - {OTHER_MODELS_ROW} <= models.keys()
    for k, m in by_model.items():
        if k != OTHER_MODELS_ROW:
            assert m["usd"] <= models[k]["usd"] + 1e-4
            assert m["requests"] <= models[k]["requests"]
    assert sum(m["requests"] for m in by_model.values()) == sum(m["requests"] for m in models.values())
    per_user_month = {}
    for r in um:
        per_user_month.setdefault((r["user"], r["day"][:7]), set()).add(r["model"])
    assert all(len(ms - {OTHER_MODELS_ROW}) <= USER_MODEL_TOP for ms in per_user_month.values())


@pytest.mark.parametrize("rng", RANGES)
def test_users_without_a_team_show_as_no_team(data, rng):
    """Like LiteLLM, the sample writes no team row for them; "(no team)" closes the gap."""
    teamless = {u for u, (team, *_) in USERS.items() if team is None}
    assert teamless
    teams, users = by_key(within(data["daily"]["team"], rng)), by_key(within(data["daily"]["user"], rng))
    assert teams[NO_TEAM_ROW]["usd"] > 0 and teams[NO_TEAM_ROW]["requests"] > 0
    assert teams[NO_TEAM_ROW]["requests"] == sum(users[u]["requests"] for u in teamless if u in users)
    assert totals(teams.values())["requests"] == totals(users.values())["requests"]
    assert totals(teams.values())["usd"] == pytest.approx(totals(users.values())["usd"], abs=1e-4)
