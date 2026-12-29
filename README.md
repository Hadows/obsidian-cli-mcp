# obsidian-cli-mcp

An MCP server that lets an agent work on an Obsidian vault **through the running app**, using only the official
Obsidian command line, with bans that no request can lift. Four skills come with it:

- [`excalidraw`](#excalidraw): draws diagrams in the vault, with your colours, icons and links to notes.
- [`check-diagram`](#check-diagram): lists where a drawing and the notes that it links no longer agree.
- [`reorganize-notes`](#reorganize-notes): moves or renames many notes, counting the links to catch damage.
- [`draw-icons`](#draw-icons): draws new Excalidraw icons of any subject, in three styles.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/example-dark.png">
  <img alt="How an agent edits a note: it asks the MCP server, which checks path and vault and drives Obsidian; the note is read back." src="docs/example-light.png">
</picture>

*Drawn by the included `excalidraw` skill from [examples/scene.py](examples/scene.py), with the default palette and icons.*

What sets the server apart from others with a similar name: no community plugin of its own and no direct file
editing; it starts Obsidian when it is closed, checks that the open vault is the configured one, and verifies what
it writes.

While it works, Obsidian does not get in your way: if a command or the start of the app brings it to the front,
the window you were working in gets the focus back at once (Windows only, see `keep_focus`).

## What it needs

- Obsidian with the command line interface enabled (Settings, General) and an installer that ships
  `Obsidian.com` on Windows. The script of `check-diagram` reads drawings from their files, also with Obsidian
  closed.
- Python 3.11 or later. `uv` is used by the plugin manifest and to build the environment.
- For the `excalidraw` tool and for drawing (skills `excalidraw` and `draw-icons`): the Excalidraw plugin, in a
  version that has its own command line.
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

Tried from the shell with `claude plugin install`, from GitHub and from a local copy (Claude Code 2.1.357).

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
| `visible_folders` | If not empty, the only folders or files the tools and the skills work in (exceptions under "Limits of the bans"). A bare name is looked for only among them: a file elsewhere, also in the vault root, is reported as not found. |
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

- They protect only what goes through this server and the scripts of its skills. An agent with file or shell tools
  needs its own rules.
- `visible_folders` narrows the work, `off_limits` is the protection. In particular:
  - a drawing in a visible folder may embed notes that are not visible, and `out` of an `excalidraw` export may
    name a file outside the visible folders;
  - a move lets Obsidian rewrite links in notes that are not visible;
  - `reorganize-notes` therefore reads the links of those notes too: each one is reported as
    `(not visible) <hash>`, without its path or link text (the heading or block of the link and the name of the
    property that holds it are returned);
  - `draw-icons` writes the configured icon library and its catalogue wherever they are, unless off-limits;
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

Installed as a plugin, all four come with it. Without that, let a skill of your vault tell the agent to read
`skills/<name>/SKILL.md` and to run its script with `--config <your configuration>`; keep the repository whole,
because the scripts use each other and the server's core. They need Python 3.11 or later and no package to install.

Off-limits folders are closed to their scripts too. Unlike the server, the scripts read some files straight from
disk, and `draw-icons` writes the icon library itself.

### excalidraw

`skills/excalidraw/` draws diagrams from a short Python scene through the Excalidraw plugin: a palette, icons,
links to notes, a report of overlaps, a PNG as the app shows it, and no overwriting of a drawing changed by hand.

Everything has a default. `skills.excalidraw` in the configuration replaces what is yours; file paths are relative to
the configuration file, folders are vault paths.

| Key | Meaning |
|---|---|
| `palette` | A file with the colours that replace the default ones (see below). |
| `theme` | `auto` (default), `light` or `dark` (see below). |
| `icons`, `icon_library` | A Markdown catalogue and its `.excalidrawlib`, instead of the Lucide icons. `icons` needs `icon_library`; the library alone is only where `draw-icons` keeps new icons. |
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

### check-diagram

`skills/check-diagram/` compares an Excalidraw drawing with the notes that it links, plus the ones you name, and lists
where the two no longer say the same thing: names changed, elements gone or never drawn, arrows that say otherwise than
the text, links to missing notes. Each difference quotes the sentence of the note and names the point of the drawing.
It changes nothing, because either side may be the right one.

It works on one drawing or on a folder, and it can start from notes that changed: it finds the drawings that link
them and stops at once when there are none. To have it run by itself, let the instructions of your vault say when.

- A broken link (missing file, heading or block) is certain: a script finds it. The rest is a judgment of the model,
  with possible misses and false alarms.
- A drawing that links no note is compared only with the notes that you name.
- A free sketch gives little to compare; freehand strokes and images are not read.
- Arrows that are not attached to their shapes, and names written beside a shape, are read from the geometry: a
  picture of the drawing (which needs Obsidian) settles a doubt.

The script reads the drawings from their files (commands `find`, `list` and `extract`), never enters off-limits or
hidden folders and stays within `visible_folders`. It has no settings of its own: the replies follow
`skills.excalidraw.reply_language`.

### reorganize-notes

`skills/reorganize-notes/` moves many notes to new folders or names and checks that no link was damaged. A large move
damages links without saying so: a link can break, and one that stays alive can lead to another note of the same name.

- It follows your list of moves, or reads the notes, proposes an arrangement and waits for your yes. A yes covers only
  the plan shown.
- Before anything moves it refuses destinations that exist, two files going to one path, chains and swaps, off-limits
  or not visible paths, and moves that an off-limits note links to.
- It counts the links that the moves can change, moves one file at a time through Obsidian and counts again after each
  one. At the first difference it stops: you choose to go on, or to go back with the inverse moves, last first.
- The state of the run is a JSON file outside the notes, so an interrupted run can be resumed or taken back.
- It does not merge or delete notes, rewrite their text or change tags.

Counted: wiki links and Markdown links (headings and blocks too), embeds, links in properties, canvas cards and links
in canvas texts, links in Excalidraw drawings, reference-style definitions. In Obsidian 1.16.2 a move rewrites all of
them **but reference-style definitions**: the count finds those. HTML `href`, `obsidian://` addresses, paths written as
text or in code and queries are not links: nothing rewrites them, and the script only lists the text notes that still
hold an old full path. Settings of Obsidian and of plugins, hidden folders and off-limits notes are not looked at.

It has no settings in `skills`.

### draw-icons

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/draw-icons-dark.png">
  <img alt="A lighthouse, a potion and concurrency, each drawn in outline, in flat colour and by hand, large and small." src="docs/draw-icons-light.png">
</picture>

`skills/draw-icons/` draws a new Excalidraw icon of any subject, from written conventions and without looking at a
library. Three styles: **outline** for dense technical diagrams, **flat colour** for games, living things and
materials, **hand-drawn** for sketches and explanations. The skill chooses by the context and says why; a style that
you name, or that the drawing already uses, prevails. Each icon has a simple version (80 units), to stand beside a
name, and a rich one (240).

- The icons are native shapes in the colours of your palette, drawn by a short Python scene, alone or inside a diagram.
- Light and shade are right in the theme of `skills.excalidraw.theme`. Excalidraw reverses the lightness in the other
  one: the skill checks that the icon is still recognised there, but its light then comes from the wrong side.
- An abstract concept is drawn as a situation in which it happens, and needs its name beside it.

**Your library.** With `skills.excalidraw.icon_library` configured, the skill can keep an icon there. It adds the icon
after the last item and changes nothing else, refuses a name already taken, makes a backup first and reads the file
again after writing. With a catalogue (`icons`) it adds the row too, with the flag `drawn`: `icon()` then places the
icon with its own colours and strokes. With `icon_library` alone, diagrams keep the Lucide icons. Backups go to
`~/.config/obsidian-cli-mcp/backups` (the last 10 of each file), or where `--backups` says.

The Library panel of the Excalidraw plugin shows only the `.excalidrawlib` files directly in the plugin's own library
folder, when the plugin keeps its library in the vault. There it loads a changed file again, and its own saves keep
the items found in it (read in the code of 2.30.2, not tried live). `save` says whether yours is shown.

| Key of `skills.draw-icons` | Meaning |
|---|---|
| `save_to_library` | `when_asked` (default): only when you ask. `always`: each finished icon. |

```sh
python skills/draw-icons/scripts/draw_icons.py preview skills/draw-icons/examples/potion.py --png potion.png --config /abs/path/config.json
python skills/draw-icons/scripts/draw_icons.py save scene.py lighthouse lighthouse-rich --use "a guide, a warning" --config /abs/path/config.json
```

`preview` needs the running Obsidian. `save` can need it too: a catalogue that is a note of the vault is written
through the app.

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

For a script that moves files: `check_move(source)` raises what would refuse a move, `link_map(paths, names)` returns
the links that a move can change, and `mentions(pairs)` the notes that still write an old path as text.

## Tests

```sh
server/.venv/Scripts/python -B -m unittest discover -s server/tests
server/.venv/Scripts/python -B -m unittest discover -s skills/excalidraw/tests
server/.venv/Scripts/python -B -m unittest discover -s skills/check-diagram/tests
server/.venv/Scripts/python -B -m unittest discover -s skills/reorganize-notes/tests
server/.venv/Scripts/python -B -m unittest discover -s skills/draw-icons/tests
server/.venv/Scripts/python -B skills/excalidraw/tests/live.py --config /abs/path/config.json
```

All but the last need neither Obsidian nor a real vault; the last one draws a temporary drawing in the vault of the
configuration and removes it. The tests of the JavaScript templates need Node.js and are skipped without it.
Starting a closed app is tested with fakes only.

## License

MIT, see [LICENSE](LICENSE).
