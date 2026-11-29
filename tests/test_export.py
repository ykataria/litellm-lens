from __future__ import annotations

import json
import math
from contextlib import contextmanager
from datetime import date, datetime, timezone

import pytest
from contract import assert_contract

from litellm_lens import export, queries
from litellm_lens.config import ModelGroup, Settings

NOW = datetime(2026, 11, 20, 12, 30, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("d", "months", "expected"),
    [
        (date(2026, 11, 20), 0, date(2026, 11, 1)),
        (date(2026, 11, 20), 1, date(2026, 12, 1)),
        (date(2026, 12, 31), 1, date(2027, 1, 1)),
        (date(2026, 1, 15), -1, date(2025, 12, 1)),
        (date(2026, 3, 1), -14, date(2025, 1, 1)),
        (date(2026, 3, 1), 22, date(2028, 1, 1)),
    ],
)
def test_month_add(d, months, expected):
    assert export.month_add(d, months) == expected


def test_periods_for_january():
    p = export.periods_for(date(2026, 1, 10))
    assert p["this_month"] == (date(2026, 1, 1), date(2026, 2, 1))
    assert p["last_month"] == (date(2025, 12, 1), date(2026, 1, 1))
    assert p["daily"] == (date(2025, 12, 1), date(2026, 1, 11))


def test_periods_for_december():
    p = export.periods_for(date(2026, 12, 5))
    assert p["this_month"] == (date(2026, 12, 1), date(2027, 1, 1))
    assert p["last_month"] == (date(2026, 11, 1), date(2026, 12, 1))


def test_periods_for_last_day_of_month():
    p = export.periods_for(date(2026, 2, 28))
    assert p["this_month"] == (date(2026, 2, 1), date(2026, 3, 1))
    assert p["daily"] == (date(2026, 1, 1), date(2026, 3, 1))


def row(key, usd=0.0, inp=0, out=0, requests=0):
    return {
        "key": key,
        "usd": usd,
        "input_tokens": inp,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "output_tokens": out,
        "requests": requests,
    }


def test_tidy_rounds_and_trims():
    (r,) = export.tidy([row("  alice@example.com ", usd=1.23456789, inp=10, requests=1)])
    assert r["key"] == "alice@example.com"
    assert r["usd"] == 1.234568
    assert r["input_tokens"] == 10


def test_tidy_folds_failed_summary_rows():
    rows = [row("a", usd=2.0, inp=5, requests=3), row("bad-key", requests=4), row("bad-model", requests=None)]
    rows.append(row("ghost", requests=2))
    out = export.tidy(rows)
    assert [r["key"] for r in out] == ["a", export.NO_TOKENS_ROW]
    folded = out[-1]
    assert folded["requests"] == 6
    assert folded["usd"] == 0 and folded["input_tokens"] == 0 and folded["output_tokens"] == 0
    assert set(folded) == set(rows[0])
    assert sum(r["requests"] for r in out) == 9


def test_tidy_keeps_rows_with_tokens_but_no_spend():
    out = export.tidy([row("unpriced", inp=100, requests=1), row("output-only", out=5, requests=1)])
    assert [r["key"] for r in out] == ["unpriced", "output-only"]


def test_tidy_drops_failed_daily_rows():
    daily = [
        {"day": "2026-11-01", "model": "m", "usd": 1.0, "input_tokens": 1, "output_tokens": 1, "requests": 1},
        {"day": "2026-11-01", "model": "bad", "usd": 0.0, "input_tokens": 0, "output_tokens": 0, "requests": 7},
    ]
    assert [r["model"] for r in export.tidy(daily)] == ["m"]


def test_tidy_empty():
    assert export.tidy([]) == []


def test_to_json_escapes_lt_and_round_trips():
    data = {"name": "</script><script>alert(1)</script>", "rows": [{"a": 1}, {"a": 2}]}
    text = export.to_json(data)
    assert "<" not in text
    assert "\\u003c/script>" in text
    assert json.loads(text) == data
    assert "},\n{" in text


def test_to_json_leaves_string_values_alone():
    data = {"rows": [{"key": "odd},{alias"}, {"key": "x:[{y"}]}
    assert json.loads(export.to_json(data)) == data


def test_with_data_inlines_a_dict():
    page = export.with_data(export.template(), {"version": 1, "x": "<b>"})
    block = page.split('<script type="application/json" id="spend-data">', 1)[1].split("</script>", 1)[0]
    assert json.loads(block) == {"version": 1, "x": "<b>"}


def test_with_data_none_makes_the_page_load_data_json():
    page = export.with_data(export.template(), None)
    block = page.split('<script type="application/json" id="spend-data">', 1)[1].split("</script>", 1)[0]
    assert block.strip() == "null"


def test_with_data_replaces_only_the_block():
    page = 'a<script type="application/json" id="spend-data">old</script>b'
    assert export.with_data(page, {"k": 1}) == 'a<script type="application/json" id="spend-data">\n{"k":1}\n</script>b'


def test_with_data_needs_the_block():
    with pytest.raises(ValueError, match="spend-data"):
        export.with_data("<p>no block</p>", {})


def test_as_document_puts_title_and_style_in_head():
    doc = export.as_document(export.template())
    head, body = doc.split("</head>", 1)
    assert doc.startswith("<!doctype html>")
    assert "<title>" in head and "<style>" in head and "</style>" in head
    assert '<meta charset="utf-8">' in head
    assert "<title>" not in body and "<style>" not in body
    assert 'id="spend-data"' in body
    assert body.rstrip().endswith("</html>")


def test_as_document_without_style():
    doc = export.as_document("<p>hi</p>")
    assert "<body>\n<p>hi</p>\n</body>" in doc


def test_write_file(tmp_path):
    path = export.write_file(tmp_path / "nested" / "dash.html", {"version": 1})
    text = path.read_text(encoding="utf-8")
    assert text.startswith("<!doctype html>")
    assert '{"version":1}' in text


def test_write_file_fragment(tmp_path):
    text = export.write_file(tmp_path / "dash.html", {"version": 1}, fragment=True).read_text(encoding="utf-8")
    assert text.startswith("<title>")
    assert "<!doctype" not in text and "<head>" not in text


@pytest.mark.parametrize("fragment", [False, True])
def test_write_site(tmp_path, fragment):
    index, data_path = export.write_site(tmp_path / "site", {"version": 1, "rows": [{"a": 1}]}, fragment=fragment)
    assert index == tmp_path / "site" / "index.html"
    assert data_path == tmp_path / "site" / "data.json"
    page = index.read_text(encoding="utf-8")
    assert page.startswith("<title>" if fragment else "<!doctype html>")
    assert "\nnull\n" in page
    assert json.loads(data_path.read_text(encoding="utf-8")) == {"version": 1, "rows": [{"a": 1}]}


def test_meta_reports_groups_and_prices():
    s = Settings(exclude_api_keys=("a", "b"), premium=ModelGroup("GPT", "^gpt"))
    m = export.meta(s)
    assert m["excluded_api_keys"] == 2
    assert m["model_groups"]["premium"] == {"label": "GPT", "pattern": "^gpt"}
    assert m["reference_prices"]["model"] == s.reference.model


class FakeSnapshot:
    """Stands in for ``db.snapshot``: no database, and it counts how often it is opened."""

    def __init__(self):
        self.conn = object()
        self.entered = 0

    @contextmanager
    def __call__(self, settings):
        self.entered += 1
        yield self.conn


@pytest.fixture
def fake_snapshot(monkeypatch):
    snap = FakeSnapshot()
    monkeypatch.setattr(export, "snapshot", snap)
    return snap


@pytest.fixture
def fake_queries(monkeypatch, fake_snapshot):
    """Replace the three queries; record the arguments of each call."""
    seen = []

    def summary(settings, start, end, group_by="user", model_pattern=None, conn=None):
        assert conn is fake_snapshot.conn
        seen.append(("summary", start, end, group_by, model_pattern))
        return [row(f" {group_by}-1 ", usd=1.0000004, inp=10, requests=1), row("failed", requests=2)]

    def daily(settings, start, end, model_pattern=None, conn=None):
        assert conn is fake_snapshot.conn
        seen.append(("daily", start, end))
        return [{"day": start, "model": "m", **row("x", usd=1.0, inp=1, requests=1)}]

    def zero(settings, start, end, conn=None):
        assert conn is fake_snapshot.conn
        seen.append(("zero", start, end))
        return [{"model": "free", "provider": "p", "requests": 1, "tokens": 9}]

    monkeypatch.setattr(queries, "spend_summary", summary)
    monkeypatch.setattr(queries, "daily_spend", daily)
    monkeypatch.setattr(queries, "zero_cost_models", zero)
    return seen


def test_build_data(fake_queries):
    data = export.build_data(Settings(), now=NOW)
    assert_contract(data)
    assert data["generated_at"] == "2026-11-20T12:30:00Z"
    assert data["periods"] == {
        "this_month": {"start": "2026-11-01", "end": "2026-12-01"},
        "last_month": {"start": "2026-10-01", "end": "2026-11-01"},
        "daily": {"start": "2026-10-01", "end": "2026-11-21"},
    }
    users = data["summary"]["this_month"]["user"]
    assert users[0]["key"] == "user-1" and users[0]["usd"] == 1.0
    assert users[-1] == {**row(export.NO_TOKENS_ROW), "requests": 2}
    assert data["zero_cost_models"]["last_month"][0]["model"] == "free"

    premium_calls = [c for c in fake_queries if c[0] == "summary" and c[4]]
    assert premium_calls == [
        ("summary", "2026-11-01", "2026-12-01", "user", "claude"),
        ("summary", "2026-10-01", "2026-11-01", "user", "claude"),
    ]
    assert ("daily", "2026-10-01", "2026-11-21") in fake_queries
    assert len([c for c in fake_queries if c[0] == "summary"]) == 2 * len(queries.GROUP_BY) + 2


def test_build_data_is_json_serializable(fake_queries):
    data = export.build_data(Settings(), now=NOW)
    assert json.loads(export.to_json(data)) == data


def test_build_data_runs_every_query_in_one_snapshot(monkeypatch, fake_snapshot):
    """The real query functions, with only the database call faked."""
    conns = []

    def fake_fetch_all(settings, sql, params, conn=None):
        conns.append(conn)
        return []

    monkeypatch.setattr(queries, "fetch_all", fake_fetch_all)
    export.build_data(Settings(), now=NOW)
    assert fake_snapshot.entered == 1
    # summary per month and grouping, premium per month, daily once, zero-cost per month
    assert len(conns) == 2 * len(queries.GROUP_BY) + 2 + 1 + 2
    assert all(c is fake_snapshot.conn for c in conns)


def test_build_data_adds_no_team_row(monkeypatch, fake_snapshot):
    def summary(settings, start, end, group_by="user", model_pattern=None, conn=None):
        if group_by == "team":
            return [row("Squad Alpha", usd=1.0, inp=10, requests=1)]
        return [row(f"{group_by}-1", usd=3.0, inp=30, requests=4)]

    monkeypatch.setattr(queries, "spend_summary", summary)
    monkeypatch.setattr(queries, "daily_spend", lambda *a, **k: [])
    monkeypatch.setattr(queries, "zero_cost_models", lambda *a, **k: [])
    data = export.build_data(Settings(), now=NOW)
    for month in ("this_month", "last_month"):
        teams = data["summary"][month]["team"]
        assert [r["key"] for r in teams] == [export.NO_TEAM_ROW, "Squad Alpha"]
        assert teams[0]["usd"] == 2.0 and teams[0]["requests"] == 3 and teams[0]["input_tokens"] == 20
    assert data["premium_by_user"]["this_month"][0]["key"] == "user-1"


def test_add_no_team_adds_the_gap():
    summary = {
        "user": [row("a", usd=2.5, inp=100, out=10, requests=5), row("b", usd=1.0, inp=50, requests=2)],
        "team": [row("Squad", usd=3.0, inp=120, out=10, requests=6)],
    }
    export.add_no_team(summary)
    assert summary["team"][-1] == {**row(export.NO_TEAM_ROW, usd=0.5, inp=30, requests=1)}
    assert sum(r["usd"] for r in summary["team"]) == pytest.approx(3.5)
    assert sum(r["requests"] for r in summary["team"]) == 7


def test_add_no_team_sorts_by_spend():
    summary = {"user": [row("a", usd=10.0, requests=3)], "team": [row("Small", usd=1.0, requests=1)]}
    export.add_no_team(summary)
    assert [r["key"] for r in summary["team"]] == [export.NO_TEAM_ROW, "Small"]


def test_add_no_team_not_added_when_totals_match():
    summary = {"user": [row("a", usd=2.0, inp=10, requests=3)], "team": [row("Squad", usd=2.0, inp=10, requests=3)]}
    export.add_no_team(summary)
    assert [r["key"] for r in summary["team"]] == ["Squad"]


def test_add_no_team_ignores_float_noise():
    users = [row(f"u{i}", usd=0.1, inp=1, requests=1) for i in range(10)]
    summary = {"user": users, "team": [row("Squad", usd=1.0 + 1e-9, inp=10, requests=10)]}
    export.add_no_team(summary)
    assert [r["key"] for r in summary["team"]] == ["Squad"]


def test_add_no_team_without_team_view():
    summary = {"user": [row("a", usd=2.0, requests=1)]}
    export.add_no_team(summary)
    assert summary == {"user": [row("a", usd=2.0, requests=1)]}


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_to_json_rejects_non_finite_numbers(bad):
    with pytest.raises(ValueError):
        export.to_json({"rows": [{"usd": bad}]})


def test_write_is_atomic_and_replaces_content(tmp_path):
    path = tmp_path / "site" / "data.json"
    export._write(path, "old")
    export._write(path, "new")
    assert path.read_text(encoding="utf-8") == "new"
    assert sorted(p.name for p in path.parent.iterdir()) == ["data.json"]
    assert path.stat().st_mode & 0o777 == 0o644


def test_failed_write_keeps_old_file_and_no_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "dash.html"
    export._write(path, "old")

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(export.os, "replace", broken_replace)
    with pytest.raises(OSError, match="disk full"):
        export._write(path, "new")
    assert path.read_text(encoding="utf-8") == "old"
    assert [p.name for p in tmp_path.iterdir()] == ["dash.html"]
