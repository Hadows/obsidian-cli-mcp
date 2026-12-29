"""Icons drawn by a scene with new_icon(): look at them, and keep them in the icon library of the configuration.

    python draw_icons.py preview <scene.py> --png <file.png> [--small <size>]
    python draw_icons.py save <scene.py> <icon> [<icon> ...] --use "<what it stands for>" [--min 40]
                              [--section "<heading>"] [--backups <folder>]
    python draw_icons.py config

Every command takes --config <file>, as the script of the excalidraw skill does. `preview` needs the running Obsidian,
`save` writes the library and, when there is one, its catalogue (through Obsidian when the catalogue is a note).
"""
import argparse
import json
import os
import random
import re
import runpy
import string
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL.parent / "excalidraw" / "scripts"))
import excalidraw as draw  # noqa: E402
from obsidian_cli_mcp.core import CoreError  # noqa: E402

fail = draw.fail
SAVING = ("when_asked", "always")
SECTION = "Drawn icons"
KEPT = 10  # backups of each file
HEAD = "| name | use | min | flags | id |\n|---|---|---|---|---|\n"


def settings():
    """The settings of this skill (key skills.draw-icons), checked."""
    found = dict(draw.vault.config.skills.get("draw-icons", {}))
    if set(found) - {"save_to_library"}:
        fail(f"unknown keys in skills.draw-icons: {', '.join(sorted(set(found) - {'save_to_library'}))}")
    if found.setdefault("save_to_library", SAVING[0]) not in SAVING:
        fail(f"skills.draw-icons.save_to_library must be one of: {', '.join(SAVING)}")
    return found


def drawn(scene):
    """Run the scene and return the icons that it draws: {name: elements}, the transparent square first."""
    scene = Path(scene).resolve()
    if not scene.is_file():
        fail(f"file not found: {scene}")
    sys.modules["excalidraw"] = draw
    try:
        draw.run_scene(lambda: runpy.run_path(str(scene)))
    except CoreError:
        raise
    except Exception as e:
        fail(f"{scene.name}: {type(e).__name__}: {e}")
    if draw.errors:
        fail("the scene has errors:\n" + "\n".join(f"  - {e}" for e in draw.errors))
    groups = {}
    for e in draw.elements:
        name = (e.get("customData") or {}).get("icon")
        if name:
            groups.setdefault((name, e["groupIds"][0]), []).append(e)
    icons = {}
    for (name, _), parts in groups.items():
        if name in icons:
            fail(f"two icons of the scene are named {name!r}")
        icons[name] = parts
    if not icons:
        fail("the scene draws no icon: use new_icon()")
    return icons


def remarks(parts):
    """What the shared conventions ask and can be measured. In units of the grid of 80."""
    square, *rest = parts
    if not rest:
        return "empty", ["nothing is drawn"]
    unit = square["width"] / draw.GRID
    # what is out of register (a wash) does not count: it has no stroke and no roughness, in a drawing that has some
    rough = any(e["roughness"] for e in rest)
    solid = [e for e in rest if not rough or e["roughness"]]
    x0, y0, x1, y1 = ((v - o) / unit for v, o in zip(draw._union(map(draw._bounds, solid)),
                                                    (square["x"], square["y"]) * 2))
    wide, tall, found = x1 - x0, y1 - y0, []
    if min(x0, y0) < 2 or max(x1, y1) > 78:
        found.append("it enters the margin: stay between 4 and 76")
    if not 62 <= max(wide, tall) <= 74:
        found.append(f"the longer side is {max(wide, tall):.0f}: it should be 64 to 72")
    if min(wide, tall) < 44:
        found.append(f"the shorter side is {min(wide, tall):.0f}: it should be at least 46")
    aside = max(abs(x0 + x1 - 80), abs(y0 + y1 - 80)) / 2
    if aside > 4:
        found.append(f"it is {aside:.0f} off the centre of the square: at most 3")
    return f"{len(rest)} elements, x {x0:.0f} to {x1:.0f}, y {y0:.0f} to {y1:.0f}", found


def smallest(parts):
    """The smallest size of the style: of the hand-drawn (rough), of the flat (no stroke), of the outline."""
    if any(e["roughness"] for e in parts):
        return 40
    return 32 if any(e["strokeColor"] != "transparent" for e in parts) else 24


def preview(args):
    """One picture for each theme: every icon at its size, and the simple ones also at the smallest of their style."""
    icons = drawn(args.scene)
    for name, parts in icons.items():
        said, found = remarks(parts)
        print(f"{name}: {said}" + "".join(f"\n  - {f}" for f in found))

    def sheet():
        x = y = low = 0
        for name, parts in icons.items():
            own = parts[0]["width"]
            small = args.small or smallest(parts)
            sizes = [own] + ([small] if own <= 120 and small < own else [])
            if x and x + sum(sizes) + 40 > 1100:
                x, y, low = 0, y + low + 50, 0
            for size in sizes:
                draw._place(parts, {"drawn"}, x, y, size, draw.ROLES["ink"], name)
                x += size + 40
            x, low = x + 20, max(low, own)

    draw.run_scene(sheet)
    path = draw.vault.temporary_path("icons", ".excalidraw.md")
    png, now = Path(args.png).resolve(), draw.theme()
    other = "light" if now == "dark" else "dark"
    if draw.forbidden(png):
        fail("an off-limits folder cannot receive files")
    try:
        draw.write_drawing(draw.elements, path, True, None)
        for theme, out in ((now, png), (other, png.with_name(f"{png.stem}-{other}.png"))):
            draw.vault.export_drawing(path, str(out), source="disk", theme=theme, padding=30, scale=2)
            print(f"PNG, {theme} theme: {out}")
    finally:
        if draw.vault.kind(path) == "file":
            draw.vault.remove_temporary(path)
    return 0


# ------------------------------------------------------------------ the library
def items_span(text):
    """Start and end of the value of the top-level key libraryItems."""
    decoder, at = json.JSONDecoder(), text.index("{") + 1
    skip = lambda i: re.compile(r"[\s,:]*").match(text, i).end()
    while text[at := skip(at)] != "}":
        key, at = decoder.raw_decode(text, at)
        start = skip(at)
        _, at = decoder.raw_decode(text, start)
        if key == "libraryItems":
            return start, at
    raise ValueError("no libraryItems")


def with_items(text, items):
    """The text of the library with these items after the last one. Not one character that was there changes."""
    start, end = items_span(text)
    before = json.loads(text)
    m = re.search(r"\{(\r?\n)([ \t]+)\"", text)
    line, step = (m[1], m[2]) if m else ("", "")
    if line:
        body = ("," + line).join(json.dumps(i, ensure_ascii=False, indent=step) for i in items)
        body = line.join(step * 2 + row for row in body.replace("\r\n", "\n").split("\n"))
    else:
        body = ",".join(json.dumps(i, ensure_ascii=False, separators=(",", ":")) for i in items)
    if before["libraryItems"]:
        last = len(text[:end - 1].rstrip())
        after = text[:last] + "," + line + body + text[last:]
    else:
        after = text[:start] + "[" + line + body + line + step * bool(line) + "]" + text[end:]
    if json.loads(after) != {**before, "libraryItems": before["libraryItems"] + items}:
        raise ValueError("the new text does not hold the old items followed by the new ones")
    return after


def with_rows(text, section, rows):
    """The catalogue with these rows after the last one of the section, which is added when missing."""
    line = "\r\n" if "\r\n" in text else "\n"
    rows = [r + line for r in rows]
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += line
    heading = lambda s: re.match(r"#+\s+(.*?)\s*$", s)
    first = next((i for i, s in enumerate(lines) if (h := heading(s)) and h[1].lower() == section.lower()), None)
    if first is None:
        return "".join([*lines, line, f"## {section}{line}", line, HEAD.replace("\n", line), *rows])
    end = next((i for i in range(first + 1, len(lines)) if heading(lines[i])), len(lines))
    table = [i for i in range(first, end) if lines[i].startswith("|")]
    if table:
        lines[table[-1] + 1:table[-1] + 1] = rows
    else:
        lines[first + 1:first + 1] = [line, HEAD.replace("\n", line), *rows]
    return "".join(lines)


def read_text(path):
    data = Path(path).read_bytes()
    return data, data.decode("utf-8")


def backup(path, data, folder):
    """A copy out of the vault. Its name does not end as a library, which the plugin would load."""
    folder.mkdir(parents=True, exist_ok=True)
    copy = folder / f"{path.name}.{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 10 ** 6:06}.bak"
    copy.write_bytes(data)
    if copy.read_bytes() != data:
        fail(f"the backup could not be verified, nothing changed: {copy}")
    for old in sorted(folder.glob(f"{path.name}.*.bak"))[:-KEPT]:
        old.unlink()
    return copy


def replace(path, before, after):
    """Write a file whole, only if it still holds what was read, and read it back."""
    relative = draw.relative(path)
    if relative and draw.vault.policy.shown(relative) and path.suffix in draw.vault.config.text_extensions:
        if draw.vault.read(relative)["content"].encode("utf-8") != before:
            fail(f"changed by someone else meanwhile, not written: {path}")
        draw.vault.create(relative, after.decode("utf-8"), overwrite=True)  # a note goes through the app
        return
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temporary.write_bytes(after)
        if path.read_bytes() != before:
            fail(f"changed by someone else meanwhile, not written: {path}")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    if path.read_bytes() != after:
        fail(f"the file does not hold what was written: {path}")


def panel(library):
    """Whether the Library panel of the Excalidraw plugin shows this file, from the plugin's own settings."""
    file = draw.VAULT / ".obsidian" / "plugins" / "obsidian-excalidraw-plugin" / "data.json"
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        mode, folder = data.get("libraryStorageMode"), data.get("libraryFolderPath")
    except (OSError, ValueError):
        return "unknown: the settings of the Excalidraw plugin were not found"
    if mode != "vault":
        return "not shown: the plugin keeps its library in its own settings; import this file there to see it"
    folder = (folder or "").strip() or f"{data.get('folder') or ''}/Libraries"
    here = os.path.normcase(os.path.realpath(draw.VAULT / folder.replace("\\", "/").strip("/")))
    if os.path.normcase(os.path.realpath(library.parent)) == here:
        return "shown: the file is in the plugin's library folder, which it loads again when a file changes"
    return f"not shown: the plugin loads only the files in {folder}"


def save(args):
    if "icon_library" not in draw.SETTINGS:
        fail("no icon library is configured (skills.excalidraw.icon_library): the icon stays in its drawing")
    library = Path(draw.SETTINGS["icon_library"])
    listed = Path(draw.SETTINGS["icons"]) if "icons" in draw.SETTINGS else None
    for path in filter(None, (library, listed)):
        if draw.forbidden(path):
            fail("the library or its catalogue is in an off-limits folder")
    for cell in (args.use, args.section):
        if not cell.strip() or re.search(r"[|\r\n]", cell):
            fail("--use and --section take one line without «|»")
    icons = drawn(args.scene)
    raw, text = read_text(library)
    try:
        data = json.loads(text)
        there = data["libraryItems"]
        if data.get("type") != "excalidrawlib" or data.get("version") != 2 or not isinstance(there, list):
            raise ValueError("not a library of version 2")
        items_span(text)
    except (ValueError, KeyError, TypeError) as e:
        fail(f"the library cannot be read, nothing written: {library}: {e}")
    taken = {str(i.get("name", "")).strip().lower() for i in there} | {n.lower() for n in draw.catalogue()}
    ids, items, rows = {i.get("id") for i in there}, [], []
    for name in args.icons:
        if name not in icons:
            fail(f"the scene draws no icon {name!r}, only: {', '.join(icons)}")
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
            fail(f"{name!r}: a name of the library has small letters, digits and hyphens")
        if name in taken:
            fail(f"the name {name!r} is already taken, nothing written: rename the icon in the scene")
        taken.add(name)
        said, found = remarks(icons[name])
        print(f"{name}: {said}" + "".join(f"\n  - {f}" for f in found))
        square = icons[name][0]
        parts = [dict(e, x=e["x"] - square["x"], y=e["y"] - square["y"], link=None, boundElements=[],
                      groupIds=e["groupIds"][:1]) for e in icons[name]]
        while (new := "".join(random.choices(string.ascii_letters + string.digits, k=21))) in ids:
            pass
        ids.add(new)
        items.append({"status": "unpublished", "elements": json.loads(json.dumps(parts)), "id": new,
                      "created": int(time.time() * 1000), "name": name})
        small = args.min or (120 if square["width"] > 120 else smallest(icons[name]))
        rows.append(f"| `{name}` | {args.use.strip()} | {small} | drawn | `{new}` |")
    after = with_items(text, items).encode("utf-8")
    folder = Path(args.backups).expanduser().resolve() if args.backups else \
        Path.home() / ".config" / "obsidian-cli-mcp" / "backups"
    if draw.relative(folder) and draw.vault.policy.shown(draw.relative(folder)):
        fail("--backups must not be among the notes")
    if listed:
        list_raw, list_text = read_text(listed)
        print(f"backup: {backup(listed, list_raw, folder)}")
    print(f"backup: {backup(library, raw, folder)}")
    replace(library, raw, after)
    if listed:
        try:
            replace(listed, list_raw, with_rows(list_text, args.section.strip(), rows).encode("utf-8"))
        except (Exception, SystemExit):
            replace(library, after, raw)
            print("The catalogue could not be written: the library is back as it was.")
            raise
    print(f"library: {library} ({len(there)} items, now {len(there) + len(items)})")
    print(f"catalogue: {listed}, section «{args.section.strip()}»" if listed else "catalogue: none configured")
    print(f"Library panel of the plugin: {panel(library)}")
    return 0


def show_config():
    draw.show_config()
    print(f"theme now: {draw.theme()}")
    print(f"library: {draw.SETTINGS.get('icon_library', 'none, an icon lives in its drawing')}")
    print(f"save_to_library: {settings()['save_to_library']}")
    return 0


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="configuration file of the vault")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    v = sub.add_parser("preview", parents=[common])
    v.add_argument("scene")
    v.add_argument("--png", required=True)
    v.add_argument("--small", type=int)
    s = sub.add_parser("save", parents=[common])
    s.add_argument("scene")
    s.add_argument("icons", nargs="+")
    s.add_argument("--use", required=True)
    s.add_argument("--min", type=int)
    s.add_argument("--section", default=SECTION)
    s.add_argument("--backups")
    sub.add_parser("config", parents=[common])
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        draw.setup(args.config)
        settings()
        return {"preview": preview, "save": save}[args.command](args) if args.command != "config" else show_config()
    except CoreError as e:
        fail(str(e))


if __name__ == "__main__":
    sys.exit(main())
