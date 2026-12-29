"""What an Excalidraw drawing says and which notes it links, to compare the two. It reads files and writes nothing.

    python check_diagram.py find <note> [<note> ...]        the drawings that link these notes
    python check_diagram.py list <drawing|folder> [...]     one short block for each drawing
    python check_diagram.py extract <drawing> [--note <note> ...]   all that one drawing says

Every command takes --config <file>; without it the configuration of the server is looked up. Obsidian is not needed:
the drawings are read from their files, and off-limits and hidden folders are never entered. Reading a drawing
(arrows, heads, links in compressed files) is the work of the script of the skill `excalidraw`, beside this one.
"""
import argparse
import os
import posixpath
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "excalidraw" / "scripts"))

import excalidraw as draw  # noqa: E402  (it puts the core of the server on the path)
from obsidian_cli_mcp.core import CoreError  # noqa: E402
from obsidian_cli_mcp.core.paths import exact  # noqa: E402

WIKILINK = re.compile(r"\[\[([^\[\]\n]+)\]\]")
MARKDOWN_LINK = re.compile(r"(?<!\[)\[[^\[\]\n]*\]\((<[^<>\n]+>|[^()\s]+)\)")
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]+:", re.I)


def is_drawing(path):
    return path.lower().endswith((".excalidraw.md", ".excalidraw"))


# ------------------------------------------------------------------ the files that may be seen
def _enter(path):
    """A file or folder that the walk may use: visible, not off-limits, also where a link or junction leads."""
    relative = draw.relative(path)
    if relative is None:
        return False
    try:
        draw.vault.policy.check(relative)
    except CoreError:
        return False
    return True


def vault_files():
    """Vault paths of every file in the folders that the tools work in."""
    for top in draw.vault.policy.visible_names or ("",):
        start = draw.VAULT / top if top else draw.VAULT
        if top and not _enter(start):
            continue
        if start.is_file():
            yield top
            continue
        for folder, folders, names in os.walk(start):
            folders[:] = sorted(f for f in folders if _enter(Path(folder, f)))
            for name in sorted(names):
                path = Path(folder, name)
                relative = draw.relative(path)
                if draw.vault.policy.shown(relative) and (not path.is_symlink() or _enter(path)):
                    yield relative


class Notes:
    """The files of the vault, and what a link means."""

    def __init__(self):
        self.files = list(vault_files())
        self.by_path = {exact(p): p for p in self.files}
        self.by_name = {}
        for path in self.files:
            self.by_name.setdefault(exact(path.rsplit("/", 1)[-1]), []).append(path)
        self._texts = {}

    def text(self, path):
        if path not in self._texts:
            self._texts[path] = (draw.VAULT / path).read_text(encoding="utf-8-sig", errors="replace")
        return self._texts[path]

    def candidates(self, name, source=""):
        """The files that a link name may mean, as Obsidian looks for them: a path from the root, a path from the
        folder of the source, then the end of a path. A name without its extension is a .md file."""
        here = source.rsplit("/", 1)[0] if "/" in source else ""
        for wanted in (name, name + ".md"):
            for path in (wanted, posixpath.normpath(posixpath.join(here, wanted))):
                if exact(path) in self.by_path:
                    return [self.by_path[exact(path)]]
        for wanted in (name, name + ".md"):
            last, end = exact(wanted.rsplit("/", 1)[-1]), "/" + exact(wanted)
            found = [p for p in self.by_name.get(last, []) if ("/" + exact(p)).endswith(end)]
            if found:
                near = [p for p in found if posixpath.dirname(p) == here]
                return near or found
        return []

    def resolve(self, target, source):
        """(status, path or None, what is wrong or None). status: ok, ambiguous, broken, off-limits, external."""
        target = target.split("|")[0].strip()
        if SCHEME.match(target):
            return "external", None, None
        name, _, part = target.partition("#")
        name = name.strip().replace("\\", "/").strip("/")
        if not name:
            name = source
        if draw.forbidden(draw.VAULT / name):
            return "off-limits", None, None
        found = self.candidates(name, source)
        if not found:
            return "broken", None, "there is no such file"
        if len(found) > 1:
            return "ambiguous", None, "several files have this name: " + "; ".join(found[:5])
        path = found[0]
        if part and path.lower().endswith(".md") and not is_drawing(path):
            missing = _missing_part(self.text(path), part)
            if missing:
                return "broken", path, missing
        return "ok", path, None


def _heading(s):
    return " ".join(re.sub(r"[#|^:\[\]%\\]|\*\*|__", " ", s).split()).casefold()


def _missing_part(text, part):
    """What of '#Heading', '#A#B' or '#^block' the note does not have."""
    if part.startswith("^"):
        found = re.search(r"(?:^|\s)\^%s\s*$" % re.escape(part[1:]), text, re.M)
        return None if found else f"the note has no block {part}"
    body = re.sub(r"^(```|~~~).*?^\1[^\n]*$", "", text, flags=re.S | re.M)
    headings = {_heading(h) for h in re.findall(r"^#{1,6}[ \t]+(.+?)\s*$", body, re.M)}
    for wanted in part.split("#"):
        if wanted.strip() and _heading(wanted) not in headings:
            return f"the note has no heading «{wanted.strip()}»"
    return None


# ------------------------------------------------------------------ one drawing
def header(path):
    """The Markdown part of a drawing, where the plugin repeats every link: no need to decompress."""
    text = (draw.VAULT / path).read_text(encoding="utf-8-sig", errors="replace")
    if not path.lower().endswith(".md"):
        return "", text
    head, mark, rest = text.partition("\n## Drawing")
    return head, rest if mark else ""


def written_links(path):
    """Link targets written in the file of a drawing, without reading its elements."""
    head, drawing = header(path)
    found = WIKILINK.findall(head)
    found += [urllib.parse.unquote(t.strip("<>")) for t in MARKDOWN_LINK.findall(head) if not SCHEME.match(t.strip("<"))]
    # a file that another program wrote may hold its links only in the drawing itself
    found += [m for value in re.findall(r'"link"\s*:\s*"((?:[^"\\]|\\.)*)"', drawing) for m in WIKILINK.findall(value)]
    return list(dict.fromkeys(found))


class Drawing:
    def __init__(self, path, notes):
        self.path = path
        scene, _ = draw.load(draw.VAULT / path)
        live = [e for e in scene.get("elements", []) if not e.get("isDeleted")]
        self.things, self.joints = draw.structure(live)
        unread = {"freedraw": "freehand strokes", "image": "images", "embeddable": "embedded pages",
                  "iframe": "embedded pages"}
        self.unread = {}
        for e in live:
            if e["type"] in unread:
                self.unread[unread[e["type"]]] = self.unread.get(unread[e["type"]], 0) + 1

        # reading order: rows of 60, then left to right
        self.things.sort(key=lambda t: (round(t["element"]["y"] / 60), t["element"]["x"]))
        self.ids = {t["id"]: f"E{n}" for n, t in enumerate(self.things, 1)}

        self.links, seen = [], set()  # (target, the thing or None)
        owners = {t["id"]: t for t in self.things}
        for t in self.things:
            if t["link"]:
                targets = WIKILINK.findall(t["link"])
                targets = targets or [urllib.parse.unquote(m.strip("<>")) for m in MARKDOWN_LINK.findall(t["link"])]
                for target in targets or [t["link"]]:
                    self.links.append((target, t))
                    seen.add(target)
        for e in live:  # on arrows, lines and freehand strokes
            if e.get("link") and e["id"] not in owners:
                for target in WIKILINK.findall(e["link"]):
                    if target not in seen:
                        self.links.append((target, None))
                        seen.add(target)
        self.links += [(target, None) for target in written_links(path) if target not in seen]
        self.resolved = [(target, thing, *notes.resolve(target, path)) for target, thing in self.links]

    def notes_linked(self):
        return list(dict.fromkeys(p for _, _, status, p, _ in self.resolved
                                  if p and p.lower().endswith(".md") and not is_drawing(p) and p != self.path))

    def broken(self):
        return [f"[[{target}]]{self.on(thing)}: {why}" for target, thing, status, _, why in self.resolved
                if status == "broken"]

    def name(self, thing):
        if thing is None:
            return "?"
        said = f"«{thing['name']}»" if thing["name"] else f"{thing.get('icon') or thing['type']} without text"
        return f"{said} [{self.ids[thing['id']]}]"

    def on(self, thing):
        return f" on {self.name(thing)}" if thing else ""


def paint(element):
    """The palette names of the colours of an element, without the plain ink."""
    names = {v: n for n, v in draw.COLORS.items()}
    out = []
    for key, word in (("backgroundColor", "fill"), ("strokeColor", "colour")):
        value = element.get(key, "transparent")
        if value != "transparent" and names.get(value) != draw.ROLES.get("ink"):
            out.append(f"{word} {names.get(value, value)}")
    if element.get("strokeStyle", "solid") != "solid" and element["type"] != "text":
        out.append(element["strokeStyle"])
    return ", ".join(out)


def place(element, box):
    """Where on the drawing: a cell of a grid of three by three, and the centre."""
    x, y = element["x"] + element["width"] / 2, element["y"] + element["height"] / 2
    x0, y0, x1, y1 = box
    column = ("left", "centre", "right")[min(2, max(0, int(3 * (x - x0) / ((x1 - x0) or 1))))]
    row = ("top", "middle", "bottom")[min(2, max(0, int(3 * (y - y0) / ((y1 - y0) or 1))))]
    return f"{row} {column}, at {x:.0f},{y:.0f}"


# ------------------------------------------------------------------ names that the notes do not use
def _plain(s):
    """Without Markdown marks and punctuation, so that «x1  x2» is found in «x1, x2»."""
    return " ".join(re.sub(r"[*_`\[\]#>,;:«»\"]", " ", s).split()).casefold()


def names_not_found(drawing, notes, read):
    """Short names of the drawing that none of these notes writes word for word: where to look for a changed name."""
    body = _plain(" ".join([notes.text(p) for p in read] + [p.rsplit("/", 1)[-1][:-3] for p in read]))

    def written(name):
        return re.search(r"(?<!\w)%s(?!\w)" % re.escape(_plain(name)), body)

    # titles and the words of a legend are the drawing talking about itself
    legend = {t["name"] for t in drawing.things if t["by"] == "the text next to it" and t["type"] != "icon"
              and max(t["element"]["width"], t["element"]["height"]) <= 60}
    legend |= {j["sample"] for j in drawing.joints if j["sample"]}
    missing = []
    for thing in drawing.things:
        if thing["type"] == "text" and thing["element"]["fontSize"] >= 26 or thing["name"] in legend:
            continue
        name = (thing["name"] or "").replace(" / ", " ").strip(" .,:;?!")
        name = re.sub(r"^\d+[.)]?\s+", "", name)
        if len(name) < 3 or len(name) > 40 or len(name.split()) > 4 or not re.search(r"[^\W\d_]", name):
            continue
        quoted = re.findall(r"«([^»]+)»", name)  # «Error: «disk full»»: the quoted words are enough
        if not written(name) and not (quoted and all(map(written, quoted))):
            missing.append(name)
    return list(dict.fromkeys(missing))


# ------------------------------------------------------------------ commands
def dated(path):
    return time.strftime("%Y-%m-%d", time.localtime((draw.VAULT / path).stat().st_mtime))


def given(path):
    """What the user wrote for a file or folder -> a vault path, checked."""
    text = str(path).replace("\\", "/")
    if os.path.isabs(text):
        text = draw.relative(text)
        if text is None:
            draw.fail(f"not in the vault: {path}")
    return draw.vault.policy.check(text.removeprefix("[[").removesuffix("]]"), allow_root=True)


def a_note(notes, name):
    """The note that the user named: (path or None when no file has this name, the name)."""
    text = str(name).replace("\\", "/")
    text = text.removeprefix("[[").removesuffix("]]").split("|")[0].split("#")[0]
    if os.path.isabs(text):
        text = draw.relative(text) or draw.fail(f"not in the vault: {name}")
    if draw.forbidden(draw.VAULT / text):
        draw.fail(f"off-limits folder: {name}")
    found = notes.candidates(text.strip("/"))
    if len(found) > 1:
        draw.fail(f"several files are called {name}, give the path: " + "; ".join(found))
    return (found[0] if found else None), text.strip("/")


def drawings_in(notes, paths):
    found = []
    for given_path in paths:
        path = given(given_path)
        if (draw.VAULT / path).is_file():
            if not is_drawing(path):
                draw.fail(f"not an Excalidraw drawing: {given_path}")
            found.append(notes.by_path.get(exact(path), path))
        elif (draw.VAULT / path).is_dir():
            prefix = exact(path) + "/" if path else ""
            found += [p for p in notes.files if is_drawing(p) and exact(p).startswith(prefix)]
        else:
            draw.fail(f"no such file or folder: {given_path}")
    return list(dict.fromkeys(found))


def open_drawing(path, notes):
    """The drawing, or None and why it cannot be read: one bad file does not stop a folder."""
    try:
        return Drawing(path, notes), None
    except (SystemExit, CoreError) as error:
        return None, str(error)
    except (KeyError, TypeError, ValueError, OSError) as error:
        return None, f"{type(error).__name__}: {error}"


def find(args):
    notes = Notes()
    wanted = [a_note(notes, n) for n in args.notes]
    print("notes:")
    for path, name in wanted:
        print(f"  {path}" if path else f"  {name}: no such file (deleted or renamed?), links that name it are listed")
    gone = [exact(name.removesuffix(".md")) for path, name in wanted if not path]
    paths = {path for path, _ in wanted if path}
    looked, hits = 0, []
    for drawing in (p for p in notes.files if is_drawing(p)):
        looked += 1
        lines = []
        for target in written_links(drawing):
            status, path, why = notes.resolve(target, drawing)
            name = exact(target.split("|")[0].split("#")[0].replace("\\", "/").strip("/").removesuffix(".md"))
            if path in paths and drawing != path:
                lines.append(f"[[{target}]] -> {path}" + (f" (broken: {why})" if why else ""))
            elif status == "broken" and any(name == g or g.endswith("/" + name) for g in gone):
                lines.append(f"[[{target}]] (broken: {why})")
            elif status == "ambiguous" and paths & set(notes.candidates(target.split("|")[0].split("#")[0], drawing)):
                lines.append(f"[[{target}]] (may mean this note: {why})")
        if lines:
            hits.append((drawing, lines))
    if not hits:
        print(f"no drawing links these notes ({looked} drawings looked at)")
        return 0
    print(f"drawings that link them: {len(hits)} of {looked}")
    for drawing, lines in hits:
        print(f"  {drawing}")
        for line in lines:
            print(f"    {line}")
    return 0


def overview(args):
    notes = Notes()
    paths = drawings_in(notes, args.paths)
    if not paths:
        print("no drawing there")
        return 0
    drawings = [(p, *open_drawing(p, notes)) for p in paths]
    read = [d for _, d, _ in drawings if d]
    print(f"vault: {draw.VAULT}")
    print(f"reply in: {draw.SETTINGS.get('reply_language', 'the language of the request')}")
    print(f"drawings: {len(paths)}; that link a note: {sum(bool(d.notes_linked()) for d in read)}; "
          f"that link none: {sum(not d.notes_linked() for d in read)}; unreadable: {len(paths) - len(read)}; "
          f"broken links (certain): {sum(len(d.broken()) for d in read)}")
    for path, d, problem in drawings:
        print(f"\n{path}")
        if not d:
            print(f"  cannot be read: {problem}")
            continue
        unread = "".join(f", {n} {what} (not read)" for what, n in d.unread.items())
        print(f"  changed {dated(path)}; {sum(bool(t['name']) for t in d.things)} things with a name, "
              f"{len(d.joints)} arrows or lines{unread}")
        for note in d.notes_linked():
            print(f"  links: {note} (changed {dated(note)})")
        if not d.notes_linked():
            print("  links no note: nothing to compare unless the user names one")
        for line in d.broken():
            print(f"  BROKEN LINK: {line}")
    return 0


def extract(args):
    notes = Notes()
    paths = drawings_in(notes, [args.drawing])
    if len(paths) != 1 or (draw.VAULT / given(args.drawing)).is_dir():
        draw.fail("extract takes one drawing; for a folder use list")
    named = []
    for name in args.note or []:
        path = a_note(notes, name)[0]
        if not path or not path.lower().endswith(".md") or is_drawing(path):
            draw.fail(f"not a note: {name}")
        named.append(path)
    d, problem = open_drawing(paths[0], notes)
    if not d:
        draw.fail(problem)
    print(f"vault: {draw.VAULT}")
    print(f"drawing: {d.path} (changed {dated(d.path)})")
    print(f"reply in: {draw.SETTINGS.get('reply_language', 'the language of the request')}")

    used = {e["id"] for j in d.joints for e in j["ends"]}
    held = {t["inside"] for t in d.things}
    linked = {t["id"] for _, t, *_ in d.resolved if t}
    shown = [t for t in d.things if t["name"] or t["id"] in used | held | linked]
    if d.things:
        box = draw._union(draw._bounds(t["element"]) for t in d.things)
    print("\nthings:")
    for t in shown:
        element = t["element"]
        line = f"  {d.ids[t['id']]} [{place(element, box)}] {t.get('icon') and 'icon ' + t['icon'] or t['type']}"
        if t["name"]:
            line += f" «{t['name']}»" + (f" ({t['by']})" if t["by"] else "")
        if t["sub"]:
            line += f" + «{t['sub']}»"
        if t["inside"]:
            line += f", inside {d.ids[t['inside']]}"
        if t["type"] == "text" and element["fontSize"] >= 26:
            line += f", size {element['fontSize']:.0f}"
        if paint(element):
            line += f", {paint(element)}"
        print(line)
    if len(shown) < len(d.things):
        print(f"  (and {len(d.things) - len(shown)} shapes without text that no arrow touches)")

    print("\narrows and lines (-> a head at the second end, -- no head, <-> one at each):")
    numbers = {j["id"]: f"A{n}" for n, j in enumerate(d.joints, 1)}
    for j in d.joints:
        print(f"  {numbers[j['id']]} " + draw.described(j, d.things, d.joints, d.name))
    if not d.joints:
        print("  none")
    together = draw.networks(d.things, d.joints, d.name)
    if together:
        print("\nbranches read together (from geometry):")
        for members, line in together:
            print(f"  {', '.join(numbers[j['id']] for j in members)}: {line}")

    print("\nlinks:")
    for target, thing, status, path, why in d.resolved:
        result = {"ok": f"-> {path}", "off-limits": "off-limits folder, not checked",
                  "external": "outside the vault, not checked", "broken": f"BROKEN: {why}",
                  "ambiguous": f"not certain: {why}"}[status]
        print(f"  [[{target}]]{d.on(thing)}: {result}")
    if not d.resolved:
        print("  none")
    if d.broken() and (draw.vault.policy.off_names or draw.vault.policy.visible_names):
        print("  (a broken link is one with no file in the folders that the tools may see)")
    if d.unread:
        print("\nnot read: " + ", ".join(f"{n} {what}" for what, n in d.unread.items())
              + " (render the drawing to see them)")

    read = list(dict.fromkeys(d.notes_linked() + named))
    print("\nnotes to compare with (linked by the drawing, or named by the user):")
    for path in read:
        size = len(notes.text(path))
        print(f"  {path} (changed {dated(path)}, {size} characters{', named by the user' if path in named else ''})")
    if not read:
        print("  none: the drawing links no note, so there is nothing to compare unless the user names one")
        return 0
    missing = names_not_found(d, notes, read)
    if missing:
        print("\nnames of the drawing that these notes do not write word for word (a hint, not a difference):")
        print("  " + "; ".join(missing))
    return 0


def parser():
    # --config is accepted before the command and after it
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="configuration file of the vault")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", dest="config", help="configuration file of the vault")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("find", parents=[common]).add_argument("notes", nargs="+")
    sub.add_parser("list", parents=[common]).add_argument("paths", nargs="+")
    e = sub.add_parser("extract", parents=[common])
    e.add_argument("drawing")
    e.add_argument("--note", action="append")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        draw.setup(args.config)
        return {"find": find, "list": overview, "extract": extract}[args.command](args)
    except CoreError as error:
        draw.fail(str(error))


if __name__ == "__main__":
    sys.exit(main())
