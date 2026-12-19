import concurrent.futures
import multiprocessing
import sqlite3

import pytest

from app.services.persistent_budget import (
    LedgerStopped, complete_guarded_call, initialize_ledger, reserve_call,
    reserve_guarded_call, stop_ledger,
)


def _reserve(path):
    try:
        reserve_call(path)
        return True
    except LedgerStopped:
        return False


def _hold_reservation(path, signal, committed):
    if committed:
        reserve_call(path)
        signal.send("committed")
    else:
        connection = sqlite3.connect(path, isolation_level=None)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("UPDATE budget SET calls = calls + 1 WHERE id = 1")
        signal.send("uncommitted")
    signal.recv()  # Parent kills the process at the controlled boundary.


def _hold_guarded_call(path, signal):
    reserve_guarded_call(path)
    signal.send("reserved")
    signal.recv()


def test_concurrent_processes_and_reopen_keep_reservations_and_stop(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 5)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context("spawn")) as pool:
        outcomes = list(pool.map(_reserve, [path] * 20))
    assert sum(outcomes) == 5
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (5, 1)
    with pytest.raises(LedgerStopped):
        reserve_call(path)
    with pytest.raises(FileExistsError):
        initialize_ledger(path, 100)


def test_missing_or_incomplete_ledger_cannot_be_reset_implicitly(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        reserve_call(path)
    assert not path.exists()
    path.touch()
    with pytest.raises(sqlite3.DatabaseError):
        reserve_call(path)
    with pytest.raises(FileExistsError):
        initialize_ledger(path, 5)


@pytest.mark.parametrize("committed", [False, True])
def test_killed_process_recovers_transaction_and_reopens(tmp_path, committed):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 1)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_hold_reservation, args=(path, child, committed))
    process.start()
    child.close()
    try:
        assert parent.poll(10), "child did not reach the transaction boundary"
        assert parent.recv() == ("committed" if committed else "uncommitted")
        process.kill()
        process.join(10)
        assert not process.is_alive()
        assert process.exitcode != 0
        if committed:
            with pytest.raises(LedgerStopped):
                reserve_call(path)
        else:
            reserve_call(path)
            with pytest.raises(LedgerStopped):
                reserve_call(path)
        with sqlite3.connect(path) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
            assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
    finally:
        if process.is_alive():
            process.kill()
            process.join(10)
        parent.close()


def test_offline_mock_dispatch_stops_ledger_on_unknown_outcome_across_restart(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 10)
    calls = []

    def dispatch(provider):
        reserve_call(path)
        try:
            return provider()
        except BaseException:
            stop_ledger(path)
            raise

    def timed_out():
        calls.append(1)
        raise TimeoutError("outcome unknown")

    with pytest.raises(TimeoutError):
        dispatch(timed_out)
    with concurrent.futures.ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        assert pool.submit(_reserve, path).result(timeout=10) is False
    with pytest.raises(LedgerStopped):
        dispatch(timed_out)
    assert calls == [1]


def test_stop_missing_ledger_fails_closed(tmp_path):
    path = tmp_path / "missing.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        stop_ledger(path)
    assert not path.exists()


def test_guarded_reservation_survives_kill_and_blocks_restart(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 10)
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    process = ctx.Process(target=_hold_guarded_call, args=(path, child))
    process.start()
    child.close()
    try:
        assert parent.poll(10) and parent.recv() == "reserved"
        process.kill()
        process.join(10)
        assert not process.is_alive() and process.exitcode != 0
        with pytest.raises(LedgerStopped):
            reserve_guarded_call(path)
        with sqlite3.connect(path) as connection:
            assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
            assert connection.execute("SELECT count(*) FROM pending_call").fetchone() == (1,)
    finally:
        if process.is_alive():
            process.kill()
            process.join(10)
        parent.close()


def test_guarded_completion_requires_owner_and_keeps_stopped_latch(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 3)
    token = reserve_guarded_call(path)
    with pytest.raises(RuntimeError, match="ownership"):
        complete_guarded_call(path, "wrong")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 1)
        assert connection.execute("SELECT count(*) FROM pending_call").fetchone() == (1,)
    complete_guarded_call(path, token)
    with pytest.raises(LedgerStopped):
        reserve_guarded_call(path)


def test_guarded_success_allows_next_call_without_refund(tmp_path):
    path = tmp_path / "budget.sqlite"
    initialize_ledger(path, 2)
    complete_guarded_call(path, reserve_guarded_call(path))
    complete_guarded_call(path, reserve_guarded_call(path))
    with pytest.raises(LedgerStopped):
        reserve_guarded_call(path)


@pytest.mark.parametrize('after_commit', [False, True])
def test_lost_completion_response_can_allow_next_reservation(tmp_path, after_commit):
    """Document why this prototype cannot guard a real provider dispatch."""
    path = tmp_path / 'budget.sqlite'
    initialize_ledger(path, 3)
    token = reserve_guarded_call(path)
    if after_commit:
        complete_guarded_call(path, token)
    # The caller cannot tell whether a lost response means commit happened.
    if after_commit:
        assert reserve_guarded_call(path)
    else:
        with pytest.raises(LedgerStopped):
            reserve_guarded_call(path)


def test_restoring_same_ledger_backup_rewinds_stop_state(tmp_path):
    """A run ID stored only in the database cannot detect its own rollback."""
    path = tmp_path / "budget.sqlite"
    backup = tmp_path / "earlier.sqlite"
    initialize_ledger(path, 1)
    with sqlite3.connect(path) as source, sqlite3.connect(backup) as destination:
        source.backup(destination)
    complete_guarded_call(path, reserve_guarded_call(path))
    with pytest.raises(LedgerStopped):
        reserve_guarded_call(path)
    # Restore the original database, not a freshly initialized independent run.
    with sqlite3.connect(backup) as source, sqlite3.connect(path) as destination:
        source.backup(destination)
    token = reserve_guarded_call(path)
    assert token
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT calls, stopped FROM budget").fetchone() == (1, 0)
