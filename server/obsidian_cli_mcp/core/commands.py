"""Classification of every CLI command known to the server.

A command that is in none of these sets is unknown: the server refuses it until someone classifies it
here. A new command never lifts a ban.
"""

import fnmatch

from .errors import BannedError

# Built by the core itself, with parameters it controls.
USED = frozenset({
    "vault", "help", "eval", "create", "append", "prepend", "move", "properties",
    "property:set", "property:remove", "links", "backlinks", "tasks", "tags", "files", "folders", "open",
})

# `command` runs any app command: only ids listed in the configuration reach it.
CONDITIONAL = frozenset({"command"})

# Subcommands of the Excalidraw plugin offered to callers.
EXCALIDRAW_PREFIX = "obsidian-excalidraw-plugin"
EXCALIDRAW = frozenset({"status", "help", "schema", "skill", "api", "icons", "list", "read", "selection",
                        "open", "create", "apply", "export", "result"})
# Runs code: reachable only through Vault.excalidraw_script, with files of the plugin's skills/.
EXCALIDRAW_SCRIPT = "script"

# Refused whatever the configuration says (patterns).
BANNED = (
    "eval-raw", "dev:*", "devtools", "plugin:*", "plugins:restrict", "theme:*", "snippet:*",
    "history:restore", "restart", "reload", "sync", "sync:*", "publish", "publish:*",
    "obsidian-git*", "remotely-save*",
)

# Known and not offered by any tool.
NOT_OFFERED = frozenset({
    # `delete` ignores the trash setting of the vault (Vault.trash says how): it is not run.
    "aliases", "base:create", "base:query", "base:views", "bases", "commands", "deadends", "delete", "diff", "file",
    "folder", "history", "history:list", "history:open", "history:read", "hotkey", "hotkeys", "orphans",
    "outline", "plugin", "plugins", "plugins:enabled", "property:read", "recents", "rename", "snippets",
    "snippets:enabled", "tab:open", "tabs", "tag", "task", "template:insert", "template:read", "templates",
    "theme", "themes", "unresolved", "vaults", "web", "wordcount", "workspace", "random", "random:read",
    "read", "version",
    EXCALIDRAW_PREFIX,
})

# App command ids (for `command id=`) that no configuration can allow. The ids of the Git, sync, publish and
# remote-save plugins are not here: like every app command they are refused until the configuration lists
# the exact id.
BANNED_COMMAND_IDS = (
    "app:delete-file", "app:reload", "app:quit", "app:open-vault", "*install*", "*uninstall*",
    "editor:delete*", "workspace:delete*", "file-explorer:delete*", "file-recovery:*", "theme:*",
)


def is_banned(command: str) -> bool:
    return any(fnmatch.fnmatchcase(command.lower(), pattern) for pattern in BANNED)


def is_banned_command_id(command_id: str) -> bool:
    return any(fnmatch.fnmatchcase(command_id.lower(), pattern) for pattern in BANNED_COMMAND_IDS)


def classify(command: str) -> str:
    """'used', 'conditional', 'banned', 'not-offered' or 'unknown'."""
    if command.startswith(EXCALIDRAW_PREFIX + ":"):
        sub = command.split(":", 1)[1]
        if sub in EXCALIDRAW:
            return "used"
        return "conditional" if sub == EXCALIDRAW_SCRIPT else "unknown"
    if is_banned(command):
        return "banned"
    if command in USED:
        return "used"
    if command in CONDITIONAL:
        return "conditional"
    if command in NOT_OFFERED:
        return "not-offered"
    return "unknown"


def require_runnable(command: str) -> None:
    """Last gate before the CLI is executed."""
    state = classify(command)
    if state not in ("used", "conditional"):
        raise BannedError(f"Refused: the command '{command}' is {state} and is not run by this server.")
