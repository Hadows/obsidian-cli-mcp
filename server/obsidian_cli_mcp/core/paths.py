"""Vault-relative paths: every path is checked here before anything is asked to the app."""

import os
import re
import unicodedata

from .errors import BannedError, PathError

OFF_LIMITS_MESSAGE = ("Refused: the path is in an off-limits folder. It cannot be read, listed or changed, "
                      "also when the user asks. Do not look for another way.")

# Windows 8.3 short names (ABCDEF~1) are a second spelling of a long name.
_SHORT_NAME = re.compile(r"^[^.~]{1,6}~\d{1,2}(\.[^.]{0,3})?$")
_FORBIDDEN = re.compile(r'[*?<>|":\x00-\x1f]')


def _per_character(path: str, change) -> str:
    # One character at a time: a whole string is lower-cased by its context (final sigma).
    mapped = "".join(map(change, unicodedata.normalize("NFC", path)))
    return unicodedata.normalize("NFC", mapped.replace("\u03c2", "\u03c3"))


def fold(path: str) -> str:
    """Comparison form for the bans. Wide on purpose: spellings that any case mapping equates are the same
    (`\u00df`, `\u1e9e` and `ss`), so that a doubt is refused. core/js.py has the same function."""
    return _per_character(path, lambda c: c.lower().upper().lower())


def exact(path: str) -> str:
    """Comparison form for what narrows or names: only the case of the same letters is ignored, so that a
    doubt is not shown. core/js.py has the same function."""
    return _per_character(path, str.lower)


def clean(path, allow_root=False, hidden_ok=False) -> str:
    """Lexical normalisation: forward slashes, NFC, no traversal, no alias spellings."""
    if not isinstance(path, str):
        raise PathError("A path must be a string.")
    text = unicodedata.normalize("NFC", path).replace("\\", "/")
    if text.startswith("/"):
        raise PathError("Absolute paths are refused: use a path relative to the vault.")
    if _FORBIDDEN.search(text):
        raise PathError("Refused characters in the path (drive letters, wildcards and ':' are not allowed).")
    segments = [s for s in text.split("/") if s not in ("", ".")]
    for segment in segments:
        if segment == "..":
            raise PathError("Refused: '..' in the path.")
        if segment != segment.strip() or segment.endswith("."):
            raise PathError("Refused: a path segment starts or ends with a space, or ends with a dot.")
        if _SHORT_NAME.match(segment):
            raise PathError("Refused: the path contains a short (8.3) name.")
        if segment.startswith(".") and not hidden_ok:
            raise PathError("Refused: hidden files and folders (names starting with a dot) are not part of the notes.")
    if not segments and not allow_root:
        raise PathError("Empty path.")
    return "/".join(segments)


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder + "/")


class PathPolicy:
    def __init__(self, root, off_limits=(), visible=()):
        self.root = os.path.realpath(root) if root else None
        # The names as written serve the file system and the app, which compares them by itself.
        self.off_names = tuple(clean(p, hidden_ok=True) for p in off_limits)
        self.visible_names = tuple(clean(p) for p in visible)
        self.off = tuple(map(fold, self.off_names))
        self.visible = tuple(map(exact, self.visible_names))

    # -- predicates used to filter what the app returns ---------------------

    def is_off(self, path: str) -> bool:
        lowered = fold(path.replace("\\", "/").strip("/"))
        return any(_under(lowered, folder) for folder in self.off)

    def shown(self, path: str) -> bool:
        """True when a path returned by the app may be passed on to the caller."""
        relative = path.replace("\\", "/").strip("/")
        if not relative or self.is_off(relative):
            return False
        if any(segment.startswith(".") for segment in relative.split("/")):
            return False
        return self._is_visible(relative)

    def _is_visible(self, relative: str) -> bool:
        return not self.visible or any(_under(exact(relative), folder) for folder in self.visible)

    # -- checks on what the caller asks -------------------------------------

    def check(self, path, allow_root=False) -> str:
        """Return the clean path, or raise. Lexical tests first: an off-limits path never touches the disk."""
        relative = clean(path, allow_root=allow_root)
        if not relative:
            return relative
        if self.is_off(relative):
            raise BannedError(OFF_LIMITS_MESSAGE)
        if not self._is_visible(relative):
            raise PathError("Outside the folders this server works in. Use the file tools for it.")
        self._check_real(relative)
        return relative

    def check_output(self, path) -> str:
        """An output file (export): dot folders are allowed, off-limits ones are not."""
        relative = clean(path, hidden_ok=True)
        if self.is_off(relative):
            raise BannedError(OFF_LIMITS_MESSAGE)
        self._check_real(relative)
        return relative

    def check_movable(self, relative: str) -> None:
        """Moving or deleting a parent of an off-limits folder would move or delete its content."""
        lowered = fold(relative)
        if any(_under(folder, lowered) for folder in self.off):
            raise BannedError("Refused: this folder contains an off-limits folder, so it cannot be moved or deleted.")

    def _check_real(self, relative: str) -> None:
        """Links, junctions and odd spellings must not lead off-limits or outside the vault."""
        if self.root is None:
            return
        real = os.path.realpath(os.path.join(self.root, relative))
        root = os.path.normcase(self.root)
        target = os.path.normcase(real)
        if target != root and not target.startswith(root.rstrip(os.sep) + os.sep):
            raise PathError("Refused: the path leads outside the vault.")
        resolved = os.path.relpath(real, self.root).replace(os.sep, "/")
        if self.is_off(resolved):
            raise BannedError(OFF_LIMITS_MESSAGE)
        for folder in self.off_names:
            off_real = os.path.normcase(os.path.realpath(os.path.join(self.root, folder)))
            if target == off_real or target.startswith(off_real + os.sep):
                raise BannedError(OFF_LIMITS_MESSAGE)
