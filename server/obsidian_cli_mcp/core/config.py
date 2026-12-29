"""Configuration: one JSON file per vault.

Lookup order: explicit path, environment variable OBSIDIAN_CLI_MCP_CONFIG, per-user default file
(~/.config/obsidian-cli-mcp/config.json). The working folder is never used.
"""

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .errors import ConfigError

ENV_VAR = "OBSIDIAN_CLI_MCP_CONFIG"

KEYS = {"vault_path", "off_limits", "visible_folders", "text_extensions", "allowed_plugin_commands",
        "work_folder", "obsidian_cli", "obsidian_app", "keep_focus", "timeouts", "limits", "skills"}
TIMEOUT_KEYS = {"command", "startup"}
LIMIT_KEYS = {"max_content_bytes", "max_read_chars", "max_items"}


def default_config_file() -> Path:
    return Path.home() / ".config" / "obsidian-cli-mcp" / "config.json"


@dataclass(frozen=True)
class Config:
    vault_path: str | None = None
    off_limits: tuple = ()
    visible_folders: tuple = ()
    text_extensions: tuple = (".md", ".canvas", ".base")
    allowed_plugin_commands: tuple = ()
    work_folder: str = ""
    obsidian_cli: str | None = None
    obsidian_app: str | None = None
    # Windows: Obsidian, driven or started, never takes the focus from the window in use.
    keep_focus: bool = True
    command_timeout: float = 30.0
    startup_timeout: float = 90.0
    max_content_bytes: int = 2_000_000
    max_read_chars: int = 200_000
    max_items: int = 1000
    source: str | None = field(default=None, compare=False)
    # Settings of the skills, by skill name. The core only checks the shape: each skill checks its own fields.
    skills: dict = field(default_factory=dict, compare=False)

    @property
    def configured(self) -> bool:
        return self.vault_path is not None

    @classmethod
    def load(cls, path=None, environ=None) -> "Config":
        """Return the configuration; an empty one when no file is declared anywhere."""
        environ = os.environ if environ is None else environ
        declared = path or environ.get(ENV_VAR)
        if declared:
            file = Path(declared).expanduser()
            if not file.is_file():
                raise ConfigError(f"Configuration file not found: {file}")
        else:
            file = default_config_file()
            if not file.is_file():
                return cls()
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as error:
            raise ConfigError(f"Cannot read the configuration file {file}: {error}") from None
        return cls.from_dict(data, base=file.resolve().parent, source=str(file))

    @classmethod
    def from_dict(cls, data, base=None, source=None) -> "Config":
        if not isinstance(data, dict):
            raise ConfigError("The configuration must be a JSON object.")
        # A misspelt key would silently drop a protection: unknown keys are errors.
        unknown = sorted(set(data) - KEYS)
        if unknown:
            raise ConfigError(f"Unknown configuration keys: {', '.join(unknown)}")
        timeouts = _section(data, "timeouts", TIMEOUT_KEYS)
        limits = _section(data, "limits", LIMIT_KEYS)
        vault = data.get("vault_path")
        if not isinstance(vault, str) or not vault.strip():
            raise ConfigError("The configuration needs vault_path.")
        root = Path(vault).expanduser()
        if not root.is_absolute():
            root = Path(base or ".") / root
        if not root.is_dir():
            raise ConfigError(f"vault_path is not a folder: {root}")
        values = {"vault_path": os.path.realpath(root), "source": source}
        for key in ("off_limits", "visible_folders", "text_extensions", "allowed_plugin_commands"):
            if key in data:
                items = data[key]
                if not isinstance(items, list) or not all(isinstance(i, str) and i.strip() for i in items):
                    raise ConfigError(f"{key} must be a list of non-empty strings.")
                values[key] = tuple(items)
        # Ids are compared as written: a pattern would match nothing while looking as if it did.
        if any(set("*?[") & set(i) for i in values.get("allowed_plugin_commands", ())):
            raise ConfigError("allowed_plugin_commands takes exact command ids, without wildcards (*, ?, [).")
        if "text_extensions" in values:
            values["text_extensions"] = tuple(e.lower() if e.startswith(".") else "." + e.lower()
                                              for e in values["text_extensions"])
        for key in ("work_folder", "obsidian_cli", "obsidian_app"):
            if data.get(key) is not None:
                if not isinstance(data[key], str):
                    raise ConfigError(f"{key} must be a string.")
                values[key] = data[key]
        if "keep_focus" in data:
            if not isinstance(data["keep_focus"], bool):
                raise ConfigError("keep_focus must be true or false.")
            values["keep_focus"] = data["keep_focus"]
        if "command" in timeouts:
            values["command_timeout"] = float(timeouts["command"])
        if "startup" in timeouts:
            values["startup_timeout"] = float(timeouts["startup"])
        for key, value in limits.items():
            values[key] = int(value)
        if "skills" in data:
            skills = data["skills"]
            if not isinstance(skills, dict) or not all(isinstance(v, dict) for v in skills.values()):
                raise ConfigError("skills must be an object with one object for each skill.")
            values["skills"] = skills
        return cls(**values)


def _section(data, name, allowed):
    section = data.get(name, {})
    if not isinstance(section, dict) or set(section) - allowed:
        raise ConfigError(f"{name} must be an object with keys among: {', '.join(sorted(allowed))}")
    return section
