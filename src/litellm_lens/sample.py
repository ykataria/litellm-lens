"""Fake dashboard data for trying the dashboard without a database.

Every number is built from one invented fact table (day x model x user), so all
views agree: on every day, users, teams, keys, models and providers add up to the
same totals. All names are made up. The dates follow the clock, so
the sample always looks current.
"""

from __future__ import annotations

import hashlib
import random
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from litellm_lens.config import Settings
from litellm_lens.export import DATA_VERSION, add_no_team, cap_models, meta, periods_for, tidy

METRICS = ("usd", "input_tokens", "cache_read_tokens", "cache_write_tokens", "output_tokens", "requests")

# model: provider, USD per million tokens (fresh input, cache write, cache read, output), requests per weekday
MODELS = {
    "claude-sonnet-5-5": ("anthropic", (2.00, 2.50, 0.10, 10.0), 210),
    "claude-opus-5-5": ("anthropic", (4.00, 5.00, 0.20, 20.0), 95),
    "claude-haiku-5-5": ("anthropic", (0.50, 0.625, 0.05, 2.5), 45),
    "deepseek-v4.1-flash": ("deepseek", (0.27, 0.0, 0.07, 1.1), 700),
    "qwen3-coder": ("openrouter", (0.30, 0.0, 0.06, 1.2), 160),
    "gemini-3.8-flash": ("gemini", (0.0, 0.0, 0.0, 0.0), 0),  # unpriced on purpose: shows the price alert
}
# average tokens per request: input, cache-read share, cache-write share, output
SHAPE = {
    "claude-sonnet-5-5": (140_000, 0.88, 0.08, 1_600),
    "claude-opus-5-5": (95_000, 0.86, 0.09, 1_400),
    "claude-haiku-5-5": (40_000, 0.80, 0.05, 700),
    "deepseek-v4.1-flash": (60_000, 0.93, 0.0, 450),
    "qwen3-coder": (50_000, 0.90, 0.0, 500),
    "gemini-3.8-flash": (8_000, 0.0, 0.0, 300),
}
# user: team, weight, API keys (None shows as a hash prefix), premium calls skip caching, model preference multipliers
USERS = {
    "priya.sharma@example.com": (
        "Squad Alpha",
        9,
        ["priya-laptop", "alpha-ci"],
        False,
        {"claude-opus-5-5": 2.4, "claude-sonnet-5-5": 1.3, "deepseek-v4.1-flash": 0.4},
    ),
    "tom.baker@example.com": (
        "Squad Beta",
        7,
        ["tom-dev"],
        True,
        {"claude-opus-5-5": 1.8, "claude-sonnet-5-5": 1.2, "qwen3-coder": 0.2},
    ),
    "ana.lopez@example.com": (
        "Data Team",
        6,
        ["data-notebooks"],
        False,
        {"deepseek-v4.1-flash": 2.2, "qwen3-coder": 1.8, "claude-opus-5-5": 0.2},
    ),
    "li.wei@example.com": (
        "Squad Gamma",
        5,
        [None],
        False,
        {"qwen3-coder": 2.0, "claude-sonnet-5-5": 1.2, "claude-opus-5-5": 0.3},
    ),
    "sam.okafor@example.com": (
        "Squad Alpha",
        4,
        ["sam-ide"],
        False,
        {"claude-sonnet-5-5": 1.5, "claude-haiku-5-5": 1.4, "claude-opus-5-5": 0.5},
    ),
    "nina.k@example.com": (
        "Squad Beta",
        3,
        [None],
        False,
        {"deepseek-v4.1-flash": 1.8, "claude-haiku-5-5": 1.5, "claude-opus-5-5": 0.1},
    ),
    "omar.h@example.com": (
        "Platform",
        3,
        ["infra-bots", "deploy-agent"],
        False,
        {"claude-haiku-5-5": 2.5, "deepseek-v4.1-flash": 1.6, "claude-opus-5-5": 0.0},
    ),
    "julia.r@example.com": ("Squad Gamma", 2, ["julia-dev"], False, {"claude-sonnet-5-5": 1.3, "qwen3-coder": 1.4}),
    "ben.t@example.com": (
        "QA",
        2,
        ["qa-automation"],
        False,
        {"deepseek-v4.1-flash": 2.0, "claude-haiku-5-5": 1.6, "claude-opus-5-5": 0.0},
    ),
    "chloe.m@example.com": ("Data Team", 1, [None], False, {"claude-sonnet-5-5": 1.1, "deepseek-v4.1-flash": 1.2}),
    "3f9c1e2a-7b4d-4c1a-9e8f-1a2b3c4d5e6f": (
        None,
        0.3,
        [None],
        False,
        {"claude-haiku-5-5": 1.5, "deepseek-v4.1-flash": 1.5, "claude-opus-5-5": 0.0},
    ),  # no email, no team
}


def _hash(seed: str) -> str:
    return hashlib.sha256(seed.encode()).hexdigest()[:10] + "..."


def _days(start: date, end: date):
    d = start
    while d < end:
        yield d
        d += timedelta(days=1)


def build_sample(settings: Settings | None = None, now: datetime | None = None, seed: int = 7) -> dict[str, Any]:
    """Fake data in the same shape as ``export.build_data``."""
    settings = settings or Settings()
    now = now or datetime.now(timezone.utc)
    rnd = random.Random(seed)
    p = periods_for(now.date(), settings.history_months)
    start, end = p["history"]
    keys = {(u, i): k or _hash(u + str(i)) for u, (_, _, ks, _, _) in USERS.items() for i, k in enumerate(ks)}

    facts = []  # (day, model, user, team, key, provider, metrics)
    for d in _days(start, end):
        growth = 1 + 0.004 * (d - start).days
        weekday = 1.0 if d.weekday() < 5 else 0.22
        partial = min(1.0, max(0.05, now.hour / 24)) if d == now.date() else 1.0
        for model, (provider, (p_in, p_cw, p_cr, p_out), base) in MODELS.items():
            if base == 0:
                reqs_total = rnd.choice([0, 0, 0, 1, 2]) if d >= p["this_month"][0] else 0
            else:
                reqs_total = int(base * growth * weekday * partial * rnd.uniform(0.75, 1.25))
            if reqs_total == 0:
                continue
            avg_in, cr_share, cw_share, avg_out = SHAPE[model]
            weights = {u: w * prefs.get(model, 1.0) * rnd.uniform(0.5, 1.5) for u, (_, w, _, _, prefs) in USERS.items()}
            if base == 0:  # a handful of requests: give them to one user, or rounding would drop them
                weights = {max(weights, key=weights.get): 1.0}
            total_w = sum(weights.values())
            for user, w in weights.items():
                reqs = round(reqs_total * w / total_w)
                if reqs == 0:
                    continue
                team, _, user_keys, uncached, _ = USERS[user]
                crs, cws = (0.12, 0.01) if uncached and provider == "anthropic" else (cr_share, cw_share)
                inp = int(reqs * avg_in * rnd.uniform(0.8, 1.2))
                cr, cw = int(inp * crs), int(inp * cws)
                out = int(reqs * avg_out * rnd.uniform(0.8, 1.2))
                usd = ((inp - cr - cw) * p_in + cw * p_cw + cr * p_cr + out * p_out) / 1e6
                key = keys[(user, rnd.randrange(len(user_keys)))]
                facts.append(
                    (
                        d.isoformat(),
                        model,
                        user,
                        team,
                        key,
                        provider,
                        dict(zip(METRICS, (usd, inp, cr, cw, out, reqs), strict=True)),
                    )
                )

    def agg(rows, keyfn):
        out = defaultdict(lambda: dict.fromkeys(METRICS, 0))
        for r in rows:
            acc = out[(r[0], keyfn(r))]
            for m in METRICS:
                acc[m] += r[6][m]
        items = [{"day": d, "key": k, **v} for (d, k), v in out.items()]
        return sorted(items, key=lambda x: (x["day"], -x["usd"], x["key"]))

    def agg_user_model(rows):
        out = defaultdict(lambda: dict.fromkeys(METRICS, 0))
        for r in rows:
            acc = out[(r[0], r[2], r[1])]
            for m in METRICS:
                acc[m] += r[6][m]
        items = [{"day": d, "user": u, "model": m, **v} for (d, u, m), v in out.items()]
        return sorted(items, key=lambda x: (x["day"], -x["usd"], x["user"], x["model"]))

    premium = re.compile(settings.premium.pattern, re.IGNORECASE)
    groupers = {
        "user": lambda r: r[2],
        "team": lambda r: r[3],
        "key": lambda r: r[4],
        "model": lambda r: r[1],
        "provider": lambda r: r[5],
    }
    daily = {
        g: tidy(agg([r for r in facts if r[3] is not None] if g == "team" else facts, fn)) for g, fn in groupers.items()
    }
    daily["team"] = add_no_team(daily["user"], daily["team"])

    return {
        "version": DATA_VERSION,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "meta": {**meta(settings), "sample": True},
        "periods": {k: {"start": a.isoformat(), "end": b.isoformat()} for k, (a, b) in p.items()},
        "daily": daily,
        "premium_daily_by_user": tidy(agg([r for r in facts if premium.search(r[1])], groupers["user"])),
        "user_model_daily": cap_models(tidy(agg_user_model(facts))),
    }
