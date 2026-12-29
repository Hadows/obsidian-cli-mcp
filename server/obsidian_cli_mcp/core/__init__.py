"""Core of obsidian-cli-mcp: standard library only, no MCP dependency.

Public interface (everything else is internal):

    from obsidian_cli_mcp.core import Vault
    vault = Vault.from_config()            # or Vault.from_config("path/to/config.json")

    vault.status()                                      -> dict
    vault.ensure_ready()                                # start Obsidian if closed, check the open vault
    vault.read(path)                                    -> {"path", "content"}
    vault.create(path, content, overwrite=False)        -> {"path"}
    vault.append(path, content, inline=False)           -> {"path"}
    vault.prepend(path, content, inline=False)          -> {"path"}
    vault.edit(path, old_text, new_text)                -> {"path"}
    vault.move(source, destination)                     -> {"source", "destination", ...}
    vault.check_move(source)                            # raises what would refuse the move
    vault.link_map(paths, names)                        -> {"links": [...], "stale": [...]}
    vault.mentions(pairs)                               -> [{"file", "path"}]  (old paths left as text)
    vault.trash(path)                                   -> {"path"}
    vault.properties(path)                              -> dict
    vault.set_property(path, name, value, type=None)    -> {"path", "name"}
    vault.remove_property(path, name)                   -> {"path", "name"}
    vault.links(path) / vault.backlinks(path)           -> list
    vault.unresolved(path=None)                         -> dict
    vault.files(folder=None, ext=None) / vault.folders(folder=None) -> list
    vault.tags(path=None, folder=None)                  -> dict
    vault.tasks(path=None, folder=None, state=None)     -> list
    vault.open(path, new_tab=False)                     -> {"path"}
    vault.run_command(command_id)                       # only exact ids listed in the configuration

    vault.kind(path)                                    -> "file" | "folder" | None
    vault.make_parents(path)

    vault.excalidraw(command, request=None)             -> dict   (obsidian-excalidraw-plugin:<command>)
    vault.excalidraw_script(script_file, request)       -> dict   (only files under the plugin's skills/)
    vault.export_drawing(path, destination, **fields)   -> dict   (PNG or SVG to a file that is not a note)
    vault.check_destination(destination)                # raises where such a file may not be written
    vault.measure_texts(texts, font)                    -> list of widths
    vault.app_theme()                                   -> "dark" | "light", as Obsidian shows now
    vault.drawing_tabs(path)                            -> list of tab ids
    vault.close_drawing(path, keep=())                  -> number of tabs closed
    vault.temporary_path(kind, suffix) / vault.remove_temporary(path)   # the product's own files only

    vault.config.skills                                 -> {skill name: settings}, from the key `skills`

On Windows, while a command runs and the app starts, the focus stays where the user left it (module focus,
configuration key keep_focus, on by default): nothing to call, and it never makes a command fail.

All errors derive from CoreError. An AppError means Obsidian could not be driven: the caller must stop
and report it, never fall back to writing the files on disk.
"""

from .config import Config
from .errors import (AppError, BannedError, ConfigError, CoreError, EditError, ExcalidrawError,
                     NotFoundError, PathError)
from .vault import Vault

__all__ = ["Vault", "Config", "CoreError", "AppError", "BannedError", "ConfigError", "EditError",
           "ExcalidrawError", "NotFoundError", "PathError"]
