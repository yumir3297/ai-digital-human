"""Offline prototype for a persistent call reservation ledger, not an API guard."""
from __future__ import annotations

import sqlite3
import uuid
from pathlib import Path


class LedgerStopped(RuntimeError):
    pass


def initialize_ledger(path: Path, limit: int) -> None:
    """Create a new ledger exclusively; never replace or reset an existing run."""
    if type(limit) is not int or limit <= 0:
        raise ValueError("limit must be a positive integer")
    # Exclusive creation prevents an accidental restart from resetting a ledger.
    with path.open("xb"):
        pass
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE budget (id INTEGER PRIMARY KEY CHECK (id = 1), "
                           "call_limit INTEGER NOT NULL, calls INTEGER NOT NULL, stopped INTEGER NOT NULL)")
        connection.execute("INSERT INTO budget VALUES (1, ?, 0, 0)", (limit,))
        connection.execute("CREATE TABLE pending_call (id INTEGER PRIMARY KEY CHECK (id = 1), token TEXT NOT NULL)")


def reserve_call(path: Path) -> None:
    """Atomically reserve a call; exhaustion is latched across processes/restarts."""
    # mode=rw refuses to silently create a fresh budget if the ledger is missing.
    uri = path.resolve().as_uri() + "?mode=rw"
    with sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT call_limit, calls, stopped FROM budget WHERE id = 1").fetchone()
        if row is None:
            raise RuntimeError("budget ledger is incomplete")
        limit, calls, stopped = row
        pending = connection.execute("SELECT 1 FROM pending_call WHERE id = 1").fetchone()
        if stopped or pending is not None or calls >= limit:
            connection.execute("UPDATE budget SET stopped = 1 WHERE id = 1")
            connection.execute("COMMIT")
            raise LedgerStopped("budget exhausted or stopped")
        connection.execute("UPDATE budget SET calls = calls + 1 WHERE id = 1")
        connection.execute("COMMIT")


def stop_ledger(path: Path) -> None:
    """Latch a run after an uncertain outcome; never create a missing ledger."""
    uri = path.resolve().as_uri() + "?mode=rw"
    with sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None) as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute("UPDATE budget SET stopped = 1 WHERE id = 1")
        if cursor.rowcount != 1:
            raise RuntimeError("budget ledger is incomplete")
        connection.execute("COMMIT")


def reserve_guarded_call(path: Path) -> str:
    """Reserve one serialized call and persist its pending marker before I/O.

    An existing marker, including one belonging to a live caller, stops the run.
    This conservative offline prototype deliberately does not support concurrency.
    """
    uri = path.resolve().as_uri() + "?mode=rw"
    with sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT call_limit, calls, stopped FROM budget WHERE id = 1").fetchone()
        if row is None:
            raise RuntimeError("budget ledger is incomplete")
        pending = connection.execute("SELECT token FROM pending_call WHERE id = 1").fetchone()
        limit, calls, stopped = row
        if stopped or pending is not None or calls >= limit:
            connection.execute("UPDATE budget SET stopped = 1 WHERE id = 1")
            connection.execute("COMMIT")
            raise LedgerStopped("budget exhausted, stopped, or has an unresolved call")
        token = uuid.uuid4().hex
        connection.execute("UPDATE budget SET calls = calls + 1 WHERE id = 1")
        connection.execute("INSERT INTO pending_call VALUES (1, ?)", (token,))
        connection.execute("COMMIT")
        return token


def complete_guarded_call(path: Path, token: str) -> None:
    """Clear only the owner's marker after a definitively observed outcome."""
    uri = path.resolve().as_uri() + "?mode=rw"
    with sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None) as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute("DELETE FROM pending_call WHERE id = 1 AND token = ?", (token,))
        if cursor.rowcount != 1:
            cursor = connection.execute("UPDATE budget SET stopped = 1 WHERE id = 1")
            if cursor.rowcount != 1:
                raise RuntimeError("budget ledger is incomplete")
            connection.execute("COMMIT")
            raise RuntimeError("pending call ownership is uncertain")
        connection.execute("COMMIT")
