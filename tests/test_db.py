"""db.py without a database: connection errors, the connection cap and the snapshot."""

from __future__ import annotations

import threading
import time

import psycopg
import pytest

from litellm_lens import db
from litellm_lens.config import Settings

HOST_LINE = 'connection to server at "db.internal.example.com" (10.20.30.40), port 5432 failed: '


@pytest.mark.parametrize(
    "fatal",
    [
        'too many connections for role "spend_reader"',
        "sorry, too many clients already",
        'password authentication failed for user "spend_reader"',
        'role "spend_reader" does not exist',
        'database "litellm" does not exist',
        'role "spend_reader" is not permitted to log in',
    ],
)
def test_connect_error_keeps_safe_server_reason(fatal):
    message = str(db._connect_error(psycopg.OperationalError(f"{HOST_LINE}FATAL:  {fatal}\n")))
    assert f"({fatal})" in message
    assert "cannot connect to the LiteLLM database" in message
    assert "db.internal.example.com" not in message
    assert "10.20.30.40" not in message
    assert "5432" not in message


@pytest.mark.parametrize(
    "text",
    [
        f'{HOST_LINE}FATAL:  no pg_hba.conf entry for host "10.1.1.1", user "u", database "d"',
        f"{HOST_LINE}Connection refused\n\tIs the server running on that host and accepting TCP/IP connections?",
        'could not translate host name "db.internal.example.com" to address: nodename nor servname provided',
    ],
)
def test_connect_error_drops_other_reasons(text):
    message = str(db._connect_error(psycopg.OperationalError(text)))
    assert message == "cannot connect to the LiteLLM database: check the network and the connection settings"


def test_connect_wraps_operational_error(monkeypatch):
    def refuse(conninfo, **kwargs):
        raise psycopg.OperationalError(f'{HOST_LINE}FATAL:  too many connections for role "x"')

    monkeypatch.setattr(db.psycopg, "connect", refuse)
    with pytest.raises(db.DatabaseError, match="too many connections") as info:
        db.connect(Settings(database_url="postgresql://u:pw@db.internal.example.com/x"))
    assert "db.internal.example.com" not in str(info.value)
    assert "pw" not in str(info.value)


class SlowConnection:
    """A fake connection that records how many are open at once."""

    lock = threading.Lock()
    open_now = 0
    peak = 0

    def __enter__(self):
        with self.lock:
            SlowConnection.open_now += 1
            SlowConnection.peak = max(SlowConnection.peak, SlowConnection.open_now)
        return self

    def __exit__(self, *exc):
        with self.lock:
            SlowConnection.open_now -= 1

    def execute(self, sql, params):
        time.sleep(0.2)
        return self

    def fetchall(self):
        return [{"ok": 1}]


def test_connections_are_capped(monkeypatch):
    monkeypatch.setattr(SlowConnection, "open_now", 0)
    monkeypatch.setattr(SlowConnection, "peak", 0)
    monkeypatch.setattr(db, "connect", lambda settings: SlowConnection())
    results, errors = [], []

    def work():
        try:
            results.append(db.fetch_all(Settings(), "SELECT 1", ()))
        except Exception as exc:  # surfaced below: a thread's exception would not fail the test
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(2 * db.MAX_CONNECTIONS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert errors == []
    assert len(results) == 2 * db.MAX_CONNECTIONS
    assert 1 < SlowConnection.peak <= db.MAX_CONNECTIONS


def test_fetch_all_on_a_given_connection_does_not_connect(monkeypatch):
    def no_connect(settings):
        raise AssertionError("must not open a connection")

    monkeypatch.setattr(db, "connect", no_connect)
    assert db.fetch_all(Settings(), "SELECT 1", (), SlowConnection()) == [{"ok": 1}]


class FakeTxConnection(SlowConnection):
    def __init__(self):
        self.isolation_level = None
        self.in_transaction = False

    def transaction(self):
        conn = self

        class Tx:
            def __enter__(self):
                conn.in_transaction = True

            def __exit__(self, *exc):
                conn.in_transaction = False

        return Tx()


def test_snapshot_is_one_repeatable_read_transaction(monkeypatch):
    fake = FakeTxConnection()
    monkeypatch.setattr(db, "connect", lambda settings: fake)
    with db.snapshot(Settings()) as conn:
        assert conn is fake
        assert conn.isolation_level == psycopg.IsolationLevel.REPEATABLE_READ
        assert conn.in_transaction
    assert not fake.in_transaction
