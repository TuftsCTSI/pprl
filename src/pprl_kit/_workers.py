"""Provide the pool of worker processes that hash and link use.

The workers ignore Ctrl+C and leave it to the main pprl process. They
describe their own crashes, for the main process to report (see _crashes).
"""

import contextlib
import multiprocessing
import signal
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from ._crashes import WorkerCrashError, describe

if TYPE_CHECKING:
    from collections.abc import Callable, Generator


@dataclass
class _Worker:
    """What a worker process keeps from its start, for its tasks."""

    attached: tuple = ()  # What every task takes before its own arguments
    failed: WorkerCrashError | None = None  # Why the worker could not attach


_worker = _Worker()


def _start_worker(attach: tuple | None) -> None:
    """Set up a new worker process.

    The worker first stops listening for Ctrl+C. Then, if ``attach`` is given
    as (function, *arguments), it calls that function, and keeps the result
    for its tasks. Link uses this to attach each worker to the hashes in
    shared memory. If that fails, the worker's tasks report it: an error
    here would only break the pool, without saying why.

    A terminal sends Ctrl+C to every process it started. If workers handled
    it, each would print its own traceback into the log. Instead, the main
    process reports Ctrl+C once, and the pool stops its workers.
    """
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if attach is not None:
        function, *arguments = attach
        try:
            _worker.attached = (function(*arguments),)
        except Exception as e:  # noqa: BLE001 (reported by the worker's tasks)
            _worker.failed = WorkerCrashError(describe(e))


def _run_task(task: Callable, *arguments: object) -> object:
    """Run ``task`` in this worker process, describing any crash here.

    Sent to the main process, an exception would lose its places in code,
    and bring its text, which can quote data.
    """
    if _worker.failed is not None:
        raise _worker.failed
    try:
        return task(*_worker.attached, *arguments)
    except Exception as e:  # noqa: BLE001 (the main process reports any error)
        raise WorkerCrashError(describe(e)) from None


class _WorkerProcess(multiprocessing.context.SpawnProcess):
    """A worker process that never receives Ctrl+C, on Linux and macOS.

    The process starts with Ctrl+C blocked, and keeps it blocked. Without
    this, a Ctrl+C that arrived while the worker was starting Python and
    importing pprl, numpy and pandas (before ``_start_worker`` runs) would
    stop the worker with a traceback. The main process blocks Ctrl+C only
    while it starts the worker, and reports any Ctrl+C after that.

    Windows has no way to block the signal. There, the worker ignores Ctrl+C
    as soon as it imports pprl, in the module that handles Ctrl+C at startup.
    """

    def start(self) -> None:
        if not hasattr(signal, "pthread_sigmask"):  # Windows
            return super().start()
        before = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT})
        try:
            super().start()
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, before)


class _WorkerContext(multiprocessing.context.SpawnContext):
    Process = _WorkerProcess


@contextlib.contextmanager
def worker_pool(workers: int, attach: tuple | None = None) -> Generator[Callable]:
    """Open a pool of ``workers`` processes that ignore Ctrl+C.

    Yield a map(task, *arguments) function, which runs ``task`` in the
    workers and returns the results in order. An error in a task is raised as
    a ``WorkerCrashError``.

    Each worker calls ``attach`` as it starts, if given (see
    ``_start_worker``), and every task takes its result as a first argument.

    Workers are started with "spawn" on every platform, which is already the
    default on macOS and Windows. The "fork" method is unsafe with numpy and
    pandas. See ``_WorkerProcess`` for how workers avoid Ctrl+C.

    If the ``with`` block raises an exception (including Ctrl+C), the pool
    cancels the work that has not started yet. It waits only for the pieces
    that are already running.
    """
    pool = ProcessPoolExecutor(
        max_workers=workers,
        mp_context=_WorkerContext(),
        initializer=_start_worker,
        initargs=(attach,),
    )
    try:
        yield lambda task, *arguments: pool.map(partial(_run_task, task), *arguments)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
