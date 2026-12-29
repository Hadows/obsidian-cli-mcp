"""Excalidraw diagrams for an Obsidian vault: build from a Python scene, check, read and export to PNG.

    python excalidraw.py build <scene.py> -o <file.excalidraw.md> [--png <file.png>] [--force] [--light|--dark]
    python excalidraw.py render <file.excalidraw.md> --png <file.png> [--light|--dark] [--crop x,y,w,h]
    python excalidraw.py check <file>
    python excalidraw.py read <file> [--json <file.excalidraw>]
    python excalidraw.py icons [name ...] --png <file.png> | icons --search <word>
    python excalidraw.py config

Every command takes --config <file>; without it the configuration of the server is looked up
(OBSIDIAN_CLI_MCP_CONFIG, then the per-user file). The drawings are written by the Excalidraw plugin through the
running Obsidian. A scene does `from excalidraw import *` and calls the functions of the section «Scene».
"""
import argparse
import contextlib
import difflib
import io
import json
import math
import os
import random
import re
import runpy
import string
import sys
import time
import traceback
from pathlib import Path

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL.parents[1] / "server"))
from obsidian_cli_mcp.core import CoreError, Vault  # noqa: E402

SANS, CODE = 2, 3
LINE_HEIGHT = {SANS: 1.15, CODE: 1.2}
CODE_ADVANCE = 1200 / 2048  # Cascadia, width of a character over the font size
MEASURE_FONT = '100px Helvetica, "Segoe UI Emoji"'
GAP = 6  # between an arrow and the shape it touches
HEADS = {None, "arrow", "triangle", "triangle_outline", "diamond", "diamond_outline"}

# The script knows the entries of the default palette; a vault may replace their values and give them its own names.
NEUTRAL_ROLES = ("ink", "secondary", "inactive", "divider", "panel", "background")
SHADE_ROLES = ("soft", "medium", "full", "line", "text")
# Settings of this skill in the configuration of the vault (key skills.excalidraw). Paths are relative to it.
SETTINGS_KEYS = {"palette": str, "icons": str, "icon_library": str, "series": list, "reply_language": str,
                 "text_language": str, "link_folders": list, "theme": str}
THEMES = ("auto", "light", "dark")
PALETTE_KEYS = ("name", "source", "roles", "neutral", "colors")

vault = None  # the Vault of the configuration
VAULT = None  # its folder
SETTINGS = {}
ROLES, SHADES, COLORS, HUES, STORED = {}, {}, {}, [], set()
_shown_theme = None  # what Obsidian shows, asked once

elements, errors = [], []  # the scene being built; errors stop the build
_ids = set()
_widths, _wanted_texts, _wanted_icons, _lucide, _unknown_icons = {}, set(), set(), {}, {}
_collecting = False  # first run of a scene: only to learn which texts and icons it needs


def fail(message):
    sys.exit(f"ERROR: {message}")


def read_settings(config):
    """The settings of the skill, checked, with their paths made absolute."""
    found = dict(config.skills.get("excalidraw", {}))
    unknown = sorted(set(found) - set(SETTINGS_KEYS))
    if unknown:
        fail(f"unknown keys in skills.excalidraw: {', '.join(unknown)}")
    for key, value in found.items():
        if not isinstance(value, SETTINGS_KEYS[key]):
            fail(f"skills.excalidraw.{key} must be a {SETTINGS_KEYS[key].__name__}")
    if found.get("theme", "auto") not in THEMES:
        fail(f"skills.excalidraw.theme must be one of: {', '.join(THEMES)}")
    if ("icons" in found) != ("icon_library" in found):
        fail("skills.excalidraw: icons (the catalogue) and icon_library go together")
    base = Path(config.source).parent if config.source else Path.cwd()
    absolute = lambda p: str((base / Path(p).expanduser()).resolve())
    for key in ("palette", "icons", "icon_library"):
        if key in found:
            found[key] = absolute(found[key])
            if not Path(found[key]).is_file():
                fail(f"skills.excalidraw.{key}: file not found: {found[key]}")
    series = []
    for item in found.get("series", []):
        if not (isinstance(item, dict) and set(item) == {"folders", "file"} and isinstance(item["folders"], list)):
            fail("skills.excalidraw.series: a list of {folders: [...], file: ...}")
        series.append({"folders": item["folders"], "file": absolute(item["file"])})
    if series:
        found["series"] = series
    return found


def _only(given, valid, what, path):
    """A palette of a vault only replaces: every name in it must be one that exists."""
    if not isinstance(given, dict):
        fail(f"the palette {path}: {what} must be an object")
    unknown = [n for n in given if n not in valid]
    if unknown:
        fail(f"the palette {path} has an unknown {what}: {', '.join(unknown)}. Valid: {', '.join(valid)}")
    return given


def _stored(value, path=None):
    """The colour in the file: the value itself, or its field stored when the palette also notes how it looks."""
    value = value.get("stored") if isinstance(value, dict) else value
    if not (isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value)):
        fail(f"the palette {path}: a colour is written '#rrggbb', not {value!r}")
    return value


def load_palette(path=None):
    """The default palette, with the values that the palette of the vault replaces, all or only some. Nothing can be
    added or removed; 'roles' gives the vault's own names to the neutrals, colours and shades."""
    base = json.loads((SKILL / "palette.json").read_text(encoding="utf-8"))
    data = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    _only(data, PALETTE_KEYS, "key", path)
    roles = _only(data.get("roles", {}), ("neutral", "colors", "shades"), "key of roles", path)
    own = {}
    for kind, entries in (("neutral", NEUTRAL_ROLES), ("colors", tuple(base["colors"])), ("shades", SHADE_ROLES)):
        given = _only(roles.get(kind, {}), entries, f"entry of roles.{kind}", path)
        own[kind] = {e: given.get(e, e) for e in entries}
        if len(set(own[kind].values())) < len(entries):
            fail(f"the palette {path}: two entries of roles.{kind} end up with the same name")
    neutral = {own["neutral"][n]: v for n, v in base["neutral"].items()}
    colors = {own["colors"][c]: {own["shades"][s]: v for s, v in d.items()} for c, d in base["colors"].items()}
    neutral.update(_only(data.get("neutral", {}), tuple(neutral), "neutral", path))
    for hue, shades in _only(data.get("colors", {}), tuple(colors), "colour", path).items():
        colors[hue].update(_only(shades, tuple(colors[hue]), f"shade of {hue}", path))
    ROLES.clear()
    ROLES.update(own["neutral"])
    SHADES.clear()
    SHADES.update(own["shades"])
    COLORS.clear()
    COLORS.update({n: _stored(v, path) for n, v in neutral.items()})
    COLORS.update({f"{c}.{s}": _stored(v, path) for c, d in colors.items() for s, v in d.items()})
    HUES[:] = list(colors)
    STORED.clear()
    STORED.update({"transparent", *COLORS.values()})


def theme():
    """The theme of the drawing: the setting, and with 'auto' the one that Obsidian shows now."""
    global _shown_theme
    wanted = SETTINGS.get("theme", "auto")
    if wanted != "auto":
        return wanted
    if _shown_theme is None:
        _shown_theme = vault.app_theme()
    return _shown_theme


def setup(config=None, found=None):
    """Open the vault of the configuration (or use the one given) and load the palette."""
    global vault, VAULT, SETTINGS, _shown_theme
    vault = found or Vault.from_config(config)
    if not vault.config.configured:
        fail("no vault is configured: give --config <file> with at least vault_path")
    VAULT = Path(vault.root)
    SETTINGS = read_settings(vault.config)
    load_palette(SETTINGS.get("palette"))
    _shown_theme = None
    _catalogue.clear()
    _library.clear()
    _notes.clear()
    _lucide.clear()


def relative(path):
    """Vault path of a file, or None when it is outside the vault."""
    try:
        return Path(os.path.abspath(path)).relative_to(VAULT).as_posix()
    except ValueError:
        return None


def forbidden(path):
    """True for an off-limits folder. Names are compared first: such a path is never touched."""
    named = relative(path)
    if named is not None and vault.policy.is_off(named):
        return True
    real = relative(os.path.realpath(path))
    return real is not None and vault.policy.is_off(real)


# ------------------------------------------------------------------ text measures
def measure(s, size=20, code=False):
    """Width and height of a text, as Excalidraw draws it."""
    lines = s.split("\n")
    height = len(lines) * size * LINE_HEIGHT[CODE if code else SANS]
    if code:
        return max(map(len, lines)) * size * CODE_ADVANCE + 1, height
    new = [l for l in lines if l not in _widths]
    if new and _collecting:
        _wanted_texts.update(new)
    elif new:  # a text that depends on a measure: ask for it alone
        _widths.update(zip(new, vault.measure_texts(new, MEASURE_FONT)))
    return max(_widths.get(l, 55 * len(l)) for l in lines) * size / 100 + 1, height


# ------------------------------------------------------------------ Scene
class El(dict):
    """An element: a dict of the file format, plus its geometry."""
    x = property(lambda s: s["x"])
    y = property(lambda s: s["y"])
    w = property(lambda s: s["width"])
    h = property(lambda s: s["height"])
    right = property(lambda s: s["x"] + s["width"])
    bottom = property(lambda s: s["y"] + s["height"])
    cx = property(lambda s: s["x"] + s["width"] / 2)
    cy = property(lambda s: s["y"] + s["height"] / 2)


def _id():
    while True:
        i = "".join(random.choices(string.ascii_letters + string.digits, k=8))
        if i not in _ids:
            _ids.add(i)
            return i


def named(name):
    """The palette name of '@role', which is what a default argument holds; any other name as it is."""
    return ROLES[name[1:]] if isinstance(name, str) and name.startswith("@") else name


def color(name):
    """A name of the palette ('<colour>.<shade>' or a neutral) -> the value stored in the file."""
    name = named(name)
    if name in (None, "transparent"):
        return "transparent"
    if name not in COLORS:
        near = difflib.get_close_matches(str(name), COLORS, 3)
        errors.append(f"colour outside the palette: {name!r}" + (f", perhaps {', '.join(near)}" if near else ""))
        return COLORS[ROLES["ink"]]
    return COLORS[name]


def _add(kind, x, y, w, h, **k):
    e = El(id=_id(), type=kind, x=x, y=y, width=w, height=h, angle=0, strokeColor=COLORS[ROLES["ink"]],
           backgroundColor="transparent", fillStyle="solid", strokeWidth=2, strokeStyle="solid", roughness=0,
           opacity=100, groupIds=[], frameId=None, roundness=None, seed=random.randrange(1, 2**31), version=1,
           versionNonce=random.randrange(1, 2**31), isDeleted=False, boundElements=[],
           updated=int(time.time() * 1000), link=None, locked=False)
    e.update(k)
    elements.append(e)
    return e


def _shape(kind, x, y, w, h, fill, stroke, sw, style, rounded, label, size, code, ink, to, overlap):
    e = _add(kind, x, y, w, h, backgroundColor=color(fill), strokeColor=color(stroke), strokeWidth=sw,
             strokeStyle=style, roundness={"type": 3 if kind == "rectangle" else 2} if rounded else None)
    if overlap:
        e["customData"] = {"overlap": True}
    if label:
        t = _text(0, 0, label, size, ink, code, "center", e)
        k = {"rectangle": 1, "ellipse": math.sqrt(.5), "diamond": .5}[kind]
        if t.w > w * k - 10 or t.h > h * k - 10:
            errors.append(f"label {label!r} does not fit: the {kind} is {w:.0f}x{h:.0f}, "
                          f"it needs at least {(t.w + 11) / k:.0f}x{(t.h + 11) / k:.0f}")
        t["x"], t["y"] = e.cx - t.w / 2, e.cy - t.h / 2
    if to:
        link(e, to)
    return e


def rect(x, y, w, h, fill=None, stroke="@ink", sw=2, style="solid", rounded=True, label=None, size=20,
         code=False, color="@ink", link=None, overlap=False, sub=None, sub_size=18, sub_code=False):
    """style: solid, dashed, dotted. label: centred text that moves with the shape. overlap: do not report it.
    sub: smaller, lesser text under the label, for example the role of a class or its methods."""
    if not (label and sub):
        return _shape("rectangle", x, y, w, h, fill, stroke, sw, style, rounded, label or sub, size, code, color, link,
                      overlap)
    e = _shape("rectangle", x, y, w, h, fill, stroke, sw, style, rounded, None, size, code, color, link, overlap)
    e["customData"] = dict(e.get("customData", {}), name=label)
    (tw, th), (uw, uh) = measure(label, size, code), measure(sub, sub_size, sub_code)
    tall = th + 6 + uh
    if max(tw, uw) > w - 10 or tall > h - 10:
        errors.append(f"label {label!r} with its sub does not fit: the rectangle is {w:.0f}x{h:.0f}, "
                      f"it needs at least {max(tw, uw) + 11:.0f}x{tall + 11:.0f}")
    top = e.cy - tall / 2
    group(e, _text(e.cx, top, label, size, color, code, "center"),
          _text(e.cx, top + th + 6, sub, sub_size, "@ink" if str(fill).endswith("." + SHADES["full"]) else "@secondary",
                sub_code, "center"))
    return e


def ellipse(x, y, w, h, fill=None, stroke="@ink", sw=2, style="solid", label=None, size=20, code=False,
            color="@ink", link=None, overlap=False):
    return _shape("ellipse", x, y, w, h, fill, stroke, sw, style, True, label, size, code, color, link, overlap)


def diamond(x, y, w, h, fill=None, stroke="@ink", sw=2, style="solid", rounded=False, label=None, size=20,
            code=False, color="@ink", link=None, overlap=False):
    return _shape("diamond", x, y, w, h, fill, stroke, sw, style, rounded, label, size, code, color, link, overlap)


def _text(x, y, s, size, ink, code, align, box=None):
    font = CODE if code else SANS
    w, h = measure(s, size, code)
    x -= {"left": 0, "center": w / 2, "right": w}[align]
    e = _add("text", x, y, w, h, strokeColor=color(ink), text=s, rawText=s, originalText=s, fontSize=size,
             fontFamily=font, textAlign=align, verticalAlign="middle" if box else "top",
             containerId=box["id"] if box else None, lineHeight=LINE_HEIGHT[font], autoResize=True)
    if box:
        box["boundElements"].append({"type": "text", "id": e["id"]})
    return e


def text(x, y, s, size=20, color="@ink", code=False, align="left", link=None):
    """x is the left edge, the centre or the right edge, by `align`. y is the top."""
    e = _text(x, y, s, size, color, code, align)
    if link:
        globals()["link"](e, link)
    return e


def group(*items):
    """Elements that move together in Obsidian."""
    g = _id()
    for e in items:
        members = [p for p in elements if set(p["groupIds"]) & set(e["groupIds"])] or [e]
        members += [p for p in elements if p.get("containerId") == e["id"]]
        for p in members:
            if g not in p["groupIds"]:
                p["groupIds"].append(g)


def link(e, note):
    """Make an element open a note. note: name, or path (also its last part), with an optional #heading."""
    target, problem = find_note(note)
    if problem:
        errors.append(problem)
        return
    e["link"] = target


# arrows and lines
def _inside(e, p):
    if e["type"] == "ellipse":
        return ((p[0] - e.cx) / (e.w / 2)) ** 2 + ((p[1] - e.cy) / (e.h / 2)) ** 2 <= 1
    if e["type"] == "diamond":
        return abs(p[0] - e.cx) / (e.w / 2) + abs(p[1] - e.cy) / (e.h / 2) <= 1
    return e.x <= p[0] <= e.right and e.y <= p[1] <= e.bottom


def _port(e, toward, at=None, gap=GAP):
    """Where an arrow touches e: at `at` (side, or (side, fraction)), else on the way to `toward`."""
    if not isinstance(e, El):
        return e
    if at:
        side, f = at if isinstance(at, tuple) else (at, .5)
        a = {"left": (e.x - 1e4, e.y + e.h * f), "right": (e.right + 1e4, e.y + e.h * f),
             "top": (e.x + e.w * f, e.y - 1e4), "bottom": (e.x + e.w * f, e.bottom + 1e4)}[side]
    else:
        a = toward
    m = 4  # nearly level counts as level
    if e.y + m <= a[1] <= e.bottom - m:
        inner = (e.cx, a[1])
    elif e.x + m <= a[0] <= e.right - m:
        inner = (a[0], e.cy)
    else:
        inner = (e.cx, e.cy)
    d = math.dist(inner, a) or 1
    lo, hi = 0, 1
    for _ in range(40):
        t = (lo + hi) / 2
        lo, hi = (t, hi) if _inside(e, (inner[0] + (a[0] - inner[0]) * t, inner[1] + (a[1] - inner[1]) * t)) else (lo, t)
    t = lo + gap / d
    return inner[0] + (a[0] - inner[0]) * t, inner[1] + (a[1] - inner[1]) * t


def _aim(a, b):
    """The point of b that keeps the arrow from a level or plumb when the two face each other."""
    top, low = max(a.y, b.y), min(a.bottom, b.bottom)
    if low - top > 8:
        small = a if a.h < b.h else b
        return b.cx, small.cy if top <= small.cy <= low else (top + low) / 2
    left, right = max(a.x, b.x), min(a.right, b.right)
    if right - left > 8:
        small = a if a.w < b.w else b
        return small.cx if left <= small.cx <= right else (left + right) / 2, b.cy
    return b.cx, b.cy


def _binding(e, p, touch):
    """The point of the border, as fractions of the sides. At each opening Excalidraw moves an end in mode orbit to
    5 + sw / 2 from the shape; in mode inside it leaves it on the point, which is what an arrow that touches needs."""
    f = [min(1, max(0, (p[0] - e.x) / (e.w or 1))), min(1, max(0, (p[1] - e.y) / (e.h or 1)))]
    return {"mode": "inside" if touch else "orbit", "elementId": e["id"], "fixedPoint": [.5001 if abs(v - .5) < 1e-4 else v for v in f]}


def _path(kind, pts, ink, sw, style, curve, overlap, **k):
    x, y = pts[0]
    rel = [[px - x, py - y] for px, py in pts]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    e = _add(kind, x, y, max(xs) - min(xs), max(ys) - min(ys), points=rel, strokeColor=color(ink), strokeWidth=sw,
             strokeStyle=style, roundness={"type": 2} if curve else None, lastCommittedPoint=None,
             startBinding=None, endBinding=None, startArrowhead=None, endArrowhead=None)
    e.update(k)
    if overlap:
        e["customData"] = {"overlap": True}
    return e


def line(points, color="@inactive", sw=2, style="solid", curve=False, overlap=False):
    return _path("line", points, color, sw, style, curve, overlap)


def polygon(points, fill=None, stroke="@ink", sw=2, overlap=False):
    """A closed figure through the points."""
    return _path("line", [*points, points[0]], stroke, sw, "solid", False, overlap, backgroundColor=color(fill))


def _head(kind, tip, back, ink, sw, owner):
    """A symbol of UML with its point at tip. Drawn, because the native one is 12-15 long, too small to be read. It
    is grouped with the shape it touches, so that it follows it."""
    d = math.dist(tip, back) or 1
    ux, uy = (back[0] - tip[0]) / d, (back[1] - tip[1]) / d
    at = lambda along, aside: (tip[0] + ux * along - uy * aside, tip[1] + uy * along + ux * aside)
    pts = [tip, at(22, 11), at(22, -11)] if kind.startswith("triangle") else [tip, at(17, 10), at(34, 0), at(17, -10)]
    e = polygon(pts, "@background" if kind.endswith("outline") else ink, ink, sw)
    if isinstance(owner, El):
        if not owner["groupIds"]:
            group(owner)
        e["groupIds"] = list(owner["groupIds"])


def arrow(a, b, label=None, color="@ink", sw=2, style="solid", via=(), out=None, into=None, curve=False,
          size=18, ink=None, code=False, overlap=False, above=False, head="arrow", tail=None, touch=False):
    """From a to b, each an element or a point (x, y). It stays attached to the elements when they move.

    via: points in between. out, into: 'left', 'right', 'top', 'bottom', or (side, fraction along the side).
    label: text on the arrow, that interrupts it; ink: its colour. above: the label goes over a level arrow, or to
    the right of a plumb one, and does not interrupt it.
    head, tail: the symbols at b and at a: 'arrow' open, 'triangle' full, 'triangle_outline' empty, 'diamond' full,
    'diamond_outline' empty, None. touch: the ends reach the shapes, as in UML; implied by a head or tail not default.
    """
    for h in (head, tail):
        if h not in HEADS:
            errors.append(f"arrow head {h!r} is not one of {', '.join(map(str, HEADS))}")
    gap = 0 if touch or tail or head != "arrow" else GAP
    via = list(via)
    if via:
        first, last = _port(a, via[0], out, gap), _port(b, via[-1], into, gap)
    else:
        if not isinstance(b, El):
            aim = b
        elif into:
            aim = _port(b, None, into, gap)
        else:
            aim = _aim(a, b) if isinstance(a, El) else (b.cx, b.cy)
        first = _port(a, aim, out, gap)
        last = _port(b, first, into, gap)
    pts = [first, *via, last]
    if label and not above and len(pts) % 2:  # Excalidraw puts the label on the middle segment: with 3 points there is none
        i = len(pts) // 2
        p, c, q = pts[i - 1:i + 2]
        if math.dist(p, c) >= math.dist(c, q):
            pts.insert(i, (p[0] + (c[0] - p[0]) * .15, p[1] + (c[1] - p[1]) * .15))
        else:
            pts.insert(i + 1, (q[0] + (c[0] - q[0]) * .15, q[1] + (c[1] - q[1]) * .15))
    e = _path("arrow", pts, color, sw, style, curve, overlap, elbowed=False,
              startArrowhead=tail if tail == "arrow" else None, endArrowhead=head if head == "arrow" else None)
    for key, t, p in (("startBinding", a, first), ("endBinding", b, last)):
        if isinstance(t, El):
            e[key] = _binding(t, p, gap == 0)
            t["boundElements"].append({"type": "arrow", "id": e["id"]})
    for kind, tip, back, owner in ((tail, pts[0], pts[1], a), (head, pts[-1], pts[-2], b)):
        if kind in HEADS - {None, "arrow"}:
            _head(kind, tip, back, ink=color, sw=sw, owner=owner)
    if label and above:
        p, q = max(zip(pts, pts[1:]), key=lambda s: math.dist(*s))
        w, h = measure(label, size, code)
        if abs(p[1] - q[1]) < 1:
            near = q == pts[-1] and abs(p[0] - q[0]) / 2 - w / 2 < 36  # the head is 30 long and rises 10
            _text((p[0] + q[0]) / 2, p[1] - h - (16 if near else 8), label, size, ink or color, code, "center")
        elif abs(p[0] - q[0]) < 1:
            _text(p[0] + 12, (p[1] + q[1]) / 2 - h / 2, label, size, ink or color, code, "left")
        else:
            errors.append(f"label {label!r}: above=True needs a level or plumb arrow")
    elif label:
        t = _text(0, 0, label, size, ink or color, code, "center", e)
        elements.insert(elements.index(e) + 1, elements.pop())  # the plugin keeps a label right after its arrow
        p, q = pts[len(pts) // 2 - 1], pts[len(pts) // 2]
        t["x"], t["y"] = (p[0] + q[0]) / 2 - t.w / 2, (p[1] + q[1]) / 2 - t.h / 2
        length = math.dist(p, q)
        covered = min(t.w * length / (abs(q[0] - p[0]) or 1e-9), t.h * length / (abs(q[1] - p[1]) or 1e-9))
        if length - covered < 40:
            errors.append(f"arrow too short for its label {label!r}: {length:.0f}, it needs {covered + 40:.0f}")
    return e


# icons
def _bounds(e):
    if e.get("points"):
        pts = [(e["x"] + p[0], e["y"] + p[1]) for p in e["points"]]
    else:
        pts = [(e["x"], e["y"]), (e["x"] + e["width"], e["y"]), (e["x"], e["y"] + e["height"]),
               (e["x"] + e["width"], e["y"] + e["height"])]
    if e.get("angle"):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cx, cy, c, s = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, math.cos(e["angle"]), math.sin(e["angle"])
        pts = [(cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c) for x, y in pts]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _union(boxes):
    boxes = list(boxes)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


_catalogue, _library = {}, {}


def catalogue():
    """The catalogue of the configured icon library, a table: | name | use | min | flags | id |"""
    if not _catalogue and "icons" in SETTINGS:
        for row in Path(SETTINGS["icons"]).read_text(encoding="utf-8").splitlines():
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if row.startswith("| `") and len(cells) == 5:
                _catalogue[cells[0].strip("`")] = (cells[4].strip("`"), set(cells[3].split()))
    return _catalogue


def icon(name, x, y, size=64, color="@ink", link=None):
    """An icon centred in the square (x, y, size, size): of the configured catalogue when there is one, else a Lucide
    icon by name. color: a colour without shade, or the ink or inactive neutral. The element returned has the real
    size of the drawing, often less than the square."""
    color = named(color)
    plain = (ROLES["ink"], ROLES["inactive"])
    if color not in (*HUES, *plain):
        errors.append(f"icon {name!r}: colour {color!r} is not one of {', '.join((*HUES, *plain))}")
        color = ROLES["ink"]
    if "icons" not in SETTINGS:
        name = name.removeprefix("lucide-")
        if name in _lucide:
            return _place(_lucide[name], set(), x, y, size, color, name, link)
        _wanted_icons.add(name)
        if not _collecting:
            near = _unknown_icons.get(name, [])
            errors.append(f"no Lucide icon named {name!r}" + (f", perhaps {', '.join(near)}" if near else ""))
        return rect(x, y, size, size)
    if name not in catalogue():
        near = difflib.get_close_matches(name, catalogue(), 4, .4)
        errors.append(f"icon {name!r} is not in the catalogue" + (f", perhaps {', '.join(near)}" if near else ""))
        return rect(x, y, size, size)
    if not _library:
        _library.update({i["id"]: i["elements"] for i in
                         json.loads(Path(SETTINGS["icon_library"]).read_text(encoding="utf-8"))["libraryItems"]})
    ref, flags = catalogue()[name]
    if ref not in _library:
        errors.append(f"icon {name!r}: the library no longer holds the item {ref}, update the catalogue")
        return rect(x, y, size, size)
    return _place(_library[ref], flags, x, y, size, color, name, link)


def lucide_names(word, limit=200):
    found = vault.excalidraw("icons", {"query": word, "limit": limit})["data"]["icons"]
    return [i["icon"].removeprefix("lucide-") for i in found]


def load_lucide(names):
    """The elements of these Lucide icons: the plugin draws them in a temporary drawing, which is removed."""
    known = []
    for name in sorted(names - set(_lucide)):
        if re.fullmatch(r"[a-z0-9-]+", name) and name in lucide_names(name.replace("-", " ")):
            known.append(name)
        else:
            words = [w for w in re.split(r"[^a-z0-9]+", name.lower()) if w]
            _unknown_icons[name] = [n for w in words for n in lucide_names(w, 3)][:4]
    for start in range(0, len(known), 50):
        some = known[start:start + 50]
        path = vault.temporary_path("icons", ".excalidraw.md")
        vault.make_parents(path)
        made = vault.excalidraw("create", {"path": path, "icons": [
            {"id": f"i{n}", "icon": name, "x": n * 200, "y": 0, "size": 100, "strokeColor": "#000000",
             "strokeWidth": 2} for n, name in enumerate(some)]})["data"]
        try:
            drawn = {e["id"]: e for e in read_drawing(path, "disk")[0]}
        finally:
            vault.remove_temporary(path)
        for n, name in enumerate(some):
            parts = [drawn[i] for i in made["groupMap"][f"i{n}"]["elementIds"]]
            for e in parts:
                if e["type"] in ("line", "arrow"):
                    for key in ("startBinding", "endBinding", "startArrowhead", "endArrowhead", "lastCommittedPoint"):
                        e.setdefault(key, None)
            _lucide[name] = parts


def _tone(value, shades):
    """Shade of the palette for a colour of the library: from white to black."""
    r, g, b = (int(value.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)) if len(value) == 7 else (0, 0, 0)
    light = (.3 * r + .59 * g + .11 * b) / 255
    return shades[0] if light > .97 else shades[1] if light > .8 else shades[2] if light > .25 else shades[3]


def _place(items, flags, x, y, size, hue, name, to=None):
    parts = [El(json.loads(json.dumps(e))) for e in items
             if e["type"] != "text" or "text" in flags or "keep:" + e["text"].strip() in flags]
    for flag, kind in (("ring", "ellipse"), ("box", "rectangle")):
        if flag in flags:
            parts.remove(max((e for e in parts if e["type"] == kind), key=lambda e: e["width"]))
    x0, y0, x1, y1 = _union(map(_bounds, parts))
    k = size / max(x1 - x0, y1 - y0)
    dx, dy = x + (size - (x1 - x0) * k) / 2, y + (size - (y1 - y0) * k) / 2
    if hue in (ROLES["ink"], ROLES["inactive"]):
        mid = ROLES["inactive"] if hue == ROLES["ink"] else ROLES["divider"]
        stroke, shades = COLORS[hue], [COLORS[c] for c in (ROLES["panel"], ROLES["divider"], mid, hue)]
    else:
        stroke = COLORS[f"{hue}.{SHADES['line']}"]
        shades = [COLORS[f"{hue}.{SHADES[s]}"] for s in ("soft", "medium", "full", "line")]
    g = _id()
    anchor = _add("rectangle", dx, dy, (x1 - x0) * k, (y1 - y0) * k, strokeColor="transparent", groupIds=[g],
                  customData={"icon": name})
    for e in parts:
        e.update(id=_id(), x=dx + (e["x"] - x0) * k, y=dy + (e["y"] - y0) * k, width=e["width"] * k,
                 height=e["height"] * k, groupIds=[g], boundElements=[], frameId=None, link=None, roughness=0,
                 fillStyle="solid", opacity=100, strokeWidth=min(2.5, max(1.5, e.get("strokeWidth", 1) * k)),
                 customData={"icon": name})
        e.pop("index", None)
        if e.get("points"):
            e["points"] = [[p[0] * k, p[1] * k] for p in e["points"]]
        if e["type"] == "text":
            cx, cy, fs = e.cx, e.cy, e["fontSize"] * k
            w, h = measure(e["text"], fs)
            e.update(x=cx - w / 2, y=cy - h / 2, width=w, height=h, fontSize=fs, fontFamily=SANS, containerId=None,
                     lineHeight=LINE_HEIGHT[SANS], rawText=e["text"], originalText=e["text"], textAlign="center")
        for key in ("startBinding", "endBinding"):
            if key in e:
                e[key] = None
        if e["strokeColor"] != "transparent":
            e["strokeColor"] = COLORS[ROLES["ink"]] if e["type"] == "text" else stroke  # text lies on a fill
        if e.get("backgroundColor", "transparent") != "transparent":
            e["backgroundColor"] = _tone(e["backgroundColor"], shades)
        elements.append(e)
    if to:
        link(anchor, to)
    return anchor


# ------------------------------------------------------------------ notes
_notes = []


def notes():
    """Paths of the notes that a link may name, without extension. Off-limits folders are never listed."""
    if not _notes:
        roots = [f.strip("/") + "/" for f in SETTINGS.get("link_folders", [])]
        for path in vault.files(ext="md"):
            if (not roots or path.startswith(tuple(roots))) and not any(p.startswith("_") for p in path.split("/")[:-1]):
                _notes.append(path[:-3])
    return _notes


def find_note(name):
    """'[[name]]' of a note, the whole path if several notes have that name, or None and the problem.
    No alias: on hover the plugin looks for a note named as the whole text between the brackets."""
    path, _, heading = name.strip("[]").split("|")[0].partition("#")
    path = path.removesuffix(".md").replace("\\", "/").strip("/")
    if forbidden(VAULT / path):
        return None, "link to an off-limits folder: refused"
    hits = [n for n in notes() if n.lower() == path.lower()] or \
           [n for n in notes() if n.lower().endswith("/" + path.lower())]
    if not hits:
        near = difflib.get_close_matches(path.split("/")[-1], {n.split("/")[-1] for n in notes()}, 3)
        return None, f"note not found: {name!r}" + (f", perhaps {', '.join(near)}" if near else "")
    if len(hits) > 1:
        return None, f"ambiguous note {name!r}, write one of: " + "; ".join(hits)
    target = hits[0].split("/")[-1]
    if sum(n.split("/")[-1].lower() == target.lower() for n in notes()) > 1:
        target = hits[0]
    if heading:
        body = vault.read(f"{hits[0]}.md")["content"]
        if heading.strip() not in (m.strip() for m in re.findall(r"^#+ (.*)$", body, re.M)):
            return None, f"no heading {heading!r} in {hits[0]}"
        return f"[[{target}#{heading}]]", None
    return f"[[{target}]]", None


# ------------------------------------------------------------------ files
def _lz_decompress(data):
    """LZ-String, decompressFromBase64."""
    alphabet = {c: i for i, c in enumerate(string.ascii_uppercase + string.ascii_lowercase + string.digits + "+/=")}
    codes = [alphabet[c] for c in data if c in alphabet]
    pos, mask, val = 1, 32, codes[0]

    def bits(n):
        nonlocal pos, mask, val
        out = 0
        for i in range(n):
            if val & mask:
                out |= 1 << i
            mask >>= 1
            if not mask:
                mask, val, pos = 32, codes[pos] if pos < len(codes) else 0, pos + 1
        return out

    def char(kind):
        return chr(bits(16 if kind else 8))

    kind = bits(2)
    if kind == 2:
        return ""
    prev = char(kind)
    table, out = [None, None, None, prev], [prev]
    grow, width = 4, 3
    while True:
        if pos > len(codes) + 1:
            raise ValueError("truncated data")
        c = bits(width)
        if c == 2:
            break
        if c < 2:
            table.append(char(c))
            c = len(table) - 1
            grow -= 1
            if not grow:
                grow, width = 1 << width, width + 1
        if c < len(table):
            entry = table[c]
        elif c == len(table):
            entry = prev + prev[0]
        else:
            raise ValueError("invalid data")
        out.append(entry)
        table.append(prev + entry[0])
        grow -= 1
        prev = entry
        if not grow:
            grow, width = 1 << width, width + 1
    return "".join(out).encode("utf-16", "surrogatepass").decode("utf-16")


def load(path):
    """Scene and Markdown of a diagram: .excalidraw, or .excalidraw.md with a json or compressed-json block."""
    path = Path(path)
    if forbidden(path):
        fail("the file is in an off-limits folder")
    # A drawing of the vault is read only from where the tools work; a file outside the vault is not theirs.
    inside = relative(path)
    if inside is None:
        inside = relative(os.path.realpath(path))
    if inside is not None:
        vault.policy.check(inside)
    if not path.is_file():
        fail(f"file not found: {path}")
    raw = path.read_text(encoding="utf-8")
    if path.suffix != ".md":
        return json.loads(raw), None
    m = re.search(r"^```(compressed-)?json\s*$(.*?)^```\s*$", raw, re.S | re.M)
    if not m:
        fail(f"no drawing in {path}")
    try:
        return json.loads(_lz_decompress(m[2]) if m[1] else m[2]), raw
    except ValueError as e:
        fail(f"the drawing in {path} cannot be read: {e}")


# ------------------------------------------------------------------ Obsidian: the plugin writes the drawing
PATCH = Path(__file__).resolve().with_name("patch.md")


def request_id():
    return f"skill-{int(time.time() * 1000)}-{_id()}"


def read_drawing(path, source):
    """Elements and revision of a drawing, page by page."""
    els, offset, revision = [], 0, None
    while offset is not None:
        more = {"offset": offset, "revision": revision} if offset else {}
        d = vault.excalidraw("read", {"path": path, "source": source, "detail": "elements", "limit": 200, **more})["data"]
        els, revision, offset = els + d["elements"], d["revision"], d.get("nextOffset")
    return els, revision


def run_patch(path, **args):
    return vault.excalidraw_script(str(PATCH), {"path": path, "args": args})


STYLE = ("angle", "strokeColor", "backgroundColor", "fillStyle", "strokeWidth", "strokeStyle", "roughness", "opacity",
         "locked", "link", "roundness")
FONT = ("text", "fontSize", "fontFamily", "textAlign", "verticalAlign")


def skeletons(els):
    """The scene in the form of :create. What it cannot say is added after: label colours, groups, customData."""
    labels = {e["containerId"]: e for e in els if e["type"] == "text" and e["containerId"]}
    out = []
    for e in els:
        if e["type"] == "text" and e["containerId"]:
            continue
        k = dict(id=e["id"], type=e["type"], x=e["x"], y=e["y"], **{f: e[f] for f in STYLE if f in e})
        if e["type"] == "text":
            k.update({f: e[f] for f in FONT})
            k["x"] += {"left": 0, "center": e["width"] / 2, "right": e["width"]}[e["textAlign"]]  # x is the anchor
        elif e["type"] in ("line", "arrow"):
            k.update(points=e["points"], width=e["width"], height=e["height"], startArrowhead=e["startArrowhead"], endArrowhead=e["endArrowhead"])
            if e["type"] == "line" and len(e["points"]) > 3 and e["points"][0] == e["points"][-1]:
                k["polygon"] = e.get("polygon", True)  # an icon of the library may say no
            for f in ("start", "end"):
                if e[f + "Binding"]:
                    k[f] = {"id": e[f + "Binding"]["elementId"]}
        else:
            k.update(width=e["width"], height=e["height"])
        if e["id"] in labels:
            k["label"] = {f: labels[e["id"]][f] for f in FONT}
        out.append(k)
    return out


def group_order(els):
    """Groups from the inner to the outer: :apply adds each new group after those that an element already has."""
    left = {e["id"]: list(e["groupIds"]) for e in els if e["groupIds"]}
    out = []
    while any(left.values()):
        g = next((g[0] for g in left.values() if g and all(h[0] == g[0] for h in left.values() if g[0] in h)), None)
        if g is None:
            fail("the groups of the scene are nested in an order that :apply cannot make")
        members = [i for i, h in left.items() if g in h]
        out.append((g, members))
        for i in members:
            left[i].pop(0)
    return out


# Made anew by the plugin at each write, or empty fields that it adds: no loss if they differ.
VOLATILE = {"id", "seed", "version", "versionNonce", "updated", "created", "index", "lastCommittedPoint", "isDeleted"}


def differences(want, have, ids):
    """Fields of the scene that the drawing does not have as wanted. ids: from the scene to the drawing."""
    found, by_id = [], {e["id"]: e for e in have}
    m = lambda i: ids.get(i, i)
    back = {v: k for k, v in ids.items()}
    groups = {}  # a group is its members, because its id changes
    for side, els in (("want", want), ("have", have)):
        for e in els:
            for g in e["groupIds"]:
                groups.setdefault((side, g), set()).add(m(e["id"]) if side == "want" else e["id"])
    for e in want:
        h = by_id.get(m(e["id"]))
        if h is None:
            found.append((e, "element", "present", None))
            continue
        for f in set(e) - VOLATILE:
            a, b = e[f], h.get(f)
            if f == "containerId":
                a = m(a)
            elif f == "boundElements":
                a, b = sorted(m(x["id"]) for x in a), sorted(x["id"] for x in b or [])
            elif f == "groupIds":
                a, b = [sorted(groups["want", g]) for g in a], [sorted(groups["have", g]) for g in b]
            elif f.endswith("Binding") and a:
                a = dict(a, elementId=m(a["elementId"]))
            elif f == "customData":
                b = {k: v for k, v in (b or {}).items() if k != "legacyTextWrap"}
            if not _same(a, b):
                found.append((e, f, a, b))
        if h.get("customData") and "customData" not in e and set(h["customData"]) - {"legacyTextWrap"}:
            found.append((e, "customData", None, h["customData"]))
    for h in have:
        if h["id"] not in back and not h.get("isDeleted"):
            found.append((h, "element", None, "present"))
    order = [back[h["id"]] for h in have if h["id"] in back]
    if order != [e["id"] for e in want if m(e["id"]) in by_id]:
        found.append((want[0], "order", "of the scene", "another"))
    return found


def _same(a, b, tol=.05):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        return abs(a - b) <= tol
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k], 1e-3) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b


def write_drawing(els, path, force, mark):
    """Creates the drawing, or replaces what it holds. Returns ids, differences that each step left, elements.
    mark: the file that holds the revision this scene wrote last (None for a temporary drawing)."""
    if not vault.excalidraw("status")["data"]["ready"]:
        fail("the Excalidraw plugin is not ready yet")
    exists = vault.kind(path) == "file"
    had = vault.drawing_tabs(path)  # tabs of the user: they stay open
    if exists and not force:
        if had:
            run_patch(path, save=True)  # what the user changed in the open tab is on disk before the comparison
        last = mark.read_text(encoding="utf-8").strip() if mark and mark.exists() else ""
        if read_drawing(path, "disk")[1] != last:
            fail(f"{path} exists and is not the last output of this scene: --force replaces it, "
                 "with the changes the user made by hand")
    steps, shapes = [], skeletons(els)
    try:
        if exists:
            vault.excalidraw("open", {"path": path})
            old, revision = read_drawing(path, "live")
            ops = [{"op": "delete", "ids": [e["id"] for e in old[i:i + 500]]} for i in range(0, len(old), 500)]
            r = vault.excalidraw("apply", {"requestId": request_id(), "path": path, "expectedRevision": revision,
                                           "operations": ops + [{"op": "add", "elements": shapes}]})
        else:
            vault.make_parents(path)
            r = vault.excalidraw("create", {"requestId": request_id(), "path": path, "elements": shapes})
            vault.excalidraw("open", {"path": path})
        ids = dict(r["data"]["idMap"])
        have, revision = read_drawing(path, "live")
        ids |= _label_ids(els, have, ids)
        steps.append((":apply (add)" if exists else ":create", differences(els, have, ids)))
        # colours of the labels and groups: operations of :apply, at most 100 for each request
        looks = {}  # :create gives a label the colour of its shape and roughness 1
        for e, f, _, _ in steps[-1][1]:
            if e["type"] == "text" and f in ("strokeColor", "roughness"):
                looks.setdefault(ids[e["id"]], {})[f] = e[f]
        inks = [{"op": "update", "id": i, "set": look} for i, look in looks.items()]
        sets = [{"op": "group", "ids": [ids[i] for i in members]} for _, members in group_order(els)]
        ops = inks + sets
        for i in range(0, len(ops), 100):
            revision = vault.excalidraw("apply", {"requestId": request_id(), "path": path, "expectedRevision": revision,
                                                  "operations": ops[i:i + 100]})["revision"]
        have, revision = read_drawing(path, "live")
        steps.append((":apply", differences(els, have, ids)))
        # the rest, with the script
        patch, wanted = {}, {e["id"]: e for e in els}
        for e, f, a, b in steps[-1][1]:
            if f in ("element", "order", "groupIds", "boundElements"):
                continue
            if e["type"] == "text" and f in ("x", "y", "width", "height"):
                continue  # the plugin measures texts again at each load, half a pixel from the skill
            patch.setdefault(ids[e["id"]], {})[f] = (
                dict(e[f], elementId=ids[e[f]["elementId"]]) if f.endswith("Binding") and e[f] else wanted[e["id"]].get(f))
        run_patch(path, patch=patch, order=[ids[e["id"]] for e in els],
                  app={"theme": theme(), "viewBackgroundColor": COLORS[ROLES["background"]], "gridSize": 20})
    finally:
        vault.close_drawing(path, keep=had)
    # Opening a drawing moves the bound arrows by up to .02 and a save writes it: do it now, or the first opening of
    # the user would look like a change made by hand.
    vault.excalidraw("open", {"path": path})
    time.sleep(1)
    vault.close_drawing(path, keep=had)
    have, revision = read_drawing(path, "disk")
    steps.append((":script, on disk after a reopening", differences(els, have, ids)))
    if mark:
        mark.write_text(revision, encoding="utf-8")
    return ids, steps, have


def _label_ids(els, have, ids):
    """The plugin gives no id for a label: it is the text of the same container."""
    of = {h["containerId"]: h["id"] for h in have if h["type"] == "text" and h.get("containerId")}
    return {e["id"]: of[ids[e["containerId"]]] for e in els
            if e["type"] == "text" and e["containerId"] and ids[e["containerId"]] in of}


def export(path, png, forced=None, crop=None):
    """PNG of the drawing on disk, made by the plugin, as the user sees it."""
    if forbidden(png):
        fail("an off-limits folder cannot receive files")
    els = [e for e in read_drawing(path, "disk")[0] if not e.get("isDeleted")]
    if not els:
        fail("the drawing is empty")
    x0, y0, x1, y1 = _union(map(_bounds, els))
    side = max(crop[2:]) if crop else max(x1 - x0, y1 - y0) + 80
    fields = {"area": dict(zip(("x", "y", "width", "height"), crop))} if crop else {}
    vault.export_drawing(path, str(png), source="disk", theme=forced or theme(), padding=40,
                         scale=min(3 if crop else 2, max(1, 2000 / side)), **fields)
    print(f"PNG: {png} (drawing {x1 - x0:.0f}x{y1 - y0:.0f}, from x={x0:.0f}, y={y0:.0f})")


# ------------------------------------------------------------------ check
def _cut(p, q, b, m):
    """Length of the segment p-q inside the box b, shrunk by m on each side."""
    lo, hi = 0, 1
    for i in (0, 1):
        a, d, low, high = p[i], q[i] - p[i], b[i] + m, b[i + 2] - m
        if high <= low or (abs(d) < 1e-9 and not low < a < high):
            return 0
        if abs(d) >= 1e-9:
            t = sorted(((low - a) / d, (high - a) / d))
            lo, hi = max(lo, t[0]), min(hi, t[1])
    return max(0, hi - lo) * math.dist(p, q)


def _crossing(p, q, r, s):
    d = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
    if abs(d) < 1e-9:
        return None
    t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / d
    u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d
    a, b = 4 / (math.dist(p, q) or 1), 4 / (math.dist(r, s) or 1)
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) if a < t < 1 - a and b < u < 1 - b else None


def _along(p, q, r, s):
    """Length for which two segments run one over the other."""
    n = math.dist(p, q) or 1
    ux, uy = (q[0] - p[0]) / n, (q[1] - p[1]) / n
    far = [abs((t[0] - p[0]) * uy - (t[1] - p[1]) * ux) for t in (r, s)]
    if max(far) > 3:
        return 0
    a, b = sorted((t[0] - p[0]) * ux + (t[1] - p[1]) * uy for t in (r, s))
    return min(b, n) - max(a, 0)


def check(els, raw=None):
    """Problems of a diagram, one line each."""
    out = []
    els = [El(e) for e in els if not e.get("isDeleted")]
    by_id = {e["id"]: e for e in els}
    label_of = {e["containerId"]: e["text"] for e in els if e["type"] == "text" and e.get("containerId")}

    def name(e):
        data = e.get("customData") or {}
        what = f"icon {data['icon']!r}" if "icon" in data else e["type"]
        said = e.get("text") or label_of.get(e["id"]) or data.get("name")
        return f"{what} {said!r}" if said else f"{what} {e['id']} at ({e.x:.0f}, {e.y:.0f})"

    seen = set()
    for e in els:
        if e["id"] in seen:
            out.append(f"duplicate id: {e['id']}")
        seen.add(e["id"])
        refs = [b["id"] for b in e.get("boundElements") or []] + [e.get("containerId")]
        refs += [(e.get(k) or {}).get("elementId") for k in ("startBinding", "endBinding")]
        out += [f"broken reference: {name(e)} -> {r}" for r in refs if r and r not in by_id]
        for key in ("startBinding", "endBinding"):
            t = by_id.get((e.get(key) or {}).get("elementId"))
            if t and e["id"] not in [b["id"] for b in t.get("boundElements") or []]:
                out.append(f"broken reference: {name(t)} does not list its arrow {e['id']}")
        if e["type"] == "image":
            out.append(f"embedded image, the check does not look inside it: {e['id']}")
        if e.get("link", "") and e["link"].startswith("[["):
            path = e["link"].strip("[]").split("|")[0]
            if forbidden(VAULT / path):
                out.append(f"link of {name(e)}: off-limits folder, not checked")
            else:
                if "|" in e["link"]:
                    out.append(f"link of {name(e)}: it has an alias («|»), Obsidian then shows no preview on hover")
                problem = find_note(e["link"])[1]
                if problem:
                    out.append(f"link of {name(e)}: {problem}")
    outside = {}
    for e in els:
        for key in ("strokeColor", "backgroundColor"):
            if e.get(key, "transparent") not in STORED:
                outside.setdefault(e[key], []).append(e)
    out += [f"colour outside the palette: {c}, {len(v)} times, first {name(v[0])}" for c, v in outside.items()]
    if raw is not None:
        head = raw.split("\n## Drawing")[0]
        listed = set(re.findall(r" \^(\w{8})$", head, re.M))
        linked = set(re.findall(r"^(\w{8}): ", head, re.M))
        out += [f"text missing in «Text Elements»: {name(e)}" for e in els if e["type"] == "text" and e["id"] not in listed]
        out += [f"link missing in «Element Links»: {name(e)}" for e in els
                if e["type"] != "text" and (e.get("link") or "").startswith("[[") and e["id"] not in linked]

    # geometry: an icon counts as one box
    boxes, lines, frames = [], [], set()
    for z, e in enumerate(els):
        data = e.get("customData") or {}
        if "icon" in data:
            if e["groupIds"][0] not in frames:  # the first is the anchor, as large as the icon
                frames.add(e["groupIds"][0])
                boxes.append((e, _bounds(e), z))
        elif data.get("overlap"):
            continue
        elif e["type"] in ("arrow", "line"):
            lines.append((e, [(e.x + p[0], e.y + p[1]) for p in e["points"]]))
        elif e["type"] in ("text", "rectangle", "ellipse", "diamond"):
            boxes.append((e, _bounds(e), z))
    solid = lambda e: e["type"] == "text" or "icon" in (e.get("customData") or {})
    for i, (a, A, za) in enumerate(boxes):
        for b, B, zb in boxes[i + 1:]:
            if b.get("containerId") == a["id"]:
                continue
            if min(A[2], B[2]) - max(A[0], B[0]) <= 1 or min(A[3], B[3]) - max(A[1], B[1]) <= 1:
                continue
            a_in_b = B[0] <= A[0] and B[1] <= A[1] and B[2] >= A[2] and B[3] >= A[3]
            b_in_a = A[0] <= B[0] and A[1] <= B[1] and A[2] >= B[2] and A[3] >= B[3]
            if not solid(a) and not solid(b) and set(a.get("groupIds", [])) & set(b.get("groupIds", [])):
                continue  # shapes composed on purpose
            if solid(a) and solid(b) or not a_in_b and not b_in_a:
                out.append(f"overlap: {name(a)} and {name(b)}")
            elif a_in_b and not b_in_a and b.get("backgroundColor", "transparent") != "transparent":
                out.append(f"covered: {name(a)} is drawn before {name(b)}, which hides it")
    for i, (l, pts) in enumerate(lines):
        ends = {(l.get(k) or {}).get("elementId") for k in ("startBinding", "endBinding")}
        for p, q in zip(pts, pts[1:]):
            dx, dy = abs(p[0] - q[0]), abs(p[1] - q[1])
            if .5 < min(dx, dy) < 8 and max(dx, dy) > 24 and not l.get("roundness"):
                out.append(f"{l['type']} {_ends(l, pts, by_id, name)}: a segment is off level by {min(dx, dy):.1f}, "
                           f"near ({p[0]:.0f}, {p[1]:.0f})")
        crossed = {l["id"]}
        for b, B, _ in boxes:
            if b.get("containerId") in crossed:  # its own label, or the label of a shape already reported
                continue
            inside = sum(_cut(p, q, B, 2) for p, q in zip(pts, pts[1:]))
            holds = any(B[0] <= p[0] <= B[2] and B[1] <= p[1] <= B[3] for p in (pts[0], pts[-1]))
            if inside > 1 and (b["id"] in ends or solid(b) or not holds):
                crossed.add(b["id"])
                out.append(f"{l['type']} {_ends(l, pts, by_id, name)} crosses {name(b)}")
        for m, other in lines[i + 1:]:
            if "line" in (l["type"], m["type"]):  # a plain line is a divider or part of a figure
                continue
            both = [(p, q, r, s) for p, q in zip(pts, pts[1:]) for r, s in zip(other, other[1:])]
            hits = [c for four in both if (c := _crossing(*four))]
            same = any((l.get(k) or {}).get("elementId") == (m.get(k) or {"elementId": 0}).get("elementId")
                       for k in ("startBinding", "endBinding"))
            who = f"arrow {_ends(l, pts, by_id, name)}", f"arrow {_ends(m, other, by_id, name)}"
            if hits:
                out.append(f"{who[0]} crosses {who[1]} at ({hits[0][0]:.0f}, {hits[0][1]:.0f})")
            elif not same and any(_along(*four) > 10 for four in both):
                out.append(f"{who[0]} runs over {who[1]}")
    return out


def _ends(e, pts, by_id, name):
    said = []
    for key, p in (("startBinding", pts[0]), ("endBinding", pts[-1])):
        t = by_id.get((e.get(key) or {}).get("elementId"))
        said.append(name(t) if t else f"({p[0]:.0f}, {p[1]:.0f})")
    return "from " + " to ".join(said)


# ------------------------------------------------------------------ commands
def report(problems):
    print(f"problems: {len(problems)}")
    for p in problems:
        print(f"  - {p}")
    return 1 if problems else 0


def reset():
    """Empty the scene in place: a scene may have imported `elements` and `errors`."""
    elements.clear()
    errors.clear()
    _ids.clear()


def run_scene(scene):
    """Run the scene (a function) twice. The first run only learns which texts and icons it needs, so that the app is
    asked once for all of them; its output, errors and failures do not count."""
    global _collecting
    reset()
    _wanted_texts.clear()
    _wanted_icons.clear()
    _collecting = True
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            scene()
        except (Exception, SystemExit):
            pass
    _collecting = False
    new = sorted(_wanted_texts - set(_widths))
    _widths.update(zip(new, vault.measure_texts(new, MEASURE_FONT)))
    if _wanted_icons:
        load_lucide(_wanted_icons)
    reset()
    scene()


def output_path(out):
    path = relative(out)
    if forbidden(out):
        fail("an off-limits folder cannot receive diagrams")
    if not Path(out).name.endswith(".excalidraw.md"):
        fail("the output must end in .excalidraw.md")
    if path is None or not vault.policy.shown(path):
        fail(f"the output must be in a visible folder of the vault {VAULT}: {out}")
    return path


def build(args):
    scene = Path(args.scene).resolve()
    path = output_path(args.output)
    if not scene.is_file():
        fail(f"file not found: {scene}")
    sys.modules["excalidraw"] = sys.modules[__name__]
    try:
        run_scene(lambda: runpy.run_path(str(scene)))
    except CoreError:
        raise
    except Exception as e:
        at = [t.lineno for t in traceback.extract_tb(e.__traceback__) if t.filename == str(scene)]
        fail(f"{scene.name}, line {at[-1] if at else getattr(e, 'lineno', '?')}: {type(e).__name__}: {e}")
    if errors:
        print("Nothing written.")
        return report([f"error: {e}" for e in errors])
    # A drawing is replaced freely only while its revision is still the one that this scene wrote last.
    ids, steps, have = write_drawing(elements, path, args.force, scene.with_suffix(".last"))
    print(f"file: {args.output} ({len(elements)} elements, {sum(1 for e in elements if e['link'])} links)")
    for step, left in steps:
        count = {}
        for e, f, a, b in left:
            count.setdefault((e["type"], f), []).append((a, b))
        print(f"different after {step}: {len(left)}")
        for (kind, f), pairs in sorted(count.items()):
            print(f"  - {kind}.{f}: {len(pairs)}, first {str(pairs[0][0])[:90]} -> {str(pairs[0][1])[:90]}")
    code = report(check(have, vault.read(path)["content"]))
    export(path, Path(args.png or scene.with_suffix(".png")).resolve(), args.forced_theme)
    return code


def render(args):
    path = relative(args.file)
    if forbidden(args.file):
        fail("the file is in an off-limits folder")
    if path is None or not vault.policy.shown(path):
        fail("only a drawing in a visible folder of the vault can be rendered: the plugin makes the picture")
    export(path, Path(args.png).resolve(), args.forced_theme, args.crop)
    return 0


def icons(args):
    if args.search:
        print(", ".join(lucide_names(args.search)) or "no Lucide icon matches")
        return 0
    if not args.png:
        fail("icons needs --png <file.png> or --search <word>")
    names = args.names or list(catalogue())
    if not names:
        fail("no icon catalogue is configured: give the Lucide names (icons.md of the skill, or --search <word>)")

    def sheet():
        for i, n in enumerate(names):
            icon(n, i % 12 * 150, i // 12 * 130, 80, HUES[0])
            text(i % 12 * 150, i // 12 * 130 + 86, n, 16)

    run_scene(sheet)
    if errors:
        return report([f"error: {e}" for e in errors])
    path = vault.temporary_path("sheet", ".excalidraw.md")
    try:
        write_drawing(elements, path, True, None)
        export(path, Path(args.png).resolve())
    finally:
        if vault.kind(path) == "file":
            vault.remove_temporary(path)
    return 0


def read(args):
    if args.json:
        if Path(args.json).suffix.lower() not in (".excalidraw", ".json"):
            fail("--json must end in .excalidraw or .json")
        vault.check_destination(args.json)
    scene, raw = load(args.file)
    els = [e for e in scene["elements"] if not e.get("isDeleted")]
    print("texts:")
    for e in els:
        if e["type"] == "text":
            print("  " + e["text"].replace("\n", " / "))
    print("links:")
    for e in els:
        if e.get("link"):
            print(f"  {e['type']} {e['id']}: {e['link']}")
    if args.json:
        Path(args.json).write_text(json.dumps(scene, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"JSON: {args.json}")
    return 0


def show_config():
    """What this vault adds to the skill."""
    hues = ", ".join(HUES)
    print(f"vault: {VAULT}")
    print(f"configuration: {vault.config.source}")
    print(f"work folder: {vault.config.work_folder or '(vault root)'}")
    print(f"palette: {SETTINGS.get('palette', SKILL / 'palette.json')}")
    print(f"  colours: {hues}")
    print(f"  shades: {', '.join(f'{v} ({k})' for k, v in SHADES.items())}")
    print(f"  neutrals: {', '.join(f'{v} ({k})' for k, v in ROLES.items())}")
    print(f"theme: {SETTINGS.get('theme', 'auto')}")
    print(f"icons: {SETTINGS['icons'] if 'icons' in SETTINGS else 'Lucide, see ' + str(SKILL / 'icons.md')}")
    for item in SETTINGS.get("series", []):
        print(f"series for {', '.join(item['folders'])}: {item['file']}")
    print(f"language of the texts in the diagrams: {SETTINGS.get('text_language', 'that of the notes')}")
    print(f"language of the reply: {SETTINGS.get('reply_language', 'that of the request')}")
    return 0


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="configuration file of the vault")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    add = lambda name: sub.add_parser(name, parents=[common])
    b = add("build")
    b.add_argument("scene")
    b.add_argument("-o", "--output", required=True)
    b.add_argument("--png")
    b.add_argument("--force", action="store_true")
    r = add("render")
    for command in (b, r):  # both force the theme of the PNG
        forced = command.add_mutually_exclusive_group()
        for name in ("light", "dark"):
            forced.add_argument(f"--{name}", dest="forced_theme", action="store_const", const=name)
    r.add_argument("file")
    r.add_argument("--png", required=True)
    r.add_argument("--crop", type=lambda s: [float(v) for v in s.split(",")])
    i = add("icons")
    i.add_argument("names", nargs="*")
    i.add_argument("--png")
    i.add_argument("--search")
    for c in ("check", "read"):
        s = add(c)
        s.add_argument("file")
        if c == "read":
            s.add_argument("--json")
    add("config")
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    args = parser().parse_args(argv)
    try:
        setup(args.config)
        if args.command == "config":
            return show_config()
        if args.command in ("build", "read", "render", "icons"):
            return {"build": build, "read": read, "render": render, "icons": icons}[args.command](args)
        scene, raw = load(args.file)
        return report(check(scene["elements"], raw))
    except CoreError as e:
        fail(str(e))


__all__ = ["rect", "ellipse", "diamond", "polygon", "text", "arrow", "line", "icon", "group", "link", "measure"]

if __name__ == "__main__":
    sys.exit(main())
