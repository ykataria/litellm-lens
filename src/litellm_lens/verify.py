"""End-to-end check: start the MCP server over stdio, exactly as an MCP client does,
call every tool for this month and last month, and print a short report."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from litellm_lens.export import periods_for
from litellm_lens.queries import GROUP_BY


class CheckFailed(Exception):
    pass


async def _call(session: ClientSession, name: str, args: dict) -> list[dict]:
    res = await session.call_tool(name, args)
    if res.is_error:
        raise CheckFailed(f"{name} {args}: {res.content[0].text if res.content else 'error'}")
    rows = (res.structured_content or {}).get("result")
    return rows if rows is not None else json.loads(res.content[0].text)


def _top(rows: list[dict], n: int = 5) -> str:
    return "\n".join(f"    {str(r['key'])[:44]:<45} ${r['usd']:>10,.2f}  {r['requests']:>8,} req" for r in rows[:n])


async def _run(server_args: list[str]) -> None:
    p = periods_for(datetime.now(timezone.utc).date())
    months = {"this month": p["this_month"], "last month": p["last_month"]}
    params = StdioServerParameters(command=sys.executable, args=server_args, env=dict(os.environ))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        print("tools:", ", ".join(t.name for t in (await s.list_tools()).tools), flush=True)
        found = 0
        for label, (a, b) in months.items():
            rng = {"start_date": a.isoformat(), "end_date": b.isoformat()}
            by = {g: await _call(s, "spend_summary", {**rng, "group_by": g}) for g in GROUP_BY}
            if not by["model"]:
                print(f"\n{label} [{a} .. {b}): no usage recorded", flush=True)
                continue
            found += 1
            daily = await _call(s, "daily_spend", rng)
            zero = await _call(s, "zero_cost_models", rng)
            total = sum(r["usd"] for r in by["model"])
            inp = sum(r["input_tokens"] or 0 for r in by["model"])
            cache = sum(r["cache_read_tokens"] or 0 for r in by["model"])
            share = f"{cache / inp:.0%}" if inp else "n/a"
            print(f"\n{label} [{a} .. {b}): ${total:,.2f} · {len(daily)} day-model rows · cache-read share {share}")
            if label == "this month":
                for g in ("user", "team", "model"):
                    print(f"  top {g}s:\n{_top(by[g])}")
                print("  zero-cost models:", ", ".join(z["model"] for z in zero) or "none")
        if not found:
            raise CheckFailed("no usage at all in this month or last month: check the excluded keys and the schema")
    print("\nOK: every tool answered for both months.")


def run(server_args: list[str] | None = None) -> int:
    try:
        asyncio.run(_run(server_args or ["-m", "litellm_lens", "serve"]))
    except Exception as exc:
        err: BaseException = exc
        while getattr(err, "exceptions", None):  # anyio wraps errors in (nested) exception groups
            err = err.exceptions[0]  # type: ignore[attr-defined]
        if not isinstance(err, CheckFailed):
            raise
        print(f"FAIL {err}", file=sys.stderr)
        return 1
    return 0
