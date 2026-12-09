"""Errors shared across steps."""


class StepError(Exception):
    """A failure that retrying won't fix."""
