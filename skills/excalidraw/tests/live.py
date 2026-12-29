"""One round on the running Obsidian, with a temporary drawing in the work folder that is removed at the end.

    python live.py --config <configuration file of the vault>

It draws a label, a group, a link, an icon, an arrow that touches and a normal one; reopens and saves and checks
that nothing moved; checks that a drawing changed since the last build is refused; exports a PNG.
"""
import argparse
import sys
import tempfile
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import excalidraw as draw  # noqa: E402


def check(condition, what):
    print(("ok   " if condition else "FAIL ") + what)
    if not condition:
        sys.exit(1)


def positions(path):
    els = draw.read_drawing(path, "disk")[0]
    return {e["id"]: [e["x"], e["y"], e["width"], e["height"], *sum(e.get("points") or [], [])] for e in els}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    draw.setup(parser.parse_args().config)
    vault = draw.vault
    note = draw.notes()[0] if draw.notes() else None

    def scene():
        a = draw.rect(0, 0, 220, 100, f"{draw.HUES[0]}.{draw.SHADES['soft']}", label="Start", link=note)
        b = draw.rect(420, 0, 220, 100, label="End", sub="with a sub")
        draw.arrow(a, b, "uses", touch=True)
        draw.arrow(b, a, via=[(b.cx, 200), (a.cx, 200)], out="bottom", into="bottom")
        picture = draw.icon(next(iter(draw.catalogue()), "database"), 0, 260, 80, draw.HUES[0])
        draw.group(picture, draw.text(100, 290, "a group", 20))

    draw.run_scene(scene)
    check(not draw.errors, f"the scene has no errors {draw.errors}")
    path = vault.temporary_path("live", ".excalidraw.md")
    with tempfile.TemporaryDirectory() as folder:
        mark, png = Path(folder) / "scene.last", Path(folder) / "picture.png"
        tabs = vault.drawing_tabs(path)
        try:
            ids, steps, have = draw.write_drawing(draw.elements, path, False, mark)
            left = [(e["type"], f) for e, f, _, _ in steps[-1][1] if not (e["type"] == "text" and f in ("x", "y", "width"))]
            check(not left, f"the drawing holds the scene {sorted(set(left))[:8]}")
            modes = [e["endBinding"]["mode"] for e in have if e.get("endBinding")]  # icons may hold arrows too
            check(sorted(modes) == ["inside", "orbit"], f"one arrow touches, one keeps the gap {modes}")
            check(not note or any(e["link"] for e in have), "the link is there")
            before = positions(path)
            vault.excalidraw("open", {"path": path})
            draw.run_patch(path, save=True)
            vault.close_drawing(path, keep=tabs)
            after = positions(path)
            moved = max(abs(u - v) for i in before for u, v in zip(before[i], after[i]))
            check(before.keys() == after.keys() and moved <= .02, f"reopened and saved, nothing moved ({moved:.4f})")
            check(vault.drawing_tabs(path) == tabs, "no tab is left open")
            vault.excalidraw("open", {"path": path})
            revision = draw.read_drawing(path, "live")[1]
            vault.excalidraw("apply", {"path": path, "expectedRevision": revision, "operations": [
                {"op": "add", "elements": [{"type": "rectangle", "id": "hand", "x": 700, "y": 0, "width": 50,
                                            "height": 50}]}]})
            vault.close_drawing(path, keep=tabs)
            try:
                draw.write_drawing(draw.elements, path, False, mark)
                check(False, "a drawing changed since the build is refused")
            except SystemExit as refusal:
                check("not the last output" in str(refusal), "a drawing changed since the build is refused")
            draw.export(path, png)
            check(png.read_bytes()[:4] == b"\x89PNG", "PNG exported")
        finally:
            vault.close_drawing(path, keep=tabs)
            if vault.kind(path) == "file":
                vault.remove_temporary(path)
    check(vault.kind(path) is None, "the temporary drawing is removed")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    main()
