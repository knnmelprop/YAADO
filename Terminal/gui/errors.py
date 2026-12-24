"""Failures the GUI server reports to the browser with a matching HTTP status."""

from __future__ import annotations


class GuiError(Exception):
    """Base of the expected failures. ``status`` is the HTTP status code."""

    status = 400


class NotFoundError(GuiError):
    """The vehicle, run or file does not exist."""

    status = 404


class ConflictError(GuiError):
    """The action clashes with something that exists or is in progress."""

    status = 409


class ReadOnlyError(GuiError):
    """The vehicle is a reference example."""

    status = 403


class FieldError(GuiError):
    """A form value is not valid.

    Args:
        path: Where the value sits in the request body.
        message: What is wrong with it.
    """

    status = 422

    def __init__(self, path: tuple[str | int, ...], message: str) -> None:
        super().__init__(message)
        self.path = path
