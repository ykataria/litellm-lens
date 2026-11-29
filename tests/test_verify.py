"""verify.run against a real stdio server process whose database call is faked."""

from __future__ import annotations

import pytest

from litellm_lens import verify

# Runs in the server process: no database, usage only in the months named on the command line.
FAKE_SERVER = """
import sys
from datetime import datetime, timezone
from litellm_lens import queries, server
from litellm_lens.export import periods_for

p = periods_for(datetime.now(timezone.utc).date())
used = {p[m][0].isoformat() for m in sys.argv[1:]}
ROW = {"key": "m", "model": "m", "provider": "p", "day": "2026-11-01", "usd": 1.0, "input_tokens": 2,
       "cache_read_tokens": 1, "cache_write_tokens": 0, "output_tokens": 1, "requests": 1, "tokens": 3}

def fake_fetch_all(settings, sql, params, conn=None):
    return [dict(ROW)] if params[0] in used else []

queries.fetch_all = fake_fetch_all
server.run()
"""


def test_fails_when_both_months_are_empty(clean_env, capsys):
    assert verify.run(["-c", FAKE_SERVER]) == 1
    captured = capsys.readouterr()
    assert captured.out.count("no usage recorded") == 2
    assert "FAIL no usage at all" in captured.err


@pytest.mark.parametrize("month", ["this_month", "last_month"])
def test_one_empty_month_is_reported_and_passes(clean_env, capsys, month):
    assert verify.run(["-c", FAKE_SERVER, month]) == 0
    out = capsys.readouterr().out
    assert out.count("no usage recorded") == 1
    assert "OK: every tool answered for both months." in out
