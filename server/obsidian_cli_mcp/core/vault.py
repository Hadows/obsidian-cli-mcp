"""Operations on the notes of one vault, through the running Obsidian."""

import contextlib
import json
import os
import re
import tempfile
import time
from datetime import date, datetime

from . import app, commands, js
from .config import Config
from .errors import (AppError, BannedError, ConfigError, CoreError, EditError, NotFoundError, PathError)
from .excalidraw import ExcalidrawMixin
from .focus import keeper_for
from .paths import PathPolicy, clean, exact

# The CLI silently does nothing when its arguments pass about 4,000 bytes (exit code 0, no output).
MAX_ARGS_BYTES = 3000

# How long the focus is watched after a command ends, in seconds (nothing waits for it): the commands that show
# something may come forward late, and a started app shows its window when it likes.
LINGER = 0.3
LINGER_SHOWS = 1.5
LINGER_STARTED = 5.0
_SHOWS = frozenset({"open", "command", commands.EXCALIDRAW_PREFIX + ":open",
                    commands.EXCALIDRAW_PREFIX + ":script"})

HOW_TO_CONFIGURE = (
    "No vault is configured. Write a JSON file with at least {\"vault_path\": \"...\"} and point the "
    "environment variable OBSIDIAN_CLI_MCP_CONFIG at it, or save it as "
    "~/.config/obsidian-cli-mcp/config.json.")

_NOTHING = re.compile(r"^No [A-Za-z ]+ found\.$")
_PROPERTY_TYPES = ("text", "list", "number", "checkbox", "date", "datetime")


class Vault(ExcalidrawMixin):
    def __init__(self, config: Config, runner=app.run_cli, is_running=app.is_running, launcher=app.launch,
                 clock=time.monotonic, sleep=time.sleep, focus=None):
        self.config = config
        self._focus = focus if focus is not None else keeper_for(config.keep_focus)
        self.root = config.vault_path
        self.policy = PathPolicy(self.root, config.off_limits, config.visible_folders)
        self._runner = runner
        self._is_running = is_running
        self._launcher = launcher
        self._clock = clock
        self._sleep = sleep
        self._cli_path = None

    @classmethod
    def from_config(cls, path=None, **replacements) -> "Vault":
        return cls(Config.load(path), **replacements)

    # ------------------------------------------------------------------ app

    def _require_config(self) -> None:
        if not self.config.configured:
            raise ConfigError(HOW_TO_CONFIGURE)

    def _cli_exe(self) -> str:
        if self._cli_path is None:
            self._cli_path = app.find_cli(self.config.obsidian_cli)
        return self._cli_path

    def _argv(self, command, params) -> list:
        return [self._cli_exe(), "vault=" + os.path.basename(self.root), command, *params]

    def _fits(self, command, params) -> bool:
        return sum(len(a.encode("utf-8")) + 3 for a in self._argv(command, params)[1:]) <= MAX_ARGS_BYTES

    def _cli(self, command: str, *params: str, timeout=None) -> str:
        """Run one classified command. An empty or error answer raises."""
        commands.require_runnable(command)
        if not self._fits(command, params):
            raise CoreError("Internal limit: the arguments are too long for the command line.")
        with self._focus.hold(LINGER_SHOWS if command in _SHOWS else LINGER):
            out, err, code = self._runner(self._argv(command, params), timeout or self.config.command_timeout,
                                          cwd=self.root)
        if code != 0:
            raise AppError(f"The Obsidian CLI failed (exit {code}): {(out or err).strip()[:300]}")
        if out == "":
            raise AppError("Obsidian answered nothing: the command did not run. " + err.strip()[:300])
        first = out.strip()
        if first == "Vault not found.":
            raise AppError("Obsidian does not know the configured vault: open it once in Obsidian.")
        if first.startswith("Error:"):
            message = first[len("Error:"):].strip()
            if message.endswith("not found."):
                raise NotFoundError(message)
            raise AppError(f"Obsidian answered an error: {message[:300]}")
        return out

    def _eval(self, template: str, args: dict | None = None, timeout=None):
        """Run a fixed template inside the app and return its data."""
        payload = dict(args or {})
        payload["base"] = self.root.replace("\\", "/")
        payload["off"] = list(self.policy.off_names)
        payload["visible"] = list(self.policy.visible_names)
        code = js.build(template, payload)
        temporary = None
        try:
            if not self._fits("eval", ["code=" + code]):
                handle, temporary = tempfile.mkstemp(prefix="obsidian-cli-mcp-", suffix=".js")
                with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                    stream.write(code)
                code = "eval(require('fs').readFileSync(%s,'utf8'))" % json.dumps(temporary)
            out = self._cli("eval", "code=" + code, timeout=timeout)
        finally:
            if temporary and os.path.exists(temporary):
                os.remove(temporary)
        # The CLI may print the app's console errors ("[error] {}") in front of the answer of the running eval.
        result = out
        while result.startswith("[error]"):
            result = result.partition("\n")[2]
        if not result.startswith("=> "):
            raise AppError(f"Unexpected answer from Obsidian: {out.strip()[:300]}")
        try:
            answer = json.loads(result[3:])
        except ValueError:
            raise AppError(f"Unreadable answer from Obsidian: {out.strip()[:300]}") from None
        if answer.get("ok"):
            return answer.get("data")
        code_name, message = answer.get("code"), answer.get("error", "")
        if code_name == "wrong_vault":
            raise AppError("Obsidian answered for another vault: open the configured vault in Obsidian.")
        if code_name == "not_found":
            raise NotFoundError(message)
        if code_name in ("edit_missing", "edit_repeated"):
            raise EditError(message)
        if code_name == "protected_link":
            raise BannedError(message)
        if code_name in ("exists", "is_folder", "links_setting"):
            raise CoreError(message)
        raise AppError(f"Obsidian reported a failure: {message[:300]}")

    def _check_vault(self) -> None:
        answered = self._cli("vault", "info=path").strip()
        if os.path.normcase(os.path.realpath(answered)) != os.path.normcase(self.root):
            raise _WrongVault("Obsidian answered for another vault than the configured one: open the configured "
                              "vault in Obsidian and close any copy with the same name.")

    def ensure_ready(self) -> None:
        """Start Obsidian when it is closed, wait until it answers, check that the vault is the right one."""
        self._require_config()
        running = self._is_running()
        # A starting app shows its window between the commands, or before the first one: watch the whole start.
        with contextlib.nullcontext() if running else self._focus.hold(LINGER_STARTED):
            self._start_and_wait(running)

    def _start_and_wait(self, running: bool) -> None:
        # A running app answers at once; a just started one needs the whole startup time.
        wait = self.config.startup_timeout if not running else min(20.0, self.config.startup_timeout)
        if not running:
            self._launcher(app.find_app(self.config.obsidian_app, self._cli_exe()), self.root)
        deadline = self._clock() + wait
        if not running:
            while not self._is_running():
                if self._clock() >= deadline:
                    raise AppError("Obsidian was started but its process did not appear. Stop and report it.")
                self._sleep(1)
            # A command sent before the app listens would start a second copy and hang.
            self._sleep(3)
        while True:
            try:
                self._check_vault()
                if running or self._eval("info").get("ready"):
                    return
                problem = "the workspace is still loading"
            except _WrongVault:
                raise
            except AppError as error:
                problem = str(error)
            if self._clock() >= deadline:
                raise AppError(f"Obsidian is not answering ({problem}). Stop and report it.")
            self._sleep(2)

    def info(self) -> dict:
        self.ensure_ready()
        return self._eval("info")

    def status(self) -> dict:
        if not self.config.configured:
            return {"configured": False, "how_to": HOW_TO_CONFIGURE}
        data = self.info()
        return {"configured": True, "vault": self.root, "obsidian": data["version"],
                "excalidraw": data["excalidraw"], "ready": data["ready"], "active_file": data["active_file"]}

    # -------------------------------------------------------------- helpers

    def _stat(self, relative: str) -> dict:
        return self._eval("stat", {"path": relative})

    def _existing(self, path, extensions=None) -> str:
        """Check a path (or a bare note name), make the app ready and return the path of an existing file."""
        relative = self.policy.check(path) if "/" in str(path).replace("\\", "/") else self._check_name(path)
        self.ensure_ready()
        # A bare name of something hidden in the root is only searched for: what the root holds does not count.
        state = self._stat(relative) if self.policy.shown(relative) else {"kind": None}
        if state["kind"] is None and "/" not in relative:
            matches = [m for m in self._eval("resolve", {"name": relative}) if self.policy.shown(m)]
            if len(matches) > 1:
                raise PathError("Several files have this name, give the path: " + "; ".join(sorted(matches)[:10]))
            if matches:
                relative = self.policy.check(matches[0])
                state = self._stat(relative)
        if state["kind"] == "folder":
            raise PathError(f"It is a folder, not a file: {relative}")
        if state["kind"] is None:
            raise NotFoundError(f"Not found: {relative}")
        if extensions:
            self._require_extension(relative, extensions)
        return relative

    def _check_name(self, name) -> str:
        """A bare name may be a file anywhere in the vault: the folder filter applies to what it resolves to."""
        relative = clean(name)
        # A hidden name is not looked up on the disk: a link in the root would change the answer.
        root = self.root if self.policy.shown(relative) else None
        return PathPolicy(root, self.config.off_limits).check(relative)

    def _require_extension(self, relative: str, extensions) -> None:
        if os.path.splitext(relative)[1].lower() not in extensions:
            raise PathError(f"Not a text note this operation handles ({', '.join(extensions)}): {relative}")

    def _require_size(self, *texts) -> None:
        for text in texts:
            if not isinstance(text, str):
                raise CoreError("The content must be a string.")
            if "\x00" in text:
                raise CoreError("The content holds a null character.")
            if len(text.encode("utf-8")) > self.config.max_content_bytes:
                raise CoreError(f"The content is over the limit of {self.config.max_content_bytes} bytes.")

    def _lines(self, out: str) -> list:
        if _NOTHING.match(out.strip()):
            return []
        return [line for line in out.split("\n") if line.strip()]

    # -------------------------------------------------------------- content

    def kind(self, path) -> str | None:
        """'file', 'folder', or None when nothing has this path."""
        relative = self.policy.check(path)
        self.ensure_ready()
        return self._stat(relative)["kind"]

    def make_parents(self, path) -> None:
        """Create the folders above this path."""
        relative = self.policy.check(path)
        self.ensure_ready()
        self._eval("parents", {"path": relative})

    def read(self, path) -> dict:
        relative = self._existing(path, self.config.text_extensions)
        # Not the `read` command: it adds a line break only when the note does not end with one,
        # so its answer cannot tell "a" from "a\n".
        return {"path": relative, "content": self._eval("read", {"path": relative})}

    def create(self, path, content="", overwrite=False) -> dict:
        relative = self.policy.check(path)
        self._require_extension(relative, self.config.text_extensions)
        self._require_size(content)
        self.ensure_ready()
        state = self._stat(relative)
        if state["kind"] == "folder":
            raise PathError(f"It is a folder: {relative}")
        if state["exists"] and not overwrite:
            raise CoreError(f"Already exists: {relative}. Use edit, append, or ask to overwrite it.")
        if state["exists"] and state["kind"] is None:
            raise CoreError(f"A file with this name in another case exists: {relative}")
        params = ["path=" + relative, "content=" + content, "raw"] + (["overwrite"] if state["exists"] else [])
        if relative.lower().endswith(".md") and content and self._fits("create", params):
            self._cli("create", *params)
        else:
            self._eval("write", {"path": relative, "content": content, "inline": False,
                                 "mode": "overwrite" if state["exists"] else "create"})
        if self._eval("read", {"path": relative}) != content:
            raise AppError(f"Written, but reading back gives a different text: {relative}. Stop and report it.")
        return {"path": relative, "overwritten": bool(state["exists"])}

    def append(self, path, content, inline=False) -> dict:
        return self._insert("append", path, content, inline)

    def prepend(self, path, content, inline=False) -> dict:
        return self._insert("prepend", path, content, inline)

    def _insert(self, mode, path, content, inline) -> dict:
        self._require_size(content)
        if not content:
            raise CoreError("Nothing to add.")
        relative = self._existing(path, self.config.text_extensions)
        before = self._eval("read", {"path": relative})
        params = ["path=" + relative, "content=" + content, "raw"] + (["inline"] if inline else [])
        if relative.lower().endswith(".md") and self._fits(mode, params):
            self._cli(mode, *params)
        else:
            self._eval("write", {"path": relative, "content": content, "inline": bool(inline), "mode": mode})
        if not was_inserted(before, content, self._eval("read", {"path": relative})):
            raise AppError(f"Written, but reading back does not match: {relative}. Stop and report it.")
        return {"path": relative}

    def edit(self, path, old_text, new_text) -> dict:
        self._require_size(old_text, new_text)
        if not old_text:
            raise EditError("The old text is empty.")
        relative = self._existing(path, self.config.text_extensions)
        self._eval("edit", {"path": relative, "old": old_text, "new": new_text})
        return {"path": relative}

    # ------------------------------------------------------- move and trash

    def move(self, source, destination) -> dict:
        src = self.policy.check(source)
        dst = self.policy.check(destination)
        self.policy.check_movable(src)
        self.ensure_ready()
        state = self._stat(src)
        if state["kind"] is None:
            raise NotFoundError(f"Not found (give the exact path): {src}")
        folder = state["kind"] == "folder"
        if self._stat(dst)["kind"] == "folder" and exact(dst) != exact(src):
            dst = self.policy.check(dst + "/" + src.rsplit("/", 1)[-1])
        extension = os.path.splitext(src)[1]
        if not folder and os.path.splitext(dst)[1].lower() != extension.lower():
            dst = self.policy.check(dst + extension)
        if src == dst:
            raise CoreError("Source and destination are the same.")
        if folder and exact(dst).startswith(exact(src) + "/"):
            raise CoreError("A folder cannot be moved inside itself.")
        found = self._eval("move_check", {"path": src})
        case_only = exact(src) == exact(dst)
        if not case_only and self._stat(dst)["exists"]:
            raise CoreError(f"The destination already exists: {dst}")
        if folder:
            self._eval("move_folder", {"path": src, "destination": dst}, timeout=self.config.command_timeout * 4)
        else:
            self._eval("parents", {"path": dst})
            self._cli("move", "path=" + src, "to=" + dst, timeout=self.config.command_timeout * 4)
        if self._stat(dst)["kind"] != state["kind"] or (not case_only and self._stat(src)["exists"]):
            raise AppError(f"The move could not be confirmed: {src} -> {dst}. Stop and report it.")
        return {"source": src, "destination": dst, "files": found["files"]}

    def check_move(self, source) -> dict:
        """Raise what would refuse moving this file or folder, without moving it."""
        relative = self.policy.check(source)
        self.policy.check_movable(relative)
        self.ensure_ready()
        state = self._stat(relative)
        if state["kind"] is None:
            raise NotFoundError(f"Not found (give the exact path): {relative}")
        return {"path": relative, **self._eval("move_check", {"path": relative})}

    def link_map(self, paths, names) -> dict:
        """The references that a move of these files can change: made by a path of `paths`, leading to one, or
        naming one of `names` (file names, with and without extension). {"links": [{"source", "group", "link",
        "sub", "target"}], "stale": [notes the app has not indexed yet]}. Off-limits notes are not read; a file
        outside the visible folders is masked."""
        args = {"paths": [self.policy.check(p) for p in paths], "names": list(names)}
        self.ensure_ready()
        return self._eval("link_map", args, timeout=self.config.command_timeout * 4)

    def mentions(self, pairs) -> list:
        """Visible text notes that still write an old path of `pairs` [(old, new)] as text."""
        rows = [{"old": self.policy.check(old), "new": self.policy.check(new)} for old, new in pairs]
        self.ensure_ready()
        return self._eval("mentions", {"pairs": rows, "extensions": list(self.config.text_extensions)},
                          timeout=self.config.command_timeout * 4)

    def trash(self, path) -> dict:
        relative = self.policy.check(path)
        self.policy.check_movable(relative)
        self.ensure_ready()
        state = self._stat(relative)
        if state["kind"] is None:
            raise NotFoundError(f"Not found (give the exact path): {relative}")
        # Not the `delete` command of the CLI, also for a file: without `permanent` it calls
        # app.vault.trash(file, true), so the file goes to the bin of the system whatever the vault setting says
        # (seen in the code of Obsidian 1.16.2).
        where = self._eval("trash", {"path": relative})
        if self._stat(relative)["exists"]:
            raise AppError(f"Still there after the deletion: {relative}. Stop and report it.")
        return {"path": relative, "trash": "system" if where == "system" else "vault .trash"}

    # ----------------------------------------------------------- properties

    def properties(self, path) -> dict:
        relative = self._existing(path, (".md",))
        return self._properties(relative)

    def _properties(self, relative) -> dict:
        out = self._cli("properties", "path=" + relative, "format=json").strip()
        if not out.startswith("{"):
            return {}
        try:
            return json.loads(out)
        except ValueError:
            raise AppError(f"Unreadable properties answer: {out[:200]}") from None

    def set_property(self, path, name, value, type=None) -> dict:
        _check_property_name(name)
        kind, converted = convert_property(value, type)
        relative = self._existing(path, (".md",))
        text = "true" if converted is True else "false" if converted is False else str(converted)
        params = ["name=" + name, "value=" + text, "type=" + kind, "path=" + relative]
        # `property:set type=` also sets the type of that name for the whole vault (types.json), so it is used
        # only when the caller chose a type; an inferred one must not change how other notes are shown.
        simple = type is not None and kind != "list" and text and "\n" not in text and "\\" not in text
        if simple and self._fits("property:set", params):
            self._cli("property:set", *params)
        else:
            self._eval("set_property", {"path": relative, "name": name, "value": converted})
        self._wait_property(relative, lambda found: name in found and same_value(found[name], converted, kind),
                            name)
        return {"path": relative, "name": name, "type": kind}

    def remove_property(self, path, name) -> dict:
        _check_property_name(name)
        relative = self._existing(path, (".md",))
        if name not in self._properties(relative):
            raise NotFoundError(f"The note has no property '{name}'.")
        self._cli("property:remove", "name=" + name, "path=" + relative)
        self._wait_property(relative, lambda found: name not in found, name)
        return {"path": relative, "name": name}

    def _wait_property(self, relative, done, name) -> None:
        """The app indexes properties shortly after the write."""
        deadline = self._clock() + 5
        while not done(self._properties(relative)):
            if self._clock() >= deadline:
                raise AppError(f"The change to the property '{name}' could not be confirmed on {relative}. "
                               "Read the note before doing anything else.")
            self._sleep(0.25)

    # ---------------------------------------------------- links and listing

    def links(self, path) -> list:
        relative = self._existing(path)
        return [p for p in self._lines(self._cli("links", "path=" + relative)) if self.policy.shown(p)]

    def backlinks(self, path) -> list:
        relative = self._existing(path)
        out = self._cli("backlinks", "path=" + relative, "counts", "format=json").strip()
        if not out.startswith("["):
            if _NOTHING.match(out):
                return []
            raise AppError(f"Unexpected backlinks answer: {out[:200]}")
        return [row for row in json.loads(out) if self.policy.shown(row["file"])]

    def unresolved(self, path=None) -> dict:
        relative = self._existing(path, (".md",)) if path else None
        if not relative:
            self.ensure_ready()
        return self._eval("unresolved", {"path": relative})

    def _folder(self, folder) -> str:
        relative = self.policy.check(folder, allow_root=True) if folder else ""
        self.ensure_ready()
        if relative and self._stat(relative)["kind"] != "folder":
            raise NotFoundError(f"Not a folder: {relative}")
        return relative

    def files(self, folder=None, ext=None) -> list:
        if ext and not re.fullmatch(r"\.?[A-Za-z0-9]+", ext):
            raise CoreError("Bad extension.")
        relative = self._folder(folder)
        params = (["folder=" + relative] if relative else []) + (["ext=" + ext.lstrip(".")] if ext else [])
        return [p for p in self._lines(self._cli("files", *params)) if self.policy.shown(p)]

    def folders(self, folder=None) -> list:
        relative = self._folder(folder)
        params = ["folder=" + relative] if relative else []
        return [p for p in self._lines(self._cli("folders", *params))
                if self.policy.shown(p) and p != relative]

    def tags(self, path=None, folder=None) -> dict:
        if path:
            relative = self._existing(path, (".md",))
            out = self._cli("tags", "path=" + relative, "format=json").strip()
            if not out.startswith("["):
                return {}
            return {row["tag"]: 1 for row in json.loads(out)}
        relative = self._folder(folder)
        return self._eval("tags", {"folder": relative or None})

    def tasks(self, path=None, folder=None, state=None) -> list:
        if state not in (None, "todo", "done"):
            raise CoreError("state must be todo or done.")
        params = ["format=json"] + ([state] if state else [])
        relative = ""
        if path:
            params.append("path=" + self._existing(path, (".md",)))
        else:
            relative = self._folder(folder)
        out = self._cli("tasks", *params).strip()
        if not out.startswith("["):
            if _NOTHING.match(out):
                return []
            raise AppError(f"Unexpected tasks answer: {out[:200]}")
        prefix = exact(relative) + "/" if relative else ""
        return [row for row in json.loads(out)
                if self.policy.shown(row["file"]) and exact(row["file"]).startswith(prefix)]

    def open(self, path, new_tab=False) -> dict:
        relative = self._existing(path)
        self._cli("open", "path=" + relative, *(["newtab"] if new_tab else []))
        return {"path": relative}

    def run_command(self, command_id) -> dict:
        allowed = self.config.allowed_plugin_commands
        if (not isinstance(command_id, str) or command_id not in allowed
                or commands.is_banned_command_id(command_id)):
            raise BannedError("Refused: this app command is not in the allowed list of the configuration, "
                              "or it is banned by kind.")
        self.ensure_ready()
        return {"id": command_id, "answer": self._cli("command", "id=" + command_id).strip()}


class _WrongVault(AppError):
    pass


def _check_property_name(name) -> None:
    if not isinstance(name, str) or not name.strip() or re.search(r"[\x00-\x1f=]", name) or len(name) > 200:
        raise CoreError("Bad property name.")


def convert_property(value, kind=None) -> tuple:
    """Return (type, value) with the value checked: the CLI saves a bad checkbox as false."""
    if kind is None:
        kind = ("checkbox" if isinstance(value, bool) else "number" if isinstance(value, (int, float))
                else "list" if isinstance(value, list) else "text")
    if kind not in _PROPERTY_TYPES:
        raise CoreError(f"type must be one of: {', '.join(_PROPERTY_TYPES)}")
    bad = CoreError(f"The value is not a valid {kind}.")
    if kind == "list":
        items = value if isinstance(value, list) else [value]
        if not all(isinstance(i, (str, int, float)) for i in items):
            raise bad
        return kind, items
    if isinstance(value, (list, dict)) or value is None:
        raise bad
    if kind == "checkbox":
        text = str(value).strip().lower()
        if text not in ("true", "false"):
            raise bad
        return kind, text == "true"
    if kind == "number":
        if isinstance(value, bool):
            raise bad
        if isinstance(value, (int, float)):
            return kind, value
        try:
            return kind, int(value)
        except ValueError:
            try:
                return kind, float(value)
            except ValueError:
                raise bad from None
    if kind in ("date", "datetime"):
        text = str(value)
        pattern = r"\d{4}-\d{2}-\d{2}" if kind == "date" else r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?"
        if not re.fullmatch(pattern, text):
            raise bad
        try:
            (date if kind == "date" else datetime).fromisoformat(text)
        except ValueError:
            raise bad from None
        return kind, text
    return kind, str(value)


def same_value(found, wanted, kind) -> bool:
    if kind == "list":
        return isinstance(found, list) and [str(i) for i in found] == [str(i) for i in wanted]
    if kind == "number":
        try:
            return float(found) == float(wanted)
        except (TypeError, ValueError):
            return False
    if kind == "checkbox":
        return found is wanted
    if kind == "datetime":
        return str(found).startswith(wanted)
    return str("" if found is None else found) == wanted


def was_inserted(before: str, content: str, after: str) -> bool:
    """True when `after` is `before` with `content` added, plus at most the newline that separates them."""
    extra = len(after) - len(before) - len(content)
    if not 0 <= extra <= 2:
        return False
    start = 0
    while True:
        at = after.find(content, start)
        if at < 0:
            return False
        rest = after[:at] + after[at + len(content):]
        for left in range(extra + 1):
            first, last = at - left, at - left + extra
            if first >= 0 and rest[first:last].strip("\r\n") == "" and rest[:first] + rest[last:] == before:
                return True
        start = at + 1
