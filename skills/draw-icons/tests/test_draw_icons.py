"""Offline tests of the drawing functions for icons and of the library commands, over the fake app of the server tests."""
import io
import json
import os
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE.parents[2] / "server" / "tests"))

from fake import OFF, make_vault  # noqa: E402

import draw_icons  # noqa: E402

draw = draw_icons.draw

SCENE = """from excalidraw import *
for name, rich in (("lamp", False), ("lamp-rich", True)):
    p = new_icon(name, 500, 300, rich=rich, sw=4, rough=1)
    p.wash([(10, 10), (70, 10), (70, 70), (10, 70)], "@blue")
    p.rect(8, 8, 64, 64, 3, stroke="@ink")
    p.curve([(10, 40), (40, 20), (70, 40)], stroke="@blue.line")
"""


def library(count=2, indent="\t", **more):
    items = [{"status": "published", "elements": [{"id": f"e{i}", "x": 1e-7, "text": "è «»", "seed": 1.5}],
              "id": f"item{i}", "created": i, "name": f"Old {i}"} for i in range(count)]
    data = {"type": "excalidrawlib", "version": 2, "source": "x", "libraryItems": items, **more}
    return json.dumps(data, ensure_ascii=False, indent=indent)


CATALOGUE = """# Icons

## Things

| name | use | min | flags | id |
|---|---|---|---|---|
| `old` | an old one | 40 |  | `item0` |

Words after the table.
"""


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(os.path.realpath(folder.name))
        (self.root / ".data").mkdir()
        self.lib, self.cat = self.root / ".data/own.excalidrawlib", self.root / ".data/icons.md"
        self.kept = self.root / ".data/backups"
        self.scene = self.root / ".data/scene.py"
        self.scene.write_text(SCENE, encoding="utf-8")

    def open(self, settings=None, own=None):
        skills = {"excalidraw": settings or {}, **({"draw-icons": own} if own else {})}
        vault, self.fake = make_vault(str(self.root), {}, skills=skills)
        draw.setup(found=vault)
        draw.reset()
        draw._collecting = False

    def with_library(self, text=None, catalogue=CATALOGUE):
        self.lib.write_bytes((library() if text is None else text).encode("utf-8"))
        found = {"icon_library": str(self.lib)}
        if catalogue is not None:
            self.cat.write_bytes(catalogue.encode("utf-8"))
            found["icons"] = str(self.cat)
        self.open(found)

    def save(self, *names, **more):
        options = [v for k, x in more.items() for v in (f"--{k}", str(x))]
        args = draw_icons.parser().parse_args(["save", str(self.scene), *names, "--use", "a light", "--backups",
                                               str(self.kept), *options])
        out = io.StringIO()
        with redirect_stdout(out):
            draw_icons.save(args)
        return out.getvalue()


class Drawing(Case):
    def test_an_icon_follows_its_size_and_is_one_box_for_the_report(self):
        self.open()
        for size, rich, width in ((None, False, 4), (None, True, 4), (40, False, 2), (120, True, 2)):
            draw.reset()
            p = draw.new_icon("x", 100, 50, size, rich, sw=4)
            e = p.rect(8, 8, 64, 64, stroke="@ink")
            side = size or (240 if rich else 80)
            self.assertEqual((p.box.w, e["x"], e["width"], e["strokeWidth"]),
                             (side, 100 + side / 10, side * .8, width))
            self.assertEqual({tuple(i["groupIds"]) for i in draw.elements}, {tuple(p.box["groupIds"])})
            draw.line([(0, 70), (400, 70)])
            self.assertEqual(sum("crosses icon 'x'" in r for r in draw.check(draw.elements)), 1)

    def test_the_seeds_repeat_and_reach_the_drawing_only_for_a_rough_stroke(self):
        self.open()
        seeds = []
        for _ in range(2):
            draw.reset()
            p = draw.new_icon("x", 0, 0, rough=1)
            rough, plain = p.line((0, 0), (9, 9)), p.polygon([(0, 0), (9, 0), (9, 9)], fill="@ink", rough=0)
            seeds.append((rough["seed"], plain["seed"]))
        self.assertEqual(seeds[0], seeds[1])
        have = [dict(e, seed=1) for e in draw.elements]
        ids = {e["id"]: e["id"] for e in have}
        self.assertEqual([(e["id"], f) for e, f, _, _ in draw.differences(draw.elements, have, ids)],
                         [(e["id"], "seed") for e in draw.elements if e["roughness"]])

    def test_shapes(self):
        self.open()
        half = [(40, 70, 1), (60, 40), (40, 10, 1)]
        self.assertEqual(draw.mirror(half), [*half, (20, 40)])
        (x, y, corner), = draw.turned([(50, 40, 1)], (40, 40), 90)
        self.assertEqual((round(x, 6), round(y, 6), corner), (40, 50, 1))
        right = draw.arc(40, 40, 10, 0, 180)
        self.assertTrue(all(x >= 40 - 1e-9 for x, _ in right))
        self.assertEqual([round(v, 6) for v in (*right[0], *right[-1])], [40, 30, 40, 50])
        ring = draw.arc(0, 0, 10)
        self.assertGreater(draw.math.dist(ring[0], ring[-1]), .5)  # no point is written twice

        p = draw.new_icon("x", 0, 0)
        pill = p.rect(10, 10, 60, 8, 4, fill="@blue.full")
        self.assertEqual(pill["type"], "line")
        for px, py in pill["points"]:  # the ends are half circles
            self.assertTrue(-1e-6 <= pill["x"] + px - 10 <= 60 + 1e-6)
        self.assertGreater(min(pill["y"] + q[1] for q in pill["points"] if pill["x"] + q[0] < 10.5), 11)
        straight = p.polygon([(0, 0), (5, 0), (10, 0), (10, 10)], 2, fill="@ink")  # a point on a side is no corner
        self.assertTrue(all(abs(c) < 100 for q in straight["points"] for c in q))
        fill, *lines = p.curve(draw.mirror(half), fill="@blue.full", stroke="@ink", closed=True)
        self.assertEqual((fill["strokeColor"], fill["points"][0]), ("transparent", fill["points"][-1]))
        self.assertEqual(len(lines), 2)  # one from each corner to the next
        whole = [(10, 10), (30, 10), (30, 30), (10, 30)]
        for part in (p.polygon(whole, 4, fill="@ink", right_of=20), p.rect(10, 10, 20, 20, fill="@ink", right_of=20),
                     p.ellipse(20, 20, 10, fill="@ink", right_of=20), *p.curve(whole, "@ink", closed=True, right_of=20)):
            xs = [part["x"] + q[0] for q in part["points"]]
            self.assertAlmostEqual(min(xs), 20)
            self.assertGreaterEqual(max(xs), 30 - 1e-6)
        ribbon = draw.band([(10, 40), (40, 40), (70, 40)], 6)
        self.assertEqual({round(y, 6) for _, y in ribbon}, {37, 43})
        self.assertEqual({round(y, 6) for _, y in draw.band([(10, 40), (70, 40)], 3, 1.5)}, {40, 43})
        self.assertEqual(p.rect(0, 0, 9, 9, fill="@ink", sw=0)["strokeWidth"], 1)
        self.assertEqual(draw.errors, [])
        p.polygon([(0, 0), (1, 1), (2, 0)], [1, 2])
        self.assertIn("2 radii for 3 points", draw.errors[0])

    def test_the_tones_follow_the_theme(self):
        light = lambda c: sum(int(draw.COLORS[draw.named(c)][i:i + 2], 16) for i in (1, 3, 5))
        for theme, sign in (("light", 1), ("dark", -1)):  # a dark drawing shows the stored lightness reversed
            self.open({"theme": theme})
            for names in (("@blue.deep", "@blue.shade", "@blue.lit", "@blue.shine"), ("black", "grey", "white")):
                seen = [sign * light(n) for n in names]
                self.assertEqual(seen, sorted(seen), (theme, names))

    def test_default_names_hold_with_the_names_of_a_vault(self):
        own = self.root / ".data/palette.json"
        own.write_text(json.dumps({"roles": {"colors": {"blue": "azure"}, "shades": {"line": "edge"},
                                             "neutral": {"ink": "coal"}}}), encoding="utf-8")
        self.open({"palette": str(own), "theme": "dark"})
        self.assertEqual([draw.named(n) for n in ("@blue.line", "@blue.lit", "azure.lit", "@blue", "@ink", "white",
                                                  "azure.full", "blue")],
                         ["azure.edge", "azure.edge", "azure.edge", "azure", "coal", "coal", "azure.full", "blue"])
        draw.color("@teal.lit")
        self.assertIn("outside the palette", draw.errors[0])

    def test_the_measures(self):
        self.open()
        p = draw.new_icon("x", 200, 0, rich=True)
        p.rect(8, 8, 64, 64, stroke="@ink")
        self.assertEqual(draw_icons.remarks(draw.elements)[1], [])
        p.rect(0, 30, 20, 20, stroke="@ink")
        self.assertEqual([f.split(":")[0] for f in draw_icons.remarks(draw.elements)[1]], ["it enters the margin"])


class Saving(Case):
    def test_the_items_go_at_the_end_and_nothing_else_changes(self):
        for name, text in (("tabs", library()), ("spaces", library(indent=2)), ("one line", library(indent=None)),
                           ("windows lines", library().replace("\n", "\r\n")), ("empty", library(0)),
                           ("a key after", library(more={"libraryItems": []})), ("final line", library() + "\n")):
            with self.subTest(file=name):
                self.with_library(text)
                said = self.save("lamp", "lamp-rich")
                after = self.lib.read_bytes().decode("utf-8")
                old, new = json.loads(text), json.loads(after)
                count = len(old["libraryItems"])
                self.assertEqual(new["libraryItems"][:count], old["libraryItems"])
                self.assertEqual({**new, "libraryItems": 0}, {**old, "libraryItems": 0})
                self.assertEqual([i["name"] for i in new["libraryItems"][count:]], ["lamp", "lamp-rich"])
                if count:
                    end = text.rindex("}", 0, text.index("]", text.rindex("Old 1"))) + 1
                    self.assertTrue(after.startswith(text[:end]) and after.endswith(text[end:]))
                self.assertEqual("\r\n" in after, "\r\n" in text)
                self.assertIn(f"({count} items, now {count + 2})", said)

    def test_a_backup_comes_first_and_is_not_a_library_for_the_plugin(self):
        self.with_library()
        before, listed = self.lib.read_bytes(), self.cat.read_bytes()
        self.save("lamp")
        copies = list(self.kept.iterdir())
        self.assertEqual(sorted(c.read_bytes() for c in copies), sorted([before, listed]))
        self.assertTrue(all(c.suffix == ".bak" for c in copies))
        self.assertEqual({p.name for p in self.lib.parent.iterdir()},
                         {"own.excalidrawlib", "icons.md", "backups", "scene.py"})  # nothing left behind

    def test_the_catalogue_gets_its_rows(self):
        self.with_library()
        self.save("lamp", "lamp-rich")
        listed = self.cat.read_text(encoding="utf-8")
        self.assertTrue(listed.startswith(CATALOGUE))
        self.assertIn("## Drawn icons\n\n| name | use | min | flags | id |", listed)
        ids = [i["id"] for i in json.loads(self.lib.read_text(encoding="utf-8"))["libraryItems"]][2:]
        self.assertIn(f"| `lamp` | a light | 40 | drawn | `{ids[0]}` |\n"
                      f"| `lamp-rich` | a light | 120 | drawn | `{ids[1]}` |\n", listed)
        self.with_library()
        self.save("lamp", section="things", min=24)
        self.assertRegex(self.cat.read_text(encoding="utf-8"), r"`item0` \|\n\| `lamp` \| a light \| 24 .*\n\nWords")

    def test_without_a_catalogue_or_without_a_library(self):
        self.with_library(catalogue=None)
        self.assertIn("none configured", self.save("lamp"))
        self.open()
        with self.assertRaisesRegex(SystemExit, "no icon library is configured"):
            self.save("lamp")

    def test_what_is_refused_changes_nothing(self):
        self.with_library(library().replace("Old 1", "LAMP"))
        cases = [("already taken", ["lamp"], {}), ("draws no icon", ["torch"], {}), ("without", ["lamp-rich"], {"section": "a|b"})]
        for wrong, names, more in cases:
            with self.subTest(wrong=wrong):
                before = self.lib.read_bytes(), self.cat.read_bytes()
                with self.assertRaisesRegex(SystemExit, wrong):
                    self.save(*names, **more)
                self.assertEqual((self.lib.read_bytes(), self.cat.read_bytes()), before)
        for text in ("{", library(version=1), library(libraryItems={})):
            self.with_library(text)
            with self.assertRaisesRegex(SystemExit, "cannot be read"):
                self.save("lamp")
            self.assertEqual(self.lib.read_bytes().decode("utf-8"), text)
        self.with_library(catalogue=CATALOGUE.replace("`old`", "`lamp`"))
        with self.assertRaisesRegex(SystemExit, "already taken"):
            self.save("lamp")

    def test_a_file_changed_meanwhile_is_not_overwritten(self):
        self.with_library()
        real = draw_icons.backup

        def slow(path, data, folder):
            copy = real(path, data, folder)
            if path == self.lib:
                path.write_bytes(data + b"\n")
            return copy

        draw_icons.backup = slow
        self.addCleanup(setattr, draw_icons, "backup", real)
        before = self.lib.read_bytes()
        with self.assertRaisesRegex(SystemExit, "changed by someone else"):
            self.save("lamp")
        self.assertEqual(self.lib.read_bytes(), before + b"\n")

    def test_the_library_goes_back_when_the_catalogue_fails(self):
        self.with_library()
        before, real = self.lib.read_bytes(), draw_icons.with_rows

        def broken(*_):
            raise OSError("full")

        draw_icons.with_rows = broken
        self.addCleanup(setattr, draw_icons, "with_rows", real)
        with self.assertRaises(OSError):
            self.save("lamp")
        self.assertEqual(self.lib.read_bytes(), before)

    def test_off_limits(self):
        folder = self.root / OFF
        folder.mkdir(parents=True)
        (folder / "own.excalidrawlib").write_text(library(), encoding="utf-8")
        self.open({"icon_library": str(folder / "own.excalidrawlib")})
        with self.assertRaisesRegex(SystemExit, "off-limits"):
            self.save("lamp")

    def test_a_saved_icon_comes_back_as_it_was_drawn(self):
        self.with_library()
        self.save("lamp")
        self.open({"icon_library": str(self.lib), "icons": str(self.cat)})
        icons = draw_icons.drawn(self.scene)["lamp"]
        want = [dict(e) for e in icons]
        draw.reset()
        draw.icon("lamp", 500, 300, 80)
        self.assertEqual(draw.errors, [])
        have = draw.elements[1:]  # the first is the frame that icon() adds
        same = ("type", "strokeColor", "backgroundColor", "fillStyle", "roughness", "seed", "strokeWidth", "roundness")
        self.assertEqual([[e.get(f) for f in same] for e in have], [[e.get(f) for f in same] for e in want])
        for a, b in zip(want, have):
            self.assertAlmostEqual(a["x"], b["x"], places=3)
            self.assertAlmostEqual(a["width"], b["width"], places=3)
        draw.icon("lamp", 0, 0, 40)
        self.assertEqual({e["strokeWidth"] for e in draw.elements[-2:]}, {2})
        draw.icon("lamp", 0, 0, 40, "blue")
        self.assertIn("keeps the colours", draw.errors[0])

    def test_only_the_last_backups_are_kept(self):
        self.kept.mkdir()
        other = self.kept / "another.md.20200101-000000-000000.bak"
        other.write_text("x")
        for i in range(12):
            draw_icons.backup(self.lib, b"%d" % i, self.kept)
        self.assertEqual(len(list(self.kept.glob("own*"))), draw_icons.KEPT)
        self.assertTrue(other.exists())


class Panel(Case):
    def test_it_says_whether_the_plugin_shows_the_library(self):
        self.with_library()
        folder = self.root / ".obsidian/plugins/obsidian-excalidraw-plugin"
        self.assertIn("unknown", draw_icons.panel(self.lib))
        folder.mkdir(parents=True)
        for data, start in (({"libraryStorageMode": "vault", "libraryFolderPath": ".data"}, "shown"),
                            ({"libraryStorageMode": "vault", "libraryFolderPath": "Other"}, "not shown"),
                            ({"libraryStorageMode": "data-json"}, "not shown"), ({}, "not shown")):
            (folder / "data.json").write_text(json.dumps(data), encoding="utf-8")
            self.assertTrue(draw_icons.panel(self.lib).startswith(start), data)


class Settings(Case):
    def test_its_own_settings(self):
        self.open()
        self.assertEqual(draw_icons.settings(), {"save_to_library": "when_asked"})
        self.open(own={"save_to_library": "always"})
        self.assertEqual(draw_icons.settings()["save_to_library"], "always")
        for own in ({"save_to_library": True}, {"save": "always"}):
            self.open(own=own)
            with self.assertRaises(SystemExit):
                draw_icons.settings()

    def test_the_example_draws(self):
        self.open({"theme": "dark"})
        icons = draw_icons.drawn(HERE.parent / "examples" / "potion.py")
        self.assertEqual(len(icons), 6)
        for name, parts in icons.items():
            self.assertEqual(draw_icons.remarks(parts)[1], [], name)


if __name__ == "__main__":
    random.seed()
    unittest.main()
