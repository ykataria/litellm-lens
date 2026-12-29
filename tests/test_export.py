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
    assert p["history"] == (date(2025, 10, 1), date(2026, 1, 11))


@pytest.mark.parametrize(("months", "start"), [(1, date(2026, 10, 1)), (6, date(2026, 5, 1)), (24, date(2024, 11, 1))])
def test_periods_for_history_months(months, start):
    assert export.periods_for(date(2026, 11, 20), months)["history"] == (start, date(2026, 11, 21))


def test_periods_for_december():
    p = export.periods_for(date(2026, 12, 5))
    assert p["this_month"] == (date(2026, 12, 1), date(2027, 1, 1))
    assert p["last_month"] == (date(2026, 11, 1), date(2026, 12, 1))


def test_periods_for_last_day_of_month():
    p = export.periods_for(date(2026, 2, 28))
    assert p["this_month"] == (date(2026, 2, 1), date(2026, 3, 1))
    assert p["history"] == (date(2025, 11, 1), date(2026, 3, 1))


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


def test_tidy_folds_failed_rows_per_day():
    rows = [
        {"day": "2026-11-01", **row("a", usd=1.0, inp=1, requests=1)},
        {"day": "2026-11-01", **row("bad", requests=2)},
        {"day": "2026-11-02", **row("b", usd=2.0, inp=1, requests=1)},
        {"day": "2026-11-02", **row("bad", requests=3)},
        {"day": "2026-11-02", **row("worse", requests=4)},
    ]
    out = export.tidy(rows)
    assert [(r["day"], r["key"], r["requests"]) for r in out] == [
        ("2026-11-01", "a", 1),
        ("2026-11-01", export.NO_TOKENS_ROW, 2),
        ("2026-11-02", "b", 1),
        ("2026-11-02", export.NO_TOKENS_ROW, 7),
    ]
    assert set(out[1]) == set(rows[0])


def test_cap_models_keeps_top_models_per_user_and_folds_the_rest():
    def row(day, user, model, usd, requests=1):
        return {
            "day": day,
            "user": user,
            "model": model,
            **dict.fromkeys(export.METRICS, 0),
            "usd": usd,
            "requests": requests,
        }

    rows = [
        row("2026-11-01", "a", "m1", 5.0),
        row("2026-11-01", "a", "m2", 3.0),
        row("2026-11-01", "a", "m3", 0.5, requests=2),
        row("2026-11-02", "a", "m3", 0.25, requests=3),
        row("2026-11-02", "a", "m4", 0.125, requests=4),
        row("2026-11-01", "b", "m3", 1.0),
    ]
    out = export.cap_models(rows, top=2)
    assert [(r["day"], r["user"], r["model"], r["usd"], r["requests"]) for r in out] == [
        ("2026-11-01", "a", "m1", 5.0, 1),
        ("2026-11-01", "a", "m2", 3.0, 1),
        ("2026-11-01", "b", "m3", 1.0, 1),
        ("2026-11-01", "a", export.OTHER_MODELS_ROW, 0.5, 2),
        ("2026-11-02", "a", export.OTHER_MODELS_ROW, 0.375, 7),
    ]


def test_cap_models_ranks_per_month_so_new_models_are_kept():
    def row(day, user, model, usd, inp=0, requests=1):
        return {
            "day": day,
            "user": user,
            "model": model,
            **dict.fromkeys(export.METRICS, 0),
            "usd": usd,
            "input_tokens": inp,
            "requests": requests,
        }

    rows = [
        # Retired high-spend models in October
        row("2026-10-05", "a", "old-1", 100.0),
        row("2026-10-05", "a", "old-2", 80.0),
        row("2026-10-05", "a", "old-3", 50.0),
        # Newly enabled models in November (including an unpriced model with tokens)
        row("2026-11-28", "a", "new-sonnet", 4.0, inp=1000),
        row("2026-11-28", "a", "new-unpriced", 0.0, inp=5000),
    ]
    out = export.cap_models(rows, top=2)
    nov = [(r["model"], r["usd"], r["input_tokens"]) for r in out if r["day"].startswith("2026-11")]
    assert nov == [("new-sonnet", 4.0, 1000), ("new-unpriced", 0.0, 5000)]
    oct_models = {r["model"] for r in out if r["day"].startswith("2026-10")}
    assert oct_models == {"old-1", "old-2", export.OTHER_MODELS_ROW}


def test_tidy_folds_failed_user_model_rows_per_day():
    rows = [
        {
            "day": "2026-11-01",
            "user": "a@example.com",
            "model": "m1",
            "usd": 1.0,
            "input_tokens": 1,
            "output_tokens": 0,
            "requests": 1,
        },
        {
            "day": "2026-11-01",
            "user": "unassigned",
            "model": "bad",
            "usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "requests": 2,
        },
        {
            "day": "2026-11-01",
            "user": "a@example.com",
            "model": "worse",
            "usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "requests": 3,
        },
    ]
    out = export.tidy(rows)
    assert [(r["day"], r["user"], r["model"], r["requests"]) for r in out] == [
        ("2026-11-01", "a@example.com", "m1", 1),
        ("2026-11-01", export.NO_TOKENS_ROW, export.NO_TOKENS_ROW, 5),
    ]
    assert set(out[1]) == set(rows[0])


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


def day_row(day, key, **kw):
    return {"day": day, **row(key, **kw)}


@pytest.fixture
def fake_queries(monkeypatch, fake_snapshot):
    """Replace the per-day queries; record the arguments of each call."""
    seen = []

    def by_day(settings, start, end, group_by="user", model_pattern=None, conn=None):
        assert conn is fake_snapshot.conn
        seen.append((start, end, group_by, model_pattern))
        return [
            day_row(start, f" {group_by}-1 ", usd=1.0000004, inp=10, requests=1),
            day_row(start, "failed", requests=2),
        ]

    def by_day_user_model(settings, start, end, conn=None):
        assert conn is fake_snapshot.conn
        seen.append((start, end, "user_model", None))
        return [
            {
                "day": start,
                "user": " user-1 ",
                "model": " model-1 ",
                "usd": 1.0000004,
                "input_tokens": 10,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "requests": 1,
            },
            {
                "day": start,
                "user": "failed",
                "model": "bad",
                "usd": 0.0,
                "input_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "output_tokens": 0,
                "requests": 2,
            },
        ]

    monkeypatch.setattr(queries, "spend_by_day", by_day)
    monkeypatch.setattr(queries, "spend_by_day_user_model", by_day_user_model)
    return seen


def test_build_data(fake_queries):
    data = export.build_data(Settings(), now=NOW)
    assert_contract(data)
    assert data["generated_at"] == "2026-11-20T12:30:00Z"
    assert data["periods"] == {
        "this_month": {"start": "2026-11-01", "end": "2026-12-01"},
        "last_month": {"start": "2026-10-01", "end": "2026-11-01"},
        "history": {"start": "2026-08-01", "end": "2026-11-21"},
    }
    assert data["meta"]["history_months"] == 3
    users = data["daily"]["user"]
    assert users[0] == {"day": "2026-08-01", **row("user-1", usd=1.0, inp=10, requests=1)}
    assert users[-1] == {"day": "2026-08-01", **row(export.NO_TOKENS_ROW), "requests": 2}
    assert data["premium_daily_by_user"][0]["key"] == "user-1"
    assert data["user_model_daily"][0]["user"] == "user-1"
    assert data["user_model_daily"][0]["model"] == "model-1"
    assert data["user_model_daily"][-1]["user"] == export.NO_TOKENS_ROW
    assert data["user_model_daily"][-1]["model"] == export.NO_TOKENS_ROW
    assert data["user_model_daily"][-1]["requests"] == 2
    assert set(fake_queries) == {
        *[("2026-08-01", "2026-11-21", g, None) for g in queries.GROUP_BY],
        ("2026-08-01", "2026-11-21", "user", "claude"),
        ("2026-08-01", "2026-11-21", "user_model", None),
    }
    assert len(fake_queries) == len(queries.GROUP_BY) + 2


def test_build_data_uses_history_months(fake_queries):
    data = export.build_data(Settings(history_months=1), now=NOW)
    assert data["periods"]["history"] == {"start": "2026-10-01", "end": "2026-11-21"}
    assert {c[:2] for c in fake_queries} == {("2026-10-01", "2026-11-21")}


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
    # one per grouping, plus premium traffic per user, plus user x model
    assert len(conns) == len(queries.GROUP_BY) + 2
    assert all(c is fake_snapshot.conn for c in conns)


def test_build_data_adds_no_team_rows(monkeypatch, fake_snapshot):
    def by_day(settings, start, end, group_by="user", model_pattern=None, conn=None):
        if group_by == "team":
            return [day_row("2026-11-02", "Squad Alpha", usd=1.0, inp=10, requests=1)]
        return [day_row(d, f"{group_by}-1", usd=3.0, inp=30, requests=4) for d in ("2026-11-01", "2026-11-02")]

    monkeypatch.setattr(queries, "spend_by_day", by_day)
    monkeypatch.setattr(queries, "spend_by_day_user_model", lambda *a, **kw: [])
    teams = export.build_data(Settings(), now=NOW)["daily"]["team"]
    assert [(r["day"], r["key"], r["usd"], r["requests"]) for r in teams] == [
        ("2026-11-01", export.NO_TEAM_ROW, 3.0, 4),
        ("2026-11-02", export.NO_TEAM_ROW, 2.0, 3),
        ("2026-11-02", "Squad Alpha", 1.0, 1),
    ]


def test_add_no_team_adds_the_gap_per_day():
    users = [
        day_row("d1", "a", usd=2.5, inp=100, out=10, requests=5),
        day_row("d1", "b", usd=1.0, inp=50, requests=2),
        day_row("d2", "a", usd=1.0, inp=5, requests=1),
    ]
    teams = [
        day_row("d1", "Squad", usd=3.0, inp=120, out=10, requests=6),
        day_row("d2", "Squad", usd=1.0, inp=5, requests=1),
    ]
    out = export.add_no_team(users, teams)
    assert out == [
        day_row("d1", "Squad", usd=3.0, inp=120, out=10, requests=6),
        day_row("d1", export.NO_TEAM_ROW, usd=0.5, inp=30, requests=1),
        day_row("d2", "Squad", usd=1.0, inp=5, requests=1),
    ]
    assert teams == [
        day_row("d1", "Squad", usd=3.0, inp=120, out=10, requests=6),
        day_row("d2", "Squad", usd=1.0, inp=5, requests=1),
    ]


def test_add_no_team_for_a_day_with_no_team_rows():
    out = export.add_no_team([day_row("d1", "a", usd=10.0, requests=3)], [day_row("d1", "Small", usd=1.0, requests=1)])
    assert [r["key"] for r in out] == [export.NO_TEAM_ROW, "Small"]
    assert export.add_no_team([day_row("d2", "a", usd=1.0, requests=1)], []) == [
        day_row("d2", export.NO_TEAM_ROW, usd=1.0, requests=1)
    ]


def test_add_no_team_ignores_float_noise_and_negative_gaps():
    users = [day_row("d1", f"u{i}", usd=0.1, inp=1, requests=1) for i in range(10)]
    teams = [day_row("d1", "Squad", usd=1.0 + 1e-9, inp=10, requests=10), day_row("d2", "Extra", usd=1.0, requests=1)]
    assert [r["key"] for r in export.add_no_team(users, teams)] == ["Squad", "Extra"]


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
