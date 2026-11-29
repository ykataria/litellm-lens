"""Read-only database access.

Every query runs in a read-only transaction with a statement timeout. That is a
second line of defence: the real boundary is a database role that can only
SELECT the tables this project reads (see ``sql/readonly_role.sql``).
"""

from __future__ import annotations

import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row

from litellm_lens.config import Settings

# At most this many connections at once (MCP clients may call tools in parallel;
# the role in sql/readonly_role.sql allows 5).
MAX_CONNECTIONS = 4
_slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

# Server error texts that are safe to pass on: they name no host or address.
_SAFE_FATAL = re.compile(
    r"FATAL:\s+((?:too many connections|sorry, too many clients|password authentication failed"
    r"|role \"[^\"]*\" does not exist|database \"[^\"]*\" does not exist"
    r"|role \"[^\"]*\" is not permitted to log in)[^\n]*)"
)
Connection = psycopg.Connection[dict[str, Any]]


class DatabaseError(RuntimeError):
    """A connection or query failed. The message never includes credentials or the host."""


def _connect_error(exc: psycopg.OperationalError) -> DatabaseError:
    safe = _SAFE_FATAL.search(str(exc))
    reason = f" ({safe.group(1).strip()})" if safe else ""
    return DatabaseError(
        f"cannot connect to the LiteLLM database{reason}: check the network and the connection settings"
    )


def connect(settings: Settings) -> Connection:
    kwargs: dict[str, Any] = {
        "connect_timeout": settings.connect_timeout or None,
        "application_name": "litellm-lens",
        "row_factory": dict_row,
        # Notice a dropped link instead of hanging on it.
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    }
    if settings.statement_timeout_ms:
        # Connection poolers such as PgBouncer in transaction mode reject startup options:
        # set LITELLM_LENS_STATEMENT_TIMEOUT=0 behind one.
        kwargs["options"] = f"-c statement_timeout={settings.statement_timeout_ms}"
    try:
        conn = psycopg.connect(settings.database_url, **kwargs)
    except psycopg.OperationalError as exc:
        raise _connect_error(exc) from exc
    conn.read_only = True
    return conn


@contextmanager
def snapshot(settings: Settings) -> Iterator[Connection]:
    """One read-only REPEATABLE READ transaction, so several queries see the same data."""
    with _slots, connect(settings) as conn:
        try:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            with conn.transaction():
                yield conn
        except psycopg.Error as exc:
            detail = exc.diag.message_primary if exc.diag and exc.diag.message_primary else type(exc).__name__
            raise DatabaseError(f"query failed: {detail}") from exc


def fetch_all(
    settings: Settings, sql: str, params: tuple[Any, ...], conn: Connection | None = None
) -> list[dict[str, Any]]:
    """Run one SELECT and return its rows as dicts, on ``conn`` or a new connection."""
    try:
        if conn is not None:
            return conn.execute(sql, params).fetchall()
        with _slots, connect(settings) as own:
            return own.execute(sql, params).fetchall()
    except DatabaseError:
        raise
    except psycopg.Error as exc:
        detail = exc.diag.message_primary if exc.diag and exc.diag.message_primary else type(exc).__name__
        raise DatabaseError(f"query failed: {detail}") from exc
