"""Errors raised by the core. The message is meant to be read by the calling agent."""


class CoreError(Exception):
    """Base class of every error of the core."""


class ConfigError(CoreError):
    """The configuration is missing or invalid."""


class BannedError(CoreError):
    """The operation is refused by a rule that no request can lift."""


class PathError(CoreError):
    """The path is malformed or leaves the allowed part of the vault."""


class NotFoundError(CoreError):
    """The note, folder or property does not exist."""


class EditError(CoreError):
    """The edit could not be applied; nothing was written."""


class ExcalidrawError(CoreError):
    """The Excalidraw plugin answered with a failure."""


class AppError(CoreError):
    """Obsidian did not start, did not answer or answered something unexpected."""
