"""Offline tests: a temporary folder stands for the vault, the drawings are made with the functions of `excalidraw`."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parents[2] / "server" / "tests"))

from fake import OFF, make_vault  # noqa: E402

import check_diagram as check  # noqa: E402

draw = check.draw


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        self.vault()

    def vault(self, **config):
        vault, self.fake = make_vault(str(self.root), {}, **config)
        draw.setup(found=vault)
        draw.reset()
        draw._widths.clear()
        draw._collecting = False
        self.found_vault = vault

    def write(self, path, text):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def drawing(self, path, build, head=""):
        """A drawing file as the plugin writes it: links repeated in the Markdown part, then the elements."""
        draw.reset()
        build()
        self.assertEqual([e for e in draw.errors if "too short" not in e], [])
        links = "".join(f"{e['id']}: {e['link']}\n" for e in draw.elements if e["link"])
        scene = json.dumps({"type": "excalidraw", "elements": draw.elements})
        self.write(path, f"---\nexcalidraw-plugin: parsed\n---\n# Excalidraw Data\n\n## Element Links\n{links}{head}\n"
                         f"%%\n## Drawing\n```json\n{scene}\n```\n%%\n")

    def run_script(self, *argv):
        args = check.parser().parse_args(list(argv))
        draw.setup(found=self.found_vault)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            {"find": check.find, "list": check.overview, "extract": check.extract}[args.command](args)
        return out.getvalue()

    def read(self, path, *notes):
        return self.run_script("extract", path, *[a for n in notes for a in ("--note", n)])


def linked(note):
    """A box that links a note, without asking the app for the list of notes."""
    def build():
        draw.rect(0, 0, 200, 80, label="Server")["link"] = f"[[{note}]]"
    return build


class Structure(Case):
    def joints(self, build):
        draw.reset()
        build()
        things, joints = draw.structure(draw.elements)
        return [draw.described(j, things, joints) for j in joints]

    def two(self):
        return draw.rect(0, 0, 100, 60, label="A"), draw.rect(400, 0, 100, 60, label="B")

    def test_attached_arrow_with_a_label_points_at_its_head(self):
        def build():
            a, b = self.two()
            draw.arrow(a, b, "calls")
        self.assertEqual(self.joints(build), ["«A» -> «B», label «calls»"])

    def test_an_arrow_with_its_only_head_at_the_start_is_turned(self):
        def build():
            a, b = self.two()
            draw.arrow(a, b, head=None, tail="arrow")
        self.assertEqual(self.joints(build), ["«B» -> «A»"])

    def test_the_symbols_drawn_as_polygons_are_heads(self):
        def build():
            a, b = self.two()
            draw.arrow(a, b, head="triangle_outline", style="dashed")
        self.assertEqual(self.joints(build), ["«A» -> «B» (dashed, triangle_outline head at the second end)"])

    def test_a_stroke_across_the_end_is_a_bar(self):
        def build():
            a, b = self.two()
            arrow = draw.arrow(a, b, head=None)
            x = arrow["x"] + arrow["points"][-1][0]
            draw.line([(x, 20), (x, 40)])
        self.assertEqual(self.joints(build), ["«A» -> «B» (bar head at the second end)"])

    def test_free_ends_are_marked_and_far_ones_join_nothing(self):
        def build():
            self.two()
            draw.arrow((120, 30), (380, 30))
            draw.arrow((120, 200), (380, 200))
        self.assertEqual(self.joints(build), ["«A» (near, not attached) -> «B» (near, not attached)",
                                              "nothing at (120, 200) -> nothing at (380, 200)"])

    def test_a_branch_tells_where_its_trunk_goes(self):
        def build():
            a, b = self.two()
            child = draw.rect(0, 200, 100, 60, label="C")
            draw.arrow(a, b)
            draw.line([(child.cx, child.y - 6), (child.cx, 130), (250, 130), (250, 30)])
        self.assertEqual(self.joints(build)[1], "«C» (near, not attached) -- the arrow («A» to «B») (line, inactive)")

    def test_rules_and_dividers_join_nothing(self):
        def build():
            a, _ = self.two()
            draw.line([(0, 500), (900, 500)])
            draw.line([(0, 30), (100, 30)])
        self.assertEqual(self.joints(build), [])

    def test_a_free_text_on_an_arrow_is_a_guess_and_a_long_one_is_not(self):
        def build():
            a, b = self.two()
            draw.text(0, -10, "A long sentence that explains the whole drawing to its reader", 30)
            draw.arrow(a, b)
            draw.text(220, 2, "maybe")
        self.assertEqual(self.joints(build), ["«A» -> «B», text beside it (guess) «maybe»"])

    def test_names_from_sub_icon_and_zone(self):
        draw.reset()
        zone = draw.rect(0, 0, 500, 300)
        draw.text(10, 10, "Backend")
        draw.rect(20, 60, 200, 90, label="Queue", sub="FIFO")
        anchor = draw._add("rectangle", 300, 60, 40, 40, strokeColor="transparent", groupIds=["g"],
                           customData={"icon": "database"})
        draw.text(320, 108, "orders", align="center")
        things, _ = draw.structure(draw.elements)
        by_name = {t["name"]: t for t in things if t["type"] != "text"}
        self.assertEqual(by_name["Queue"]["sub"], "FIFO")
        self.assertEqual(by_name["orders"]["id"], anchor["id"])
        self.assertEqual(by_name["Backend"]["id"], zone["id"])
        self.assertEqual(by_name["Queue"]["inside"], zone["id"])


class Shapes(Case):
    def read_things(self, build):
        draw.reset()
        build()
        return draw.structure(draw.elements)

    def test_branches_are_read_together(self):
        def build():
            top = draw.rect(200, 0, 100, 60, label="Base")
            one, two = draw.rect(0, 300, 100, 60, label="One"), draw.rect(400, 300, 100, 60, label="Two")
            draw.arrow((250, 150), top, head="triangle_outline")
            draw.line([(one.cx, 294), (one.cx, 150), (250, 150)])
            draw.line([(two.cx, 294), (two.cx, 150), (250, 150)])
        things, joints = self.read_things(build)
        self.assertEqual([line for _, line in draw.networks(things, joints, lambda t: t["name"])],
                         ["from One, Two to Base"])

    def test_the_sample_of_a_legend_and_a_divider(self):
        def build():
            draw.rect(0, 0, 100, 60, label="A")
            draw.arrow((0, 500), (60, 500), style="dashed")
            draw.text(72, 488, "optional")
            draw.line([(0, 30), (600, 30)], color="@divider" if "divider" in draw.ROLES else "divider")
        things, joints = self.read_things(build)
        self.assertEqual([draw.described(j, things, joints) for j in joints],
                         ["sample of a legend: this stroke means «optional» (dashed)"])

    def test_a_tab_names_its_package(self):
        def build():
            draw.rect(0, 0, 90, 30, label="core")
            draw.rect(0, 30, 400, 200)
            draw.text(20, 60, "the rules of everything")
        things, _ = self.read_things(build)
        named = [(t["name"], t["by"]) for t in things if t["type"] == "rectangle"]
        self.assertEqual(named, [("core", "its tab")])

    def test_a_symbol_is_named_by_its_caption_and_a_zone_by_what_it_holds(self):
        def build():
            draw.rect(0, 0, 400, 300)
            draw.rect(20, 20, 100, 50, label="Cache")
            draw.ellipse(200, 100, 60, 60)
            draw.text(230, 170, "Coin", align="center")
        things, _ = self.read_things(build)
        names = {t["type"] + " " + str(t["by"]): t["name"] for t in things if t["type"] != "text"}
        self.assertEqual(names["ellipse the text next to it"], "Coin")
        self.assertEqual(names["rectangle the first text inside it"], "Coin")

    def test_a_closed_line_gives_an_invisible_shape_its_colours_and_alone_is_a_shape(self):
        def build():
            pill = draw.rect(0, 0, 100, 40, stroke=None, label="Start")
            outline = draw.polygon([(0, 0), (100, 0), (100, 40), (0, 40)], "red.soft", "red.line")
            draw.group(pill, outline)
            draw.polygon([(0, 200), (40, 200), (40, 220), (20, 225), (0, 220)], "panel")
            draw.text(52, 200, "start and end")
        things, _ = self.read_things(build)
        by_name = {t["name"]: t for t in things if t["type"] != "text"}
        self.assertEqual(by_name["Start"]["element"]["backgroundColor"], draw.COLORS["red.soft"])
        self.assertEqual(by_name["start and end"]["type"], "polygon")

    def test_the_title_beside_an_icon_wins_over_the_text_under_it(self):
        def build():
            draw._add("rectangle", 0, 0, 40, 40, strokeColor="transparent", groupIds=["g"],
                      customData={"icon": "database"})
            draw.text(0, 50, "a long description of it", 16)
            draw.text(50, 8, "Store", 24)
        things, _ = self.read_things(build)
        self.assertEqual([t["name"] for t in things if t["type"] == "icon"], ["Store"])


class Links(Case):
    def setUp(self):
        super().setUp()
        self.write("Notes/Server.md", "# Server\n\n## Set up ##\nA line ^abc\n\n```\n## Not a heading\n```\n")
        self.write("Other/Twice.md", "")
        self.write("Third/Twice.md", "")
        self.write("Notes/pic.png", "")

    def test_what_a_link_means(self):
        notes = check.Notes()
        source = "Notes/d.excalidraw.md"
        for target, status in (("Server", "ok"), ("server|alias", "ok"), ("Notes/Server.md", "ok"),
                               ("Server#Set up", "ok"), ("Server#^abc", "ok"), ("pic.png", "ok"),
                               ("Server#Not a heading", "broken"), ("Server#^zzz", "broken"), ("Gone", "broken"),
                               ("Twice", "ambiguous"), ("Other/Twice", "ok"), ("https://example.org", "external"),
                               (f"{OFF}/x", "off-limits")):
            with self.subTest(target=target):
                self.assertEqual(notes.resolve(target, source)[0], status)

    def test_off_limits_and_hidden_folders_are_never_entered(self):
        self.write(f"{OFF}/diary.md", "secret")
        self.write(".trash/Server.md", "")
        files = check.Notes().files
        self.assertEqual([f for f in files if f.startswith((OFF, ".trash"))], [])
        self.assertIn("Notes/Server.md", files)

    def test_only_the_visible_folders(self):
        self.vault(visible_folders=["Notes"])
        self.assertEqual(sorted(check.Notes().files), ["Notes/Server.md", "Notes/pic.png"])

    def test_a_broken_link_is_reported_as_certain(self):
        self.drawing("Notes/d.excalidraw.md", linked("Gone"))
        out = self.run_script("list", "Notes")
        self.assertIn("broken links (certain): 1", out)
        self.assertIn("BROKEN LINK: [[Gone]] on «Server» [E1]", out)


class Find(Case):
    def setUp(self):
        super().setUp()
        self.write("Notes/Server.md", "# Server\n")
        self.write("Notes/Alone.md", "")
        self.drawing("Drawings/d.excalidraw.md", linked("Server"))

    def test_drawings_of_a_note_without_the_app(self):
        self.fake.calls.clear()  # the app measured the texts while the drawing was made
        out = self.run_script("find", "Server")
        self.assertIn("Drawings/d.excalidraw.md\n    [[Server]] -> Notes/Server.md", out)
        self.assertEqual((self.fake.calls, self.fake.launched), ([], []))

    def test_none(self):
        self.assertIn("no drawing links these notes (1 drawings looked at)", self.run_script("find", "Notes/Alone.md"))

    def test_links_that_name_a_note_which_is_gone(self):
        (self.root / "Notes/Server.md").unlink()
        out = self.run_script("find", "Notes/Server.md")
        self.assertIn("no such file", out)
        self.assertIn("[[Server]] (broken: there is no such file)", out)

    def test_a_link_only_in_a_compressed_drawing_part_is_read_from_the_markdown(self):
        self.write("Drawings/c.excalidraw.md", "# Excalidraw Data\n## Element Links\nabc: [[Server]]\n%%\n"
                                               "## Drawing\n```compressed-json\nnot read\n```\n%%\n")
        self.assertIn("Drawings/c.excalidraw.md", self.run_script("find", "Server"))

    def test_an_off_limits_note_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "off-limits"):
            self.run_script("find", f"{OFF}/x")


class Extract(Case):
    def setUp(self):
        super().setUp()
        self.write("Notes/Server.md", "# Server\nThe server sends jobs to the **Queue**.\n")
        self.write("Notes/Extra.md", "Workers take them.\n")

        def build():
            a = draw.rect(0, 0, 200, 80, label="Server")
            a["link"] = "[[Server]]"
            b = draw.rect(400, 0, 200, 80, label="Queue")
            draw.arrow(a, b, "jobs")
            draw.rect(400, 200, 200, 80, label="Scheduler")
        self.drawing("Drawings/d.excalidraw.md", build)

    def test_things_arrows_links_and_notes(self):
        out = self.read("Drawings/d.excalidraw.md")
        self.assertIn("«Server» [E1] -> «Queue» [E2], label «jobs»", out)
        self.assertIn("[[Server]] on «Server» [E1]: -> Notes/Server.md", out)
        self.assertIn("Notes/Server.md (changed", out)
        self.assertNotIn("Notes/Extra.md", out)
        hint = out.split("a hint, not a difference):")[1]
        self.assertEqual(hint.strip(), "Scheduler")

    def test_the_configuration_may_come_before_or_after_the_command(self):
        for argv in (["--config", "c.json", "list", "x"], ["list", "x", "--config", "c.json"]):
            self.assertEqual(check.parser().parse_args(argv).config, "c.json")
        self.assertIsNone(check.parser().parse_args(["list", "x"]).config)

    def test_a_note_named_by_the_user_is_added(self):
        out = self.read("Drawings/d.excalidraw.md", "Extra")
        self.assertRegex(out, r"Notes/Extra\.md \(changed [-0-9]+, \d+ characters, named by the user\)")

    def test_a_drawing_without_links_has_nothing_to_compare(self):
        self.drawing("Drawings/e.excalidraw.md", lambda: draw.rect(0, 0, 100, 50, label="Alone"))
        self.assertIn("nothing to compare unless the user names one", self.read("Drawings/e.excalidraw.md"))

    def test_nothing_is_written(self):
        before = {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}
        self.read("Drawings/d.excalidraw.md")
        self.run_script("list", "Drawings")
        self.run_script("find", "Server")
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.root.rglob("*")}, before)

    def test_one_bad_drawing_does_not_stop_a_folder(self):
        self.write("Drawings/bad.excalidraw.md", "no drawing here\n")
        out = self.run_script("list", "Drawings")
        self.assertIn("cannot be read", out)
        self.assertIn("unreadable: 1", out)

    def test_off_limits_drawings_are_refused(self):
        with self.assertRaises((SystemExit, check.CoreError)):
            self.read(f"{OFF}/x.excalidraw.md")


if __name__ == "__main__":
    unittest.main()
