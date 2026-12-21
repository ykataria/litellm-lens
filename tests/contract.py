"""Shape checks for the dashboard data, shared by the export and sample tests."""

from __future__ import annotations

from datetime import date, datetime

from litellm_lens.export import DATA_VERSION
from litellm_lens.queries import GROUP_BY

MONTHS = ("this_month", "last_month")
METRICS = ("usd", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "requests")


def assert_contract(data: dict) -> None:
    assert set(data) >= {
        "version",
        "generated_at",
        "meta",
        "periods",
        "daily",
        "premium_daily_by_user",
        "user_model_daily",
    }
    assert data["version"] == DATA_VERSION
    datetime.strptime(data["generated_at"], "%Y-%m-%dT%H:%M:%SZ")

    meta = data["meta"]
    assert set(meta["model_groups"]) == {"premium", "flagship", "savings"}
    for group in meta["model_groups"].values():
        assert set(group) == {"label", "pattern"}
    assert set(meta["reference_prices"]) == {"model", "input", "cache_write", "cache_read", "output"}
    assert isinstance(meta["history_months"], int) and meta["history_months"] >= 1

    assert set(data["periods"]) == {*MONTHS, "history"}
    for period in data["periods"].values():
        assert date.fromisoformat(period["start"]) < date.fromisoformat(period["end"])
    start, end = data["periods"]["history"]["start"], data["periods"]["history"]["end"]

    assert set(data["daily"]) == set(GROUP_BY)
    for rows in [*data["daily"].values(), data["premium_daily_by_user"]]:
        for row in rows:
            assert set(row) >= {"day", "key", *METRICS}
            date.fromisoformat(row["day"])
            assert start <= row["day"] < end
        assert [r["day"] for r in rows] == sorted(r["day"] for r in rows)

    for row in data["user_model_daily"]:
        assert set(row) >= {"day", "user", "model", *METRICS}
        date.fromisoformat(row["day"])
        assert start <= row["day"] < end
    assert [r["day"] for r in data["user_model_daily"]] == sorted(r["day"] for r in data["user_model_daily"])
