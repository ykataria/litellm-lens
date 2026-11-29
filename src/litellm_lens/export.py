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

DATA_VERSION = 1
NO_TOKENS_ROW = "(no tokens or cost)"
NO_TEAM_ROW = "(no team)"
METRICS = ("usd", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "requests")
_BLOCK = re.compile(r'(<script type="application/json" id="spend-data">)(.*?)(</script>)', re.S)
_HEAD_END = "</style>"
# A JSON string (left as it is) or a row boundary (where a line break goes).
_ROW_BREAK = re.compile(r'"(?:[^"\\]|\\.)*"|\},\{|:\[\{')


def month_add(d: date, months: int) -> date:
    """First day of the month ``months`` away from ``d``'s month."""
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


def periods_for(today: date) -> dict[str, tuple[date, date]]:
    """This month, last month, and the daily chart range (last month's start to today)."""
    this_start = today.replace(day=1)
    return {
        "this_month": (this_start, month_add(this_start, 1)),
        "last_month": (month_add(this_start, -1), this_start),
        "daily": (month_add(this_start, -1), today + timedelta(days=1)),
    }


def tidy(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Round floats, trim names, and fold rows with no spend and no tokens.

    Such rows are mostly failed requests (an unknown key or model name). In summary rows
    they are folded into one ``(no tokens or cost)`` row, so every total stays exact; in
    daily rows they are dropped.
    """
    keep, empty = [], []
    for r in rows:
        clean = {
            k: round(v, 6) if isinstance(v, float) else v.strip() if isinstance(v, str) else v for k, v in r.items()
        }
        (keep if clean.get("usd") or clean.get("input_tokens") or clean.get("output_tokens") else empty).append(clean)
    if empty and "key" in empty[0]:
        folded = dict.fromkeys(empty[0], 0)
        folded.update(key=NO_TOKENS_ROW, requests=sum(r.get("requests") or 0 for r in empty))
        keep.append(folded)
    return keep


def add_no_team(summary: dict[str, list[dict[str, Any]]]) -> None:
    """Add a ``(no team)`` row so the team view adds up to the same total as the others.

    LiteLLM does not write a team row for a request whose key has no team, so team
    totals are otherwise lower than user and model totals.
    """
    users, teams = summary.get("user") or [], summary.get("team")
    if teams is None:
        return
    gap = {m: sum(r.get(m) or 0 for r in users) - sum(r.get(m) or 0 for r in teams) for m in METRICS}
    if gap["usd"] > 0.005 or gap["requests"] > 0 or gap["input_tokens"] > 0:
        teams.append({"key": NO_TEAM_ROW, **{m: round(max(v, 0), 6) for m, v in gap.items()}})
        teams.sort(key=lambda r: -(r.get("usd") or 0))


def meta(settings: Settings) -> dict[str, Any]:
    def group(g):
        return {"label": g.label, "pattern": g.pattern}

    r = settings.reference
    return {
        "source": "litellm",
        "excluded_api_keys": len(settings.exclude_api_keys),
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
    """Query the database and return the dashboard data for this month and last month."""
    now = now or datetime.now(timezone.utc)
    p = periods_for(now.date())

    def rng(name: str) -> tuple[str, str]:
        a, b = p[name]
        return a.isoformat(), b.isoformat()

    months = ("this_month", "last_month")
    # One read-only snapshot, so every view adds up even while LiteLLM keeps writing.
    with snapshot(settings) as conn:
        summary = {
            m: {g: tidy(queries.spend_summary(settings, *rng(m), g, conn=conn)) for g in queries.GROUP_BY}
            for m in months
        }
        # Per-user premium traffic only: a cheap model with automatic caching can hide a
        # user's uncached premium calls in their overall numbers.
        premium = {
            m: tidy(queries.spend_summary(settings, *rng(m), "user", settings.premium.pattern, conn=conn))
            for m in months
        }
        daily = tidy(queries.daily_spend(settings, *rng("daily"), conn=conn))
        zero = {m: queries.zero_cost_models(settings, *rng(m), conn=conn) for m in months}
    for m in months:
        add_no_team(summary[m])
    return {
        "version": DATA_VERSION,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "meta": meta(settings),
        "periods": {k: {"start": a.isoformat(), "end": b.isoformat()} for k, (a, b) in p.items()},
        "summary": summary,
        "premium_by_user": premium,
        "daily": daily,
        "zero_cost_models": zero,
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
