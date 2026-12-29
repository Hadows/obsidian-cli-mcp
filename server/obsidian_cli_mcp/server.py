"""The MCP server: validation by types, a call to the core, errors as ToolError. No logic of its own."""

import functools
import threading
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .core import AppError, Config, ConfigError, CoreError, Vault
from .core import commands

INSTRUCTIONS = (
    "Work on the notes of one Obsidian vault through the running app. Paths are relative to the vault, with "
    "forward slashes; a note may also be given by its bare name when it is unique. There is no text search: "
    "use your own search tool on the files. If a tool says Obsidian does not start or answer, stop and report "
    "it: never fall back to writing the notes on disk. Refusals are rules, not errors to work around.")

STOP = " Stop and report this; do not fall back to reading or writing the notes on disk."


def build_server(vault: Vault | None = None) -> MCPServer:
    server = MCPServer("obsidian", instructions=INSTRUCTIONS, log_level="WARNING")
    problem = None
    if vault is None:
        try:
            vault = Vault(Config.load())
        except ConfigError as error:
            vault, problem = Vault(Config()), str(error)
    lock = threading.RLock()

    def guarded(function):
        @functools.wraps(function)
        def call(*args, **kwargs):
            with lock:
                if problem:
                    raise ToolError(problem)
                try:
                    return function(*args, **kwargs)
                except AppError as error:
                    raise ToolError(str(error) + STOP) from None
                except CoreError as error:
                    raise ToolError(str(error)) from None
        return call

    def tool(function):
        return server.tool()(guarded(function))

    @server.tool()
    def status() -> dict:
        """State of the app and the vault: running versions of Obsidian and Excalidraw, active file."""
        with lock:
            if problem:
                return {"configured": False, "error": problem}
            try:
                return vault.status()
            except AppError as error:
                raise ToolError(str(error) + STOP) from None
            except CoreError as error:
                raise ToolError(str(error)) from None

    @tool
    def read_note(path: str, start: int = 0, max_chars: int | None = None) -> dict:
        """Read a note. Long notes come in pieces: call again with start = next_start."""
        data = vault.read(path)
        size = min(max_chars or vault.config.max_read_chars, vault.config.max_read_chars)
        content = data["content"]
        piece = content[max(start, 0):max(start, 0) + size]
        result = {"path": data["path"], "content": piece, "length": len(content)}
        if max(start, 0) + len(piece) < len(content):
            result["next_start"] = max(start, 0) + len(piece)
        return result

    @tool
    def write_note(path: str, content: str, mode: Literal["create", "overwrite", "append", "prepend"] = "create",
                   inline: bool = False) -> dict:
        """Create a note (fails if it exists), overwrite it, or add text at its end or start (after the
        properties). inline=true adds without a line break. To change a passage use edit_note."""
        if mode in ("create", "overwrite"):
            return vault.create(path, content, overwrite=mode == "overwrite")
        return (vault.append if mode == "append" else vault.prepend)(path, content, inline=inline)

    @tool
    def edit_note(path: str, old_text: str, new_text: str) -> dict:
        """Replace one passage of a note. old_text must be found exactly once, else nothing is written."""
        return vault.edit(path, old_text, new_text)

    @tool
    def move(source: str, destination: str) -> dict:
        """Move or rename a file or a folder; Obsidian rewrites the links. destination is the new full path,
        or an existing folder to move into."""
        return vault.move(source, destination)

    @tool
    def trash(path: str) -> dict:
        """Delete a file or a folder to the trash (never permanently). Only when the user asked for it."""
        return vault.trash(path)

    @tool
    def properties(path: str, action: Literal["read", "set", "remove"] = "read", name: str | None = None,
                   value: Any = None,
                   type: Literal["text", "list", "number", "checkbox", "date", "datetime"] | None = None) -> dict:
        """Read, set or remove the properties (frontmatter) of a note. A list value is a JSON array. Give type
        only to choose the type of that property name for the whole vault; without it the value alone is written."""
        if action == "read":
            return {"path": path, "properties": vault.properties(path)}
        if not name:
            raise ToolError("set and remove need name.")
        if action == "remove":
            return vault.remove_property(path, name)
        return vault.set_property(path, name, value, type)

    @tool
    def links(kind: Literal["outgoing", "backlinks", "unresolved"], path: str | None = None) -> dict:
        """Links of a note (outgoing, backlinks) or unresolved links of one note or of the whole vault."""
        if kind == "unresolved":
            return {"unresolved": vault.unresolved(path)}
        if not path:
            raise ToolError("outgoing and backlinks need path.")
        return {kind: vault.links(path) if kind == "outgoing" else vault.backlinks(path)}

    @tool
    def list(kind: Literal["files", "folders", "tags", "tasks"], folder: str | None = None,
             path: str | None = None, ext: str | None = None,
             state: Literal["todo", "done"] | None = None, offset: int = 0) -> dict:
        """List files, folders, tags (with note counts) or tasks, of the vault, of a folder or (tags, tasks)
        of one note. ext filters files; state filters tasks. Long lists continue with offset = next_offset."""
        if kind == "tags":
            return {"tags": vault.tags(path=path, folder=folder)}
        if kind == "files":
            rows = vault.files(folder=folder, ext=ext)
        elif kind == "folders":
            rows = vault.folders(folder=folder)
        else:
            rows = vault.tasks(path=path, folder=folder, state=state)
        offset = max(offset, 0)
        page = rows[offset:offset + vault.config.max_items]
        result = {kind: page, "total": len(rows)}
        if offset + len(page) < len(rows):
            result["next_offset"] = offset + len(page)
        return result

    @tool
    def open_note(path: str, new_tab: bool = False) -> dict:
        """Show a file in Obsidian, without taking the focus from the window in use (key keep_focus)."""
        return vault.open(path, new_tab=new_tab)

    @tool
    def excalidraw(command: Literal["status", "help", "schema", "skill", "api", "icons", "list", "read",
                                    "selection", "open", "create", "apply", "export", "result"],
                   request: dict | None = None) -> dict:
        """The Excalidraw plugin's own command obsidian-excalidraw-plugin:<command>. request holds its fields
        (path, elements, operations, ...); use command=schema with request {"action": "<command>"} to see them."""
        return vault.excalidraw(command, request)

    if vault.config.allowed_plugin_commands:
        allowed = ", ".join(c for c in vault.config.allowed_plugin_commands
                            if not commands.is_banned_command_id(c))

        def run_command(id: str) -> dict:
            return vault.run_command(id)

        run_command.__doc__ = f"Run one of the allowed app commands: {allowed}."
        tool(run_command)

    return server
