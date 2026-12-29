"""Build the dashboard data (see docs/data-contract.md) and write the dashboard.

Two output forms:

* one self-contained HTML file with the data inside, to open from disk;
* a site folder, ``index.html`` plus ``data.json``, for a web server or a claude.ai
  artifact, where a refresh only has to replace ``data.json``.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, datetime, timedelta, timezone
from importlib import resources
from pathlib import Path
from typing import Any

from litellm_lens import queries
from litellm_lens.config import Settings
from litellm_lens.db import snapshot

DATA_VERSION = 2
NO_TOKENS_ROW = "(no tokens or cost)"
NO_TEAM_ROW = "(no team)"
OTHER_MODELS_ROW = "(other models)"
USER_MODEL_TOP = 10  # models kept per user and month in user_model_daily; the rest fold into OTHER_MODELS_ROW
METRICS = ("usd", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "requests")
_BLOCK = re.compile(r'(<script type="application/json" id="spend-data">)(.*?)(</script>)', re.S)
_HEAD_END = "</style>"
# A JSON string (left as it is) or a row boundary (where a line break goes).
_ROW_BREAK = re.compile(r'"(?:[^"\\]|\\.)*"|\},\{|:\[\{')


def month_add(d: date, months: int) -> date:
    """First day of the month ``months`` away from ``d``'s month."""
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


def periods_for(today: date, history_months: int = 3) -> dict[str, tuple[date, date]]:
    """This month, last month, and the history range: ``history_months`` before this month, to today."""
    this_start = today.replace(day=1)
    return {
        "this_month": (this_start, month_add(this_start, 1)),
        "last_month": (month_add(this_start, -1), this_start),
        "history": (month_add(this_start, -history_months), today + timedelta(days=1)),
    }


def tidy(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Round floats, trim names, and fold rows with no spend and no tokens.

    Such rows are mostly failed requests (an unknown key or model name). Rows with a
    ``key`` (or ``user`` and ``model``) are folded into one ``(no tokens or cost)`` row
    (one per ``day`` for daily rows), so every total stays exact; other rows without a
    ``key`` are dropped.
    """
    keep, empty = [], []
    for r in rows:
        clean = {
            k: round(v, 6) if isinstance(v, float) else v.strip() if isinstance(v, str) else v for k, v in r.items()
        }
        (keep if clean.get("usd") or clean.get("input_tokens") or clean.get("output_tokens") else empty).append(clean)
    if empty and ("key" in empty[0] or ("user" in empty[0] and "model" in empty[0])):
        is_pair = "key" not in empty[0]
        folded: dict[Any, dict[str, Any]] = {}
        for r in empty:
            acc = folded.get(r.get("day"))
            if acc is None:
                if is_pair:
                    acc = folded[r.get("day")] = {**dict.fromkeys(r, 0), "user": NO_TOKENS_ROW, "model": NO_TOKENS_ROW}
                else:
                    acc = folded[r.get("day")] = {**dict.fromkeys(r, 0), "key": NO_TOKENS_ROW}
                if "day" in r:
                    acc["day"] = r["day"]
            acc["requests"] += r.get("requests") or 0
        keep.extend(folded.values())
        if "day" in empty[0]:
            keep.sort(key=lambda r: r["day"])  # stable: within a day, by spend, folded row last
    return keep


def add_no_team(users: list[dict[str, Any]], teams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Teams per day, plus a ``(no team)`` row per day so they add up to the user totals.

    LiteLLM does not write a team row for a request whose key has no team, so team
    totals are otherwise lower than user and model totals.
    """

    def per_day(rows):
        out: dict[str, dict[str, float]] = {}
        for r in rows:
            acc = out.setdefault(r["day"], dict.fromkeys(METRICS, 0))
            for m in METRICS:
                acc[m] += r.get(m) or 0
        return out

    team_days = per_day(teams)
    gaps = []
    for day, u in per_day(users).items():
        t = team_days.get(day, dict.fromkeys(METRICS, 0))
        gap = {m: u[m] - t[m] for m in METRICS}
        if gap["usd"] > 5e-7 or any(gap[m] > 0 for m in METRICS if m != "usd"):
            gaps.append({"day": day, "key": NO_TEAM_ROW, **{m: round(max(v, 0), 6) for m, v in gap.items()}})
    return sorted([*teams, *gaps], key=lambda r: (r["day"], -(r.get("usd") or 0)))


def cap_models(rows: list[dict[str, Any]], top: int = USER_MODEL_TOP) -> list[dict[str, Any]]:
    """Keep each user's ``top`` models per month by spend (then tokens); fold the rest into ``(other models)``.

    Ranking per month ensures newly enabled models are not crowded out by retired models
    from earlier months, while still bounding rows at ``top + 1`` per user and day.
    Folded rows are summed per day and user, so every user's totals stay exact.
    """
    totals: dict[tuple[str, str], dict[str, list[float]]] = {}
    for r in rows:
        month = r["day"][:7]
        by_model = totals.setdefault((r["user"], month), {})
        acc = by_model.get(r["model"])
        if acc is None:
            acc = by_model[r["model"]] = [0.0, 0.0]
        acc[0] += r.get("usd") or 0
        acc[1] += (r.get("input_tokens") or 0) + (r.get("output_tokens") or 0)
    kept = {um: set(sorted(m, key=lambda k: (-m[k][0], -m[k][1], k))[:top]) for um, m in totals.items()}
    out, other = [], {}
    for r in rows:
        if r["model"] in kept[(r["user"], r["day"][:7])]:
            out.append(r)
            continue
        acc = other.get((r["day"], r["user"]))
        if acc is None:
            acc = other[(r["day"], r["user"])] = {"day": r["day"], "user": r["user"], "model": OTHER_MODELS_ROW}
            acc.update(dict.fromkeys(METRICS, 0))
        for m in METRICS:
            acc[m] += r.get(m) or 0
    for acc in other.values():
        acc["usd"] = round(acc["usd"], 6)
    return sorted([*out, *other.values()], key=lambda r: (r["day"], -(r.get("usd") or 0), r["user"], r["model"]))


def meta(settings: Settings) -> dict[str, Any]:
    def group(g):
        return {"label": g.label, "pattern": g.pattern}

    r = settings.reference
    return {
        "source": "litellm",
        "excluded_api_keys": len(settings.exclude_api_keys),
        "history_months": settings.history_months,
        "model_groups": {
            "premium": group(settings.premium),
            "flagship": group(settings.flagship),
            "savings": group(settings.savings),
        },
        "reference_prices": {
            "model": r.model,
            "input": r.input,
            "cache_write": r.cache_write,
            "cache_read": r.cache_read,
            "output": r.output,
        },
    }


def build_data(settings: Settings, now: datetime | None = None) -> dict[str, Any]:
    """Query the database and return per-day dashboard data for the history range.

    Every grouping has one row per UTC day and group, so the page can total any date
    range inside the history range.
    """
    now = now or datetime.now(timezone.utc)
    p = periods_for(now.date(), settings.history_months)
    start, end = (d.isoformat() for d in p["history"])
    # One read-only snapshot, so every view adds up even while LiteLLM keeps writing.
    with snapshot(settings) as conn:
        daily = {g: tidy(queries.spend_by_day(settings, start, end, g, conn=conn)) for g in queries.GROUP_BY}
        # Per-user premium traffic only: a cheap model with automatic caching can hide a
        # user's uncached premium calls in their overall numbers.
        premium = tidy(queries.spend_by_day(settings, start, end, "user", settings.premium.pattern, conn=conn))
        user_model = cap_models(tidy(queries.spend_by_day_user_model(settings, start, end, conn=conn)))
    daily["team"] = add_no_team(daily["user"], daily["team"])
    return {
        "version": DATA_VERSION,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "meta": meta(settings),
        "periods": {k: {"start": a.isoformat(), "end": b.isoformat()} for k, (a, b) in p.items()},
        "daily": daily,
        "premium_daily_by_user": premium,
        "user_model_daily": user_model,
    }


def to_json(data: dict[str, Any]) -> str:
    """Compact JSON, one row per line, with ``<`` escaped so it is safe inside ``<script>``."""
    text = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    text = _ROW_BREAK.sub(lambda m: m.group(0) if m.group(0)[0] == '"' else m.group(0).replace("{", "\n{"), text)
    return text.replace("<", "\\u003c")


def template() -> str:
    """The dashboard page, as a fragment (no doctype, head or body)."""
    return resources.files("litellm_lens").joinpath("dashboard.html").read_text(encoding="utf-8")


def with_data(page: str, data: dict[str, Any] | None) -> str:
    """Put ``data`` into the page's data block; ``None`` makes the page load ``data.json``."""
    payload = "null" if data is None else to_json(data)
    new, count = _BLOCK.subn(lambda m: m.group(1) + "\n" + payload + "\n" + m.group(3), page, count=1)
    if count != 1:
        raise ValueError('the page has no <script type="application/json" id="spend-data"> block')
    return new


def as_document(fragment: str) -> str:
    """Wrap the fragment in a full HTML document, for opening from disk or a web server."""
    cut = fragment.find(_HEAD_END)
    head, body = (fragment[: cut + len(_HEAD_END)], fragment[cut + len(_HEAD_END) :]) if cut >= 0 else ("", fragment)
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n'
        f"{head.strip()}\n</head>\n<body>\n{body.strip()}\n</body>\n</html>\n"
    )


def _write(path: Path, text: str) -> None:
    """Write atomically: a reader (a web server, a browser) never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_file(path: Path, data: dict[str, Any], *, fragment: bool = False) -> Path:
    """One self-contained dashboard file with the data inside."""
    page = with_data(template(), data)
    _write(path, page if fragment else as_document(page))
    return path


def write_json(path: Path, data: dict[str, Any]) -> Path:
    """The data on its own, as written beside the page in a site folder."""
    _write(path, to_json(data) + "\n")
    return path


def write_site(folder: Path, data: dict[str, Any], *, fragment: bool = False) -> tuple[Path, Path]:
    """``index.html`` that loads ``data.json`` from the same folder, plus ``data.json``."""
    page = with_data(template(), None)
    index, data_path = folder / "index.html", folder / "data.json"
    _write(index, page if fragment else as_document(page))
    _write(data_path, to_json(data) + "\n")
    return index, data_path
