"""The `obsidian-excalidraw-plugin:*` commands, with every path of the request checked."""

import json
import os
import re
import shutil
import urllib.parse
import uuid

from . import commands
from .errors import AppError, BannedError, CoreError, ExcalidrawError, PathError
from .paths import OFF_LIMITS_MESSAGE

# Every file that the product creates for itself in the vault starts with this: only these can be removed
# permanently.
TEMPORARY_PREFIX = "obsidian-cli-mcp-"

PLUGIN_ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SKILLS_DIR = os.path.join(PLUGIN_ROOT, "skills")

# Keys of a request whose value is a file or folder of the vault.
_PATH_KEYS = frozenset({"path", "template", "folder", "asset", "file"})
# Keys that would bypass the checks or run code.
_REFUSED_KEYS = frozenset({"input", "json", "script", "trusted"})
_NEEDS_PATH = frozenset({"read", "selection", "open", "create", "apply", "export", "script"})
_WRITES = frozenset({"create", "apply", "export", "script"})
# Commands that show what a drawing embeds.
_SHOWS_EMBEDS = frozenset({"read", "selection", "open", "apply", "export", "script"})
_LINKS = re.compile(r"\[\[([^\]|#]+)|\]\(<?([^)>]+)>?\)")


class ExcalidrawMixin:
    """Part of Vault: uses self.policy, self.config, self._cli, self._eval, self._fits."""

    def excalidraw(self, command: str, request: dict | None = None) -> dict:
        """Run `obsidian-excalidraw-plugin:<command>` with a request made of the plugin's own fields."""
        if command not in commands.EXCALIDRAW:
            raise BannedError(f"Refused: '{command}' is not an offered Excalidraw command. Offered: "
                              + ", ".join(sorted(commands.EXCALIDRAW)))
        return self._excalidraw(command, self._checked_request(command, request))

    def excalidraw_script(self, script_file: str, request: dict) -> dict:
        """Run a script shipped under the plugin's skills/ on a drawing. Never offered as a tool."""
        real = os.path.realpath(script_file)
        skills = os.path.realpath(SKILLS_DIR)
        if not os.path.normcase(real).startswith(os.path.normcase(skills) + os.sep) or \
                os.path.splitext(real)[1].lower() not in (".md", ".js") or not os.path.isfile(real):
            raise BannedError("Refused: only script files shipped under the plugin's skills/ folder can run.")
        data = self._checked_request("script", request)
        with open(real, encoding="utf-8-sig") as stream:
            code = stream.read()
        temporary = self.temporary_path("script", ".md")
        self.ensure_ready()
        self._eval("write", {"path": temporary, "content": code, "inline": False, "mode": "create"})
        try:
            data["script"], data["trusted"] = temporary, True
            return self._excalidraw("script", data)
        finally:
            self._eval("remove_own_file", {"path": temporary})

    # ------------------------------------------------- what a drawing skill needs beside the plugin's commands

    def temporary_path(self, kind: str, suffix: str) -> str:
        """A new vault path for a short-lived file of the product, in the work folder."""
        name = f"{TEMPORARY_PREFIX}{kind}-{uuid.uuid4().hex}{suffix}"
        return f"{self.config.work_folder}/{name}" if self.config.work_folder else name

    def remove_temporary(self, path: str) -> None:
        """Remove permanently a file that the product made for itself, and no other."""
        relative = self.policy.check_output(path)  # the work folder need not be among the visible ones
        if not relative.rsplit("/", 1)[-1].startswith(TEMPORARY_PREFIX):
            raise BannedError("Refused: only the product's own temporary files are removed this way.")
        self.ensure_ready()
        self._eval("remove_own_file", {"path": relative})

    def measure_texts(self, texts: list, font: str) -> list:
        """Widths of one-line texts, as the canvas of the app draws them with this CSS font."""
        if not isinstance(font, str) or not all(isinstance(t, str) for t in texts):
            raise CoreError("The texts and the font must be strings.")
        self.ensure_ready()
        return self._eval("measure", {"texts": list(texts), "font": font}) if texts else []

    def app_theme(self) -> str:
        """'dark' or 'light': what Obsidian shows now."""
        self.ensure_ready()
        return self._eval("theme")

    def drawing_tabs(self, path: str) -> list:
        """Ids of the tabs that show this drawing. Take it before opening, and pass it to close_drawing."""
        relative = self.policy.check(path)
        self.ensure_ready()
        return self._eval("drawing_tabs", {"path": relative})

    def close_drawing(self, path: str, keep=()) -> int:
        """Save and close the tabs of this drawing, except those listed in keep (the ones the user had)."""
        relative = self.policy.check(path)
        self.ensure_ready()
        return self._eval("close_tabs", {"path": relative, "keep": list(keep)})

    def export_drawing(self, path: str, destination: str, **fields) -> dict:
        """PNG or SVG of a drawing, written to a file that is not among the notes (also outside the vault).
        fields are the plugin's own: theme, scale, padding, area, source."""
        destination = os.path.abspath(destination)
        suffix = os.path.splitext(destination)[1].lower()
        if suffix not in (".png", ".svg"):
            raise PathError("The exported file must end in .png or .svg.")
        if "out" in fields or "path" in fields:
            raise CoreError("path and out are set by export_drawing.")
        self.check_destination(destination)
        temporary = self.temporary_path("export", suffix)
        try:
            answer = self.excalidraw("export", {**fields, "path": path, "out": temporary})
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            shutil.copyfile(os.path.join(self.root, temporary), destination)
        finally:
            if os.path.exists(os.path.join(self.root, temporary)):
                self.remove_temporary(temporary)
        return answer

    def check_destination(self, destination: str) -> None:
        """Raise unless a file made out of a drawing may be written there: not among the notes, not off-limits."""
        destination = os.path.abspath(destination)
        for candidate in (destination, os.path.realpath(destination)):
            root = os.path.normcase(self.root).rstrip(os.sep) + os.sep
            if not os.path.normcase(candidate).startswith(root):
                continue
            relative = candidate[len(root):].replace(os.sep, "/")
            if self.policy.is_off(relative):
                raise BannedError(OFF_LIMITS_MESSAGE)
            if self.policy.shown(relative):
                raise PathError("The exported file would land among the notes: give a path outside them.")

    def _wait_until_seen(self, relative: str) -> None:
        """A file written on disk is known to the app only after a moment."""
        deadline = self._clock() + 10
        while self._stat(relative)["kind"] != "file":
            if self._clock() >= deadline:
                raise AppError(f"Obsidian does not see the request file: {relative}. Stop and report it.")
            self._sleep(0.1)

    def _checked_request(self, command, request) -> dict:
        data = json.loads(json.dumps(request or {}))  # a private copy, JSON types only
        if not isinstance(data, dict):
            raise CoreError("The request must be an object.")
        if set(data) & _REFUSED_KEYS:
            raise BannedError("Refused keys in the request: input, json, script and trusted are not accepted.")
        data.pop("apiVersion", None)
        data.pop("command", None)
        if command in _NEEDS_PATH:
            if not data.get("path"):
                raise PathError(f"'{command}' needs an explicit path: the active view is never used.")
        self._check_values(data, None)
        if "path" in data and not str(data["path"]).lower().endswith((".md", ".excalidraw")):
            raise PathError("The drawing path must include its extension (.excalidraw.md).")
        if command in _WRITES and not data.get("requestId"):
            data["requestId"] = "ocm-" + uuid.uuid4().hex[:24]
        return data

    def _check_values(self, node, key) -> None:
        if isinstance(node, dict):
            for name, value in node.items():
                if name == "out" or name in _PATH_KEYS:
                    if not isinstance(value, str):
                        raise PathError(f"'{name}' must be a path string.")
                    if name == "out":
                        node[name] = self.policy.check_output(value)
                        if not node[name].lower().endswith((".png", ".svg")):
                            raise PathError("'out' must end in .png or .svg.")
                    else:
                        node[name] = self.policy.check(value)
                else:
                    self._check_values(value, name)
        elif isinstance(node, list):
            for value in node:
                self._check_values(value, key)
        elif isinstance(node, str):
            for match in _LINKS.finditer(node):
                target = urllib.parse.unquote(match.group(1) or match.group(2))
                if self.policy.is_off(target.strip()):
                    raise BannedError(OFF_LIMITS_MESSAGE)

    def _excalidraw(self, command: str, data: dict) -> dict:
        full = f"{commands.EXCALIDRAW_PREFIX}:{command}"
        self.ensure_ready()
        if command in _SHOWS_EMBEDS or (command == "create" and data.get("template")):
            drawing = data.get("template") if command == "create" else data["path"]
            if self._stat(drawing)["kind"] == "file" and self._eval("embeds_off", {"path": drawing}):
                raise BannedError("Refused: the drawing embeds or links a file in an off-limits folder.")
        temporary = None
        try:
            params = []
            if data:
                body = json.dumps({"apiVersion": 1, "command": command, **data}, ensure_ascii=False,
                                  separators=(",", ":"))
                params = ["json=" + body]
                if not self._fits(full, params):
                    relative = self.temporary_path("request", ".json")
                    temporary = os.path.join(self.root, relative)
                    with open(temporary, "w", encoding="utf-8", newline="") as stream:
                        stream.write(body)
                    self._wait_until_seen(relative)
                    params = ["input=" + relative]
            out = self._cli(full, *params, timeout=self.config.command_timeout * 4)
        finally:
            if temporary and os.path.exists(temporary):
                os.remove(temporary)
        try:
            answer = json.loads(out)
        except ValueError:
            raise AppError(f"Unreadable Excalidraw answer: {out.strip()[:300]}") from None
        if not answer.get("ok"):
            error = answer.get("error") or {}
            raise ExcalidrawError(
                f"{error.get('code', 'FAILED')}: {error.get('message', '')} "
                f"(field: {error.get('field')}; mutation: {answer.get('mutation')}; "
                f"persistence: {answer.get('persistence')}). {error.get('recovery', '')}".strip())
        if command == "list":
            listing = answer.get("data") or {}
            listing["paths"] = [p for p in listing.get("paths", []) if self.policy.shown(p)]
            listing.pop("total", None)  # it would count drawings that are not listed
        answer.pop("session", None)
        return answer
