"""Run external solvers as subprocesses that a cancelled run can kill."""

from __future__ import annotations

import os
import pickle
import signal
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, TypeVar

from YAADO_Core.Foundation.cancellation import CancelToken

TArgument = TypeVar("TArgument")
TResult = TypeVar("TResult")

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CHILD_COMMAND = "from YAADO_Core.Foundation.processes import _child; _child()"
_LOG_TAIL_LINES = 8


@dataclass(frozen=True)
class ChildOutcome(Generic[TResult]):
    """Return value of a function run by :func:`run_in_child`.

    Attributes:
        value: What the function returned.
        log: Console output of the child process.
    """

    value: TResult
    log: str


def kill_process(process: subprocess.Popen[str]) -> None:
    """Kill a process started by :func:`run_process` and everything it started."""
    if process.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def run_process(
    args: list[str],
    *,
    input: str = "",
    cwd: Path | None = None,
    timeout: float | None = None,
    cancel_token: CancelToken | None = None,
    env: Mapping[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Like ``subprocess.run``, but the process is also killed when the run is cancelled.

    The process runs in its own process group, so a wrapper script's child dies with it.

    Args:
        args: Command and its arguments.
        input: Text sent to the process.
        cwd: Working directory. Defaults to the current one.
        timeout: Wall-clock limit [s]. Defaults to none.
        cancel_token: Kills the process when cancelled.
        env: Environment of the process. Defaults to the current one.

    Returns:
        The finished process with its output.

    Raises:
        subprocess.TimeoutExpired: At the time limit, with the output so far.
        RunCancelledError: If the run was cancelled.
    """
    token = cancel_token or CancelToken()
    token.raise_if_cancelled()
    process = subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd,
        env=env,
        start_new_session=sys.platform != "win32",
    )
    try:
        with token.on_cancel(lambda: kill_process(process)):
            try:
                stdout, stderr = process.communicate(input, timeout=timeout)
            except subprocess.TimeoutExpired:
                kill_process(process)
                stdout, stderr = process.communicate()
                raise subprocess.TimeoutExpired(
                    args, timeout or 0.0, stdout, stderr
                ) from None
    except BaseException:
        kill_process(process)
        process.wait()
        raise
    token.raise_if_cancelled()
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def run_in_child(
    function: Callable[[TArgument], TResult],
    argument: TArgument,
    *,
    error: type[Exception],
    tool: str,
    cwd: Path | None = None,
    cancel_token: CancelToken | None = None,
    timeout: float | None = None,
) -> ChildOutcome[TResult]:
    """Call ``function(argument)`` in a child Python process.

    For compiled libraries that write to the console, hold global state or cannot be
    interrupted: the child keeps their output off the terminal, can be killed when a run is
    cancelled, and takes a crash with it.

    Args:
        function: Module-level function of the YAADO package.
        argument: Picklable argument.
        error: Exception raised when the function raises or the child crashes.
        tool: Name of the library, used in the crash message.
        cwd: Working directory of the child. Defaults to the current one.
        cancel_token: Kills the child when cancelled.
        timeout: Wall-clock limit [s]. Defaults to none.

    Returns:
        The return value and the console output.

    Raises:
        Exception: ``error``, if the function raises or the child crashes.
        subprocess.TimeoutExpired: At the time limit.
        RunCancelledError: If the run was cancelled.
    """
    with tempfile.TemporaryDirectory(prefix="yaado_child_") as tmp:
        job, outcome = Path(tmp) / "job.pickle", Path(tmp) / "outcome.pickle"
        job.write_bytes(pickle.dumps((function, argument)))
        path = os.pathsep.join(filter(None, [str(_REPO_ROOT), os.environ.get("PYTHONPATH")]))
        completed = run_process(
            [sys.executable, "-c", _CHILD_COMMAND, str(job), str(outcome)],
            cwd=cwd,
            timeout=timeout,
            cancel_token=cancel_token,
            env={**os.environ, "PYTHONPATH": path},
        )
        log = completed.stdout + completed.stderr
        if not outcome.is_file():
            tail = "\n".join(log.strip().splitlines()[-_LOG_TAIL_LINES:])
            raise error(f"{tool} stopped with status {completed.returncode}:\n{tail}")
        message, value = pickle.loads(outcome.read_bytes())
    if message is not None:
        raise error(message)
    return ChildOutcome(value=value, log=log)


def _child() -> None:
    """Entry point of the child process: run the pickled job and save its outcome."""
    function, argument = pickle.loads(Path(sys.argv[1]).read_bytes())
    message: str | None = None
    value = None
    try:
        value = function(argument)
    except Exception as exc:  # noqa: BLE001 - reported to the parent, whatever the library raises
        message = str(exc) or type(exc).__name__
    Path(sys.argv[2]).write_bytes(pickle.dumps((message, value)))
