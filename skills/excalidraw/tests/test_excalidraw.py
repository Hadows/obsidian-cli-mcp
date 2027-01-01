"""Offline tests of the drawing script, over the fake app of the server tests."""
import argparse
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parents[2] / "server" / "tests"))

from fake import OFF, make_vault  # noqa: E402

import excalidraw as draw  # noqa: E402
from obsidian_cli_mcp.core import CoreError  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))

    def open(self, settings=None, files=None, **config):
        extra = {"skills": {"excalidraw": settings}} if settings else {}
        vault, self.fake = make_vault(str(self.root), files or {}, **extra, **config)
        draw.setup(found=vault)
        draw.reset()
        draw._widths.clear()
        return vault

    def custom_palette(self):
        """The default palette with other names, mapped to the roles."""
        data = json.loads((draw.SKILL / "palette.json").read_text(encoding="utf-8"))
        neutral = {r: f"n-{r}" for r in draw.NEUTRAL_ROLES}
        shades = {r: f"s-{r}" for r in draw.SHADE_ROLES}
        data["neutral"] = {neutral[r]: v for r, v in data["neutral"].items()}
        data["colors"] = {f"c-{c}": {shades[s]: v for s, v in d.items()} for c, d in data["colors"].items()}
        data["roles"] = {"neutral": neutral, "shades": shades,
                         "colors": {c: f"c-{c}" for c in json.loads((draw.SKILL / "palette.json").read_text(encoding="utf-8"))["colors"]}}
        path = self.root / "palette.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)


class Palette(Case):
    def test_default_names_and_roles(self):
        self.open()
        draw._collecting = False
        box = draw.rect(0, 0, 100, 50, "blue.soft", "blue.line")
        plain = draw.rect(0, 60, 100, 50)
        draw.line([(0, 0), (10, 0)])
        self.assertEqual(box["strokeColor"], "#1971c2")
        self.assertEqual(plain["strokeColor"], draw.COLORS["ink"])
        self.assertEqual(draw.elements[-1]["strokeColor"], draw.COLORS["inactive"])
        self.assertEqual(draw.errors, [])

    def test_a_vault_with_its_own_names(self):
        self.open({"palette": self.custom_palette()})
        plain = draw.rect(0, 0, 100, 50, "c-blue.s-full", None)
        draw.arrow(plain, (300, 25), head="triangle_outline")
        self.assertEqual((plain["strokeColor"], plain["backgroundColor"]), ("transparent", "#4dabf7"))
        self.assertEqual(draw.elements[-1]["backgroundColor"], draw.COLORS["n-background"])
        self.assertEqual(draw.errors, [])
        draw.rect(0, 0, 10, 10, "blue.soft")
        self.assertIn("outside the palette", draw.errors[0])

    def write(self, data):
        path = self.root / "palette.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return {"palette": str(path)}

    def test_a_palette_replaces_only_what_it_names(self):
        self.open()
        default = dict(draw.COLORS)
        self.open(self.write({"neutral": {"ink": "#000000"}, "colors": {"blue": {"line": "#123456"}}}))
        self.assertEqual(draw.COLORS, default | {"ink": "#000000", "blue.line": "#123456"})

    def test_own_names_and_a_partial_palette(self):
        self.open(self.write({"roles": {"colors": {"blue": "azure"}, "shades": {"line": "edge"}},
                              "colors": {"azure": {"edge": {"stored": "#123456", "seen": "#654321"}}}}))
        self.assertEqual((draw.COLORS["azure.edge"], draw.COLORS["azure.soft"]), ("#123456", "#e7f5ff"))
        self.assertNotIn("blue.edge", draw.COLORS)
        self.assertEqual(draw.HUES[0], "azure")

    def test_nothing_can_be_added_and_the_valid_names_are_listed(self):
        for data, valid in (({"neutral": {"paper": "#ffffff"}}, "background"), ({"colors": {"teal": {}}}, "violet"),
                            ({"colors": {"blue": {"pale": "#ffffff"}}}, "medium"), ({"shades": {}}, "colors"),
                            ({"roles": {"colors": {"teal": "x"}}}, "violet"), ({"theme": "dark"}, "neutral"),
                            ({"roles": {"colors": {"blue": "red"}}}, "same name"),
                            ({"neutral": {"ink": "black"}}, "#rrggbb")):
            with self.subTest(palette=data), self.assertRaisesRegex(SystemExit, valid):
                self.open(self.write(data))


class Theme(Case):
    def test_auto_is_what_obsidian_shows_and_is_asked_once(self):
        vault = self.open()
        asked = []
        real = vault.app_theme
        vault.app_theme = lambda: asked.append(1) or real()
        self.fake.theme = "light"
        self.assertEqual((draw.theme(), draw.theme(), len(asked)), ("light", "light", 1))

    def test_a_forced_setting_does_not_ask(self):
        for wanted in ("light", "dark"):
            vault = self.open({"theme": wanted})
            vault.app_theme = None
            self.assertEqual(draw.theme(), wanted)
        with self.assertRaisesRegex(SystemExit, "auto, light, dark"):
            self.open({"theme": "black"})

    def test_the_options_force_the_png(self):
        for command in (["build", "s.py", "-o", "x"], ["render", "x", "--png", "y"]):
            for option, wanted in (([], None), (["--light"], "light"), (["--dark"], "dark")):
                self.assertEqual(draw.parser().parse_args(command + option).forced_theme, wanted)


class Arrows(Case):
    def test_touching_arrows_are_bound_inside(self):
        self.open()
        a, b = draw.rect(0, 0, 100, 50), draw.rect(300, 0, 100, 50)
        plain = draw.arrow(a, b)
        touching = draw.arrow(a, b, touch=True)
        uml = draw.arrow(a, b, head="diamond_outline")
        self.assertEqual([plain["startBinding"]["mode"], plain["endBinding"]["mode"]], ["orbit", "orbit"])
        for arrow in (touching, uml):
            self.assertEqual([arrow["startBinding"]["mode"], arrow["endBinding"]["mode"]], ["inside", "inside"])
        self.assertAlmostEqual(touching.x, 100, places=3)

    def test_a_label_follows_its_arrow_as_the_plugin_keeps_it(self):
        self.open()
        draw._collecting = False
        draw._widths["x"] = 10
        a, b = draw.rect(0, 0, 100, 50), draw.rect(300, 0, 100, 50)
        arrow = draw.arrow(a, b, "x", head="triangle")
        after = draw.elements[draw.elements.index(arrow) + 1:]
        self.assertEqual([e["type"] for e in after], ["text", "line"])


class TwoRuns(Case):
    SCENE = """from excalidraw import *
from excalidraw import elements, errors
print("ran", len(elements), len(errors))
t = text(0, 0, "a title")
rect(t.right + 10, 0, 100, 50, label=f"{t.w:.0f}")
errors.extend([] if len(elements) == 3 else ["not emptied"])
"""

    def test_texts_are_measured_in_one_batch(self):
        vault = self.open()
        scene = self.root / "scene.py"
        scene.write_text(self.SCENE, encoding="utf-8")
        asked = []
        real = vault.measure_texts
        vault.measure_texts = lambda texts, font: asked.append(list(texts)) or real(texts, font)
        sys.modules["excalidraw"] = draw
        out = io.StringIO()
        with redirect_stdout(out):
            draw.run_scene(lambda: __import__("runpy").run_path(str(scene)))
        self.assertEqual(out.getvalue().strip(), "ran 0 0")  # the first run says nothing
        self.assertEqual(draw.errors, [])
        self.assertEqual(len(draw.elements), 3)
        self.assertEqual(draw.elements[0]["width"], 10.0 * len("a title") * 20 / 100 + 1)
        # the label depends on a measure: it is asked alone, after the batch
        self.assertIn("a title", asked[0])
        self.assertEqual(asked[1:], [["15"]])


class Settings(Case):
    def test_wrong_settings_are_refused(self):
        for settings in ({"palete": "x"}, {"palette": "missing.json"}, {"icons": str(HERE / "test_excalidraw.py")},
                         {"series": [{"folder": "x"}]}, {"link_folders": "Home"}):
            with self.subTest(settings=settings), self.assertRaises(SystemExit):
                self.open(settings)


class Links(Case):
    def test_notes_of_the_link_folders_and_never_off_limits(self):
        self.open({"link_folders": ["Notes"]},
                  {"Notes/a.md": "# Part", "Other/a.md": "", "Notes/_old/b.md": "", OFF + "/c.md": ""})
        self.assertEqual(draw.find_note("a#Part"), ("[[a#Part]]", None))
        self.assertIn("note not found", draw.find_note("b")[1])
        self.assertIn("off-limits", draw.find_note(OFF + "/c")[1])


class Protection(Case):
    PATH = "Notes/d.excalidraw.md"

    def test_a_drawing_changed_since_the_last_build_is_not_replaced(self):
        vault = self.open(files={self.PATH: "d"})
        vault.excalidraw = lambda command, request=None: (
            {"data": {"ready": True}} if command == "status"
            else {"data": {"elements": [], "revision": "disk:new", "nextOffset": None}})
        mark = self.root / "scene.last"
        for written in (None, "disk:old", "0" * 64):  # no mark, a changed drawing, a mark in the old format
            if written:
                mark.write_text(written, encoding="utf-8")
            with self.subTest(mark=written), self.assertRaisesRegex(SystemExit, "not the last output"):
                draw.write_drawing([], self.PATH, False, mark)


class Large(Case):
    """A drawing of more elements than the plugin takes in one `create` or in one `add`."""
    PATH = "Notes/d.excalidraw.md"

    def scene(self, files=None, old=0, refusal=None):
        vault = self.open(files=files)
        for i in range(301):  # the shapes first, then the arrows: they fall in different blocks
            draw.rect(i * 200, 0, 100, 50)
        boxes = list(draw.elements)
        for a, b in zip(boxes, boxes[1:]):
            draw.arrow(a, b)
        draw.group(boxes[0], boxes[1])
        draw.group(*draw.elements)  # more members than one `group` takes, around a smaller group
        held, sent = [{"id": f"old{i}"} for i in range(old)], []

        def script(path, request):
            patch = request["args"]["patch"]
            held[:] = [{**e, **patch.get(e["id"], {})} for e in held]

        def add(blocks):
            """As the plugin: a binding holds only inside one block."""
            bound = {}
            for block in blocks:
                own = {k["id"] for k in block}
                for k in block:
                    for end in ("start", "end"):
                        if end in k:
                            self.assertIn(k[end]["id"], own, "Binding must reference an element in this batch")
                            bound[k["id"], end] = k[end]["id"]
            held[:] = json.loads(json.dumps(draw.elements))
            for e in held:
                for end in ("start", "end"):
                    if e.get(end + "Binding") and (e["id"], end) not in bound:
                        e[end + "Binding"] = None
                e["boundElements"] = [x for x in e["boundElements"] if (x["id"], "start") in bound
                                      or (x["id"], "end") in bound]

        def plugin(command, request=None):
            if command == "read":
                at = request.get("offset", 0)
                return {"data": {"elements": held[at:at + 200], "revision": "r",
                                 "nextOffset": at + 200 if at + 200 < len(held) else None}}
            if command not in ("create", "apply"):
                return {"data": {"ready": True}}
            if command == "apply" and refusal:
                raise refusal
            operations = request.get("operations", [{"op": "add", "elements": request.get("elements", [])}])
            blocks = [o["elements"] for o in operations if o["op"] == "add"]
            self.assertTrue(all(len(b) <= draw.BATCH for b in blocks))
            ids = [k["id"] for b in blocks for k in b]
            sent.append((command, [o["op"] for o in operations], ids))
            self.fake.files.setdefault(request["path"], "")
            if ids:
                add(blocks)
            return {"data": {"idMap": dict(zip(ids, ids))}, "revision": "r"}

        vault.excalidraw, vault.excalidraw_script = plugin, script
        self.held = held
        return sent

    def whole(self):
        """Every field of the scene is in the drawing, the bindings across blocks too."""
        same = {e["id"]: e["id"] for e in draw.elements}
        self.assertEqual(draw.differences(draw.elements, self.held, same), [])

    def test_a_new_one_is_created_empty_and_filled_by_one_request(self):
        sent = self.scene()
        draw.write_drawing(draw.elements, self.PATH, False, None)
        everything = [e["id"] for e in draw.elements]
        self.assertEqual(sent, [("create", ["add"], []), ("apply", ["add", "add"], everything)])
        self.whole()

    def test_an_existing_one_is_replaced_by_one_request(self):
        sent = self.scene(files={self.PATH: "d"}, old=600)
        draw.write_drawing(draw.elements, self.PATH, True, None)
        everything = [e["id"] for e in draw.elements]
        self.assertEqual(sent, [("apply", ["delete", "delete", "add", "add"], everything)])
        self.whole()

    def test_a_new_one_that_the_plugin_refuses_leaves_no_file(self):
        self.scene(refusal=CoreError("too large"))
        with self.assertRaisesRegex(CoreError, "too large"):
            draw.write_drawing(draw.elements, self.PATH, False, None)
        self.assertNotIn(self.PATH, self.fake.files)


class Outputs(Case):
    def test_only_visible_drawings_of_the_vault(self):
        self.open()
        self.assertEqual(draw.output_path(str(self.root / "Notes/x.excalidraw.md")), "Notes/x.excalidraw.md")
        for bad in (self.root / ".tmp/x.excalidraw.md", self.root / OFF / "x.excalidraw.md",
                    self.root.parent / "x.excalidraw.md", self.root / "Notes/x.md"):
            with self.subTest(out=str(bad)), self.assertRaises(SystemExit):
                draw.output_path(str(bad))


class VisibleFolders(Case):
    DRAWING = '{"elements": [{"id": "a", "type": "text", "text": "hello"}]}'
    REFUSED = (SystemExit, CoreError)

    def setUp(self):
        super().setUp()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        self.outside = Path(os.path.realpath(elsewhere.name))
        for folder in (self.root / "Notes", self.root / "Other", self.root / ".hidden", self.root / OFF, self.outside):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "d.excalidraw").write_text(self.DRAWING, encoding="utf-8")
        self.open(visible_folders=["Notes"])

    def read(self, file, target=None):
        out = io.StringIO()
        with redirect_stdout(out):
            draw.read(argparse.Namespace(file=str(file), json=str(target) if target else None))
        return out.getvalue()

    def test_a_drawing_out_of_them_is_not_read(self):
        for folder in (self.root / "Other", self.root / ".hidden", self.root / OFF,
                       self.root / "Notes" / ".." / "Other"):
            path = folder / "d.excalidraw"
            for name, use in (("read", self.read), ("check", draw.load),
                              ("render", lambda p: draw.render(argparse.Namespace(
                                  file=str(p), png=str(self.outside / "d.png"), forced_theme=None, crop=None)))):
                with self.subTest(command=name, path=str(path)), self.assertRaises(self.REFUSED):
                    use(path)
        self.assertEqual(self.fake.calls, [])
        for folder in (self.root / "Notes", self.outside):  # a file outside the vault is not a note
            with self.subTest(folder=str(folder)):
                self.assertIn("hello", self.read(folder / "d.excalidraw"))

    def test_the_json_never_lands_among_the_notes(self):
        drawing = self.root / "Notes" / "d.excalidraw"
        for target in (self.root / "Notes" / "copy.excalidraw", self.root / "Notes" / "d.excalidraw",
                       self.root / OFF / "copy.json", self.outside / "copy.md", self.outside / "copy.py"):
            with self.subTest(target=str(target)):
                before = target.read_text(encoding="utf-8") if target.is_file() else None
                with self.assertRaises(self.REFUSED):
                    self.read(drawing, target)
                self.assertEqual(target.read_text(encoding="utf-8") if target.is_file() else None, before)
        for target in (self.outside / "copy.excalidraw", self.root / "Other" / "copy.json"):
            with self.subTest(target=str(target)):
                self.read(drawing, target)
                self.assertEqual(json.loads(target.read_text(encoding="utf-8")), json.loads(self.DRAWING))


class Reading(Case):
    def test_read_says_whom_each_arrow_joins(self):
        self.open()
        draw._collecting = False
        draw._widths.update({"A": 10, "B": 10})
        a, b = draw.rect(0, 0, 100, 50, label="A"), draw.rect(300, 0, 100, 50, label="B")
        draw.arrow(a, b)
        path = self.root / "d.excalidraw"
        path.write_text(json.dumps({"elements": draw.elements}), encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            draw.read(argparse.Namespace(file=str(path), json=None))
        self.assertIn("arrows:\n  «A» -> «B»\n", out.getvalue())


if __name__ == "__main__":
    unittest.main()
