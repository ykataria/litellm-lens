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
        "summary",
        "premium_by_user",
        "daily",
        "zero_cost_models",
    }
    assert data["version"] == DATA_VERSION
    datetime.strptime(data["generated_at"], "%Y-%m-%dT%H:%M:%SZ")

    meta = data["meta"]
    assert set(meta["model_groups"]) == {"premium", "flagship", "savings"}
    for group in meta["model_groups"].values():
        assert set(group) == {"label", "pattern"}
    assert set(meta["reference_prices"]) == {"model", "input", "cache_write", "cache_read", "output"}

    assert set(data["periods"]) == {*MONTHS, "daily"}
    for period in data["periods"].values():
        assert date.fromisoformat(period["start"]) < date.fromisoformat(period["end"])

    assert set(data["summary"]) == set(MONTHS)
    for month in MONTHS:
        assert set(data["summary"][month]) == set(GROUP_BY)
        for rows in data["summary"][month].values():
            for row in rows:
                assert set(row) >= {"key", *METRICS}
        for row in data["premium_by_user"][month]:
            assert set(row) >= {"key", *METRICS}
        for row in data["zero_cost_models"][month]:
            assert set(row) >= {"model", "provider", "requests", "tokens"}

    for row in data["daily"]:
        assert set(row) >= {"day", "model", *METRICS}
