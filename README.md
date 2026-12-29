# obsidian-cli-mcp

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/example-dark.png">
  <img alt="How an agent edits a note: it asks the MCP server, which checks path and vault and drives Obsidian; the note is read back." src="docs/example-light.png">
</picture>

*Drawn by the included `excalidraw` skill from [examples/scene.py](examples/scene.py), with the default palette and icons.*

An MCP server that lets an agent work on an Obsidian vault **through the running app**, using only the official
Obsidian command line.

What sets it apart from other servers with a similar name: no community plugin of its own and no direct file
editing; it starts Obsidian when it is closed, checks that the open vault is the configured one, verifies what
it writes, and has bans that no request can lift.

While it works, Obsidian does not get in your way: if a command or the start of the app brings it to the front,
the window you were working in gets the focus back at once (Windows only, see `keep_focus`).

## What it needs

- Obsidian with the command line interface enabled (Settings, General) and an installer that ships
  `Obsidian.com` on Windows.
- Python 3.11 or later. `uv` is used by the plugin manifest and to build the environment.
- For the `excalidraw` tool: the Excalidraw plugin, in a version that has its own command line.
- "Automatically update internal links" enabled (Settings, Files and links): without it, moves are refused.

## Tried on

Windows 11, Obsidian 1.16.2 (installer 1.16.2), Excalidraw plugin 2.30.2, Python 3.11, `mcp` 2.3.0.
**Windows only**: the code paths for macOS and Linux have never been run.

## Install

Write the configuration file of your vault first (see "Configure"): the install asks for its path.

### Claude Code

One step, with Claude Code 2.1.275 or later and `uv` on the PATH (the server's environment is built at the first
start):

```
/plugin install obsidian-cli-mcp --marketplace Hadows/obsidian-cli-mcp
```

With an earlier version: `/plugin marketplace add Hadows/obsidian-cli-mcp`, then
`/plugin install obsidian-cli-mcp@obsidian-cli-mcp`.

Tried from the shell, with `claude plugin install obsidian-cli-mcp --marketplace <path>` (Claude Code 2.1.357) on a
local copy of this folder, not with an install from GitHub.

### Other MCP clients

Download the repository and build the environment:

```sh
cd obsidian-cli-mcp/server
uv sync
```

Then register the server with the interpreter of the environment, as here for Claude Code:

```sh
claude mcp add obsidian \
  -e PYTHONPATH=/abs/path/obsidian-cli-mcp/server \
  -e OBSIDIAN_CLI_MCP_CONFIG=/abs/path/config.json \
  -- /abs/path/obsidian-cli-mcp/server/.venv/Scripts/python.exe -P -m obsidian_cli_mcp
```

(`.venv/bin/python` outside Windows.)

## Configure

One JSON file per vault; see `examples/config.example.json`. It is looked up in this order: an explicit path (from
code), the environment variable `OBSIDIAN_CLI_MCP_CONFIG`, `~/.config/obsidian-cli-mcp/config.json`. The working
folder is never used. A relative `vault_path` is relative to the configuration file.

| Key | Meaning |
|---|---|
| `vault_path` | The vault folder (required). Its name is the vault name. |
| `off_limits` | Folders that no operation may read, list or change. |
| `visible_folders` | If not empty, the only folders or files the tools and the drawing skill work in. A bare name is looked for only among them: a file elsewhere, also in the vault root, is reported as not found. |
| `text_extensions` | Files that can be read and edited as text. |
| `allowed_plugin_commands` | Exact app command ids that the `run_command` tool may run, without wildcards; empty (the default) means no such tool. |
| `work_folder` | Visible folder for short-lived Excalidraw request files (vault root if empty). |
| `obsidian_cli`, `obsidian_app` | Paths, when they are not found automatically. |
| `keep_focus` | `true` (default): when Obsidian takes the focus from another window, at a command or at its start, that window gets it back; `false` switches this off. The focus passes to Obsidian for some hundredths of a second first. An Obsidian that you pick (click, Alt+Tab, taskbar), or that was already in front, is left there. To give the focus back an empty mouse movement is sent, which Windows requires. No effect outside Windows. |
| `timeouts`, `limits` | Seconds for a command and for starting the app; content, read and list sizes. |
| `skills` | Settings of the skills, one object for each skill name (see "Skills"). |

Unknown keys are errors, so that a typo cannot silently drop a protection. With no configuration only `status`
answers, and it says how to configure.

## Tools

| Tool | What it does |
|---|---|
| `status` | App and vault state, running versions, active file. |
| `read_note` | Read a note, in pieces when long. |
| `write_note` | Create, overwrite (explicitly), append or prepend. |
| `edit_note` | Replace a passage found exactly once. |
| `move` | Move or rename files and folders; links are rewritten by Obsidian. |
| `trash` | Delete to the trash, never permanently. |
| `properties` | Read, set, remove properties. |
| `links` | Outgoing links, backlinks, unresolved links. |
| `list` | Files, folders, tags, tasks. |
| `open_note` | Show a file in the app. |
| `excalidraw` | The plugin's own commands (all but `script`). |
| `run_command` | Only when `allowed_plugin_commands` is not empty. |

There is no text search: the Obsidian command line has none.

## Bans

- Off-limits folders, in any spelling (case, slashes, `..`, links and junctions, short names, names resolved by
  the app). Refusals happen before the app is asked. Their entries are removed from every list. Letters that any
  case mapping equates count as the same (`ß` and `ss`, the forms of the Greek sigma): in doubt, refused.
- A move is refused when a note in an off-limits folder links to the moved files, because Obsidian would
  rewrite it. A folder that contains an off-limits folder cannot be moved or deleted.
- Hidden folders (`.obsidian`, `.trash`, any name starting with a dot).
- App commands of Git, sync, publish and remote-save plugins (`obsidian-git*`, `remotely-save*`, `sync:*`,
  `publish:*`), unless `allowed_plugin_commands` lists the exact id.
- Whatever the configuration says: the command line's own sync and publish commands; plugin, theme and snippet
  installation and switching; restricted mode; developer commands; permanent deletion; free `eval` and free
  `command`.
- Commands of the CLI that the server does not know are refused until classified in
  `server/obsidian_cli_mcp/core/commands.py`.

### Limits of the bans

- They protect only what goes through this server. An agent with file or shell tools needs its own rules.
- `visible_folders` narrows the work, `off_limits` is the protection. In particular:
  - a drawing in a visible folder may embed notes that are not visible, and `out` of an `excalidraw` export may
    name a file outside the visible folders;
  - a move lets Obsidian rewrite links in notes that are not visible;
  - the short-lived files of `work_folder` are not checked against `visible_folders`.
- Whoever can edit the configuration or the code can change them.
- The text of an allowed note may mention or link an off-limits note; the link text is returned as written.
- Before a move, links are checked in notes; `.canvas` files inside an off-limits folder are not checked.
- A file of an off-limits folder embedded in an Excalidraw drawing blocks reading and exporting that drawing;
  it relies on the app's link index.
- A listed Git, sync or publish command does whatever its plugin does, on the whole vault: `off_limits` and
  `visible_folders` do not restrict it. Some of these commands discard changes or delete data: list only what you
  mean to run.

## Skills

### excalidraw

`skills/excalidraw/` draws diagrams from a short Python scene through the Excalidraw plugin: a palette, icons,
links to notes, a report of overlaps, a PNG as the app shows it, and no overwriting of a drawing changed by hand.
It needs Python 3.11 or later, no package to install, and the plugin with its own command line.

Installed as a plugin, the skill comes with it. Without that, let a skill of your vault tell the agent to read
`skills/excalidraw/SKILL.md` and to run its script with `--config <your configuration>`.

Everything has a default. `skills.excalidraw` in the configuration replaces what is yours; file paths are relative to
the configuration file, folders are vault paths.

| Key | Meaning |
|---|---|
| `palette` | A file with the colours that replace the default ones (see below). |
| `theme` | `auto` (default), `light` or `dark` (see below). |
| `icons`, `icon_library` | A Markdown catalogue and its `.excalidrawlib`, instead of the Lucide icons. Together. |
| `series` | List of `{"folders": [...], "file": "..."}`: conventions for the diagrams of those folders. |
| `reply_language`, `text_language` | Languages of the replies and of the texts in the diagrams. |
| `link_folders` | Folders whose notes may be linked (all visible ones if absent). |

**Palette.** A palette of yours only overrides: it names the values that change, all or some, and everything else
keeps the default. It cannot add or remove colours, shades or neutrals: an unknown name is an error that lists the
valid ones. `roles` gives your own names to neutrals, colours and shades; scenes then use those names. The default
names are the keys of `skills/excalidraw/palette.json`.

```json
{
  "roles": { "colors": { "blue": "azure" } },
  "neutral": { "ink": "#000000" },
  "colors": { "azure": { "line": "#1c7ed6" } }
}
```

Colours are written as the light theme shows them; Obsidian inverts their lightness in the dark one.

**Theme.** `theme` is the theme saved in the drawing and used for the PNG (`--light` and `--dark` force the PNG).
`auto` takes the one Obsidian shows while the drawing is built, which follows the operating system unless you chose
otherwise in Obsidian. A drawing cannot by itself follow whoever opens it later: the Excalidraw plugin shows the
saved theme, unless its option to make existing drawings match the Obsidian theme (`matchThemeAlways`, off by
default) is on. With that option Obsidian's theme wins over the saved one, forced or not.

The default colours are from [Open Color](https://yeun.github.io/open-color/) (MIT License, Copyright (c) heeyeun).
The default icons are Lucide, inserted by the plugin: none is shipped here.

## Using the core from a skill

`obsidian_cli_mcp.core` needs the standard library only. A script under `skills/<name>/scripts/` imports it by a
path relative to itself:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "server"))
from obsidian_cli_mcp.core import Vault

vault = Vault.from_config()          # the vault comes from the configuration, not the working folder
vault.create("Drawings/notes.md", "text")
vault.excalidraw("create", {"path": "Drawings/Flow.excalidraw.md", "elements": [
    {"type": "rectangle", "id": "a", "x": 0, "y": 0, "width": 200, "height": 80, "label": {"text": "Start"}}]})
vault.excalidraw("open", {"path": "Drawings/Flow.excalidraw.md"})   # scripts need the drawing open
vault.excalidraw_script(str(Path(__file__).with_name("tidy.md")), {"path": "Drawings/Flow.excalidraw.md",
                                                                     "args": {"gap": 20}})
```

The full interface is documented at the top of `server/obsidian_cli_mcp/core/__init__.py`. Every error is a
`CoreError`; on an `AppError` stop and report it instead of writing files directly. `excalidraw` returns the
plugin's answer (`ok`, `mutation`, `persistence`, `data`) and raises when `ok` is false.
`excalidraw_script` accepts only `.md` or `.js` files under `skills/`.

## Tests

```sh
server/.venv/Scripts/python -B -m unittest discover -s server/tests
server/.venv/Scripts/python -B -m unittest discover -s skills/excalidraw/tests
server/.venv/Scripts/python -B skills/excalidraw/tests/live.py --config /abs/path/config.json
```

The first two need neither Obsidian nor a real vault; the last one draws a temporary drawing in the vault of the
configuration and removes it. The tests of the JavaScript templates need Node.js and are
skipped without it. Starting a closed app is tested with fakes only.

## License

MIT, see [LICENSE](LICENSE).
