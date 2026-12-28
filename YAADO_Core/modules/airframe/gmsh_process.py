"""Run Gmsh work in a child process.

Gmsh holds one global model per process, writes OpenCASCADE messages straight to stdout,
and cannot be interrupted. A child process keeps that output off the terminal, can be
killed when a run is cancelled, and takes a Gmsh crash with it.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import TypeVar

from YAADO_Core.Foundation.cancellation import CancelToken
from YAADO_Core.Foundation.docs import readme_url
from YAADO_Core.Foundation.processes import ChildOutcome, run_in_child

TArgument = TypeVar("TArgument")
TResult = TypeVar("TResult")


#: Installation instructions on GitHub, given in every message about a missing Gmsh.
INSTALL_URL = readme_url(Path(__file__).parent / "slicer_methods", "Installing Gmsh")


class GmshError(RuntimeError):
    """Gmsh failed to build, slice or mesh the geometry."""


@functools.lru_cache(maxsize=1)
def gmsh_problem() -> str | None:
    """Why Gmsh cannot be used here, or None if it works."""
    try:
        import gmsh  # noqa: F401
    except ImportError:
        return f"The gmsh Python package is not installed: run 'uv sync'. Installing Gmsh: {INSTALL_URL}"
    except OSError as exc:
        return (
            f"Gmsh does not load: {exc}. On Ubuntu and Debian run 'sudo apt install "
            f"libglu1-mesa'. Installing Gmsh: {INSTALL_URL}"
        )
    return None


@contextmanager
def gmsh_session(model_name: str) -> Iterator[ModuleType]:
    """Open a Gmsh model in meters, ignoring the user's Gmsh configuration files.

    Args:
        model_name: Name of the Gmsh model.

    Yields:
        The ``gmsh`` module with the model as the current one.
    """
    import gmsh

    gmsh.initialize(readConfigFiles=False, interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 1)
        gmsh.option.setNumber("General.Verbosity", 3)
        gmsh.option.setString("Geometry.OCCTargetUnit", "M")
        gmsh.option.setNumber("Geometry.OCCBoundsUseStl", 1)
        gmsh.model.add(model_name)
        yield gmsh
    finally:
        gmsh.finalize()


def run_gmsh(
    function: Callable[[TArgument], TResult],
    argument: TArgument,
    *,
    cancel_token: CancelToken | None = None,
    timeout: float | None = None,
) -> ChildOutcome[TResult]:
    """Call ``function(argument)`` in a child process.

    Args:
        function: Module-level function of this package.
        argument: Picklable argument.
        cancel_token: Kills the child when cancelled.
        timeout: Wall-clock limit [s]. Defaults to none.

    Returns:
        The return value and the console output.

    Raises:
        GmshError: If the function raises or the child crashes.
        subprocess.TimeoutExpired: At the time limit.
        RunCancelledError: If the run was cancelled.
    """
    return run_in_child(
        function,
        argument,
        error=GmshError,
        tool="Gmsh",
        cancel_token=cancel_token,
        timeout=timeout,
    )
