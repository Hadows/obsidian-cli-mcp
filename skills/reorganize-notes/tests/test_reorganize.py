"""The script of reorganize-notes against a stand-in vault that resolves links by path or by name."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))

import reorganize  # noqa: E402
from obsidian_cli_mcp.core import AppError, BannedError, CoreError  # noqa: E402
from obsidian_cli_mcp.core.paths import PathPolicy  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class StubVault:
    """files: {path: [(group, link)]}. A link is a full path or a name, both without '.md'. A move rewrites the
    links that led to the file, except those of a 'reference' group: the gap of the app."""

    def __init__(self, root, files):
        self.root = os.path.realpath(root)
        self.policy = PathPolicy(self.root, ["Secret"])
        self.notes = {path: list(refs) for path, refs in files.items()}
        self.moved = []
        self.refuse = set()        # sources whose move raises
        self.die = set()           # sources whose move happens, then the app stops answering
        self.protected = set()
        self.lag = 0               # readings that still show the links as before the rewrite
        self._late = None

    def ensure_ready(self):
        pass

    def files(self, folder=None, ext=None):
        return sorted(self.notes)

    def folders(self, folder=None):
        return sorted({"/".join(p.split("/")[:i]) for p in self.notes for i in range(1, len(p.split("/")))})

    def kind(self, path):
        return "file" if path in self.notes else "folder" if path in self.folders() else None

    def check_move(self, source):
        if source in self.protected:
            raise BannedError("A protected note links to what you are moving.")

    def resolve(self, link, notes=None):
        notes = self.notes if notes is None else notes
        link = link.split("#")[0]
        for path in notes:
            if path in (link, link + ".md"):
                return path
        found = sorted((p for p in notes if p.rsplit("/", 1)[-1] in (link, link + ".md")),
                       key=lambda p: (p.count("/"), p))
        return found[0] if found else None

    def link_map(self, paths, names):
        if self.lag and self._late is not None:
            self.lag -= 1
            return self._late
        return self._map(paths, names)

    def _map(self, paths, names):
        rows = []
        for source in sorted(self.notes):
            for group, link in self.notes[source]:
                target = self.resolve(link)
                name = link.split("#")[0].rsplit("/", 1)[-1]
                if source in paths or target in paths or name in names:
                    at = link.find("#")
                    rows.append({"source": source, "group": group, "link": link,
                                 "sub": link[at:] if at >= 0 else "", "target": target})
        return {"links": rows, "stale": []}

    def move(self, source, destination):
        if source in self.refuse:
            raise CoreError(f"The destination already exists: {destination}")
        if self.lag:
            self._late = self._map([source, destination], [destination.rsplit("/", 1)[-1][:-3],
                                                           source.rsplit("/", 1)[-1][:-3]])
        before = {(s, i): self.resolve(link) for s, refs in self.notes.items() for i, (_, link) in enumerate(refs)}
        notes = {(destination if p == source else p): refs for p, refs in self.notes.items()}
        for s, refs in self.notes.items():
            here = destination if s == source else s
            for i, (group, link) in enumerate(refs):
                if before[(s, i)] == source and not group.startswith("reference"):
                    at = link.find("#")
                    sub = link[at:] if at >= 0 else ""
                    notes[here][i] = (group, destination[:-3] + sub)
        self.notes = notes
        self.moved.append((source, destination))
        if source in self.die:
            raise AppError("Obsidian did not answer within 30 seconds.")
        return {"source": source, "destination": destination}

    def mentions(self, pairs):
        return [{"file": p, "path": old} for old, _ in pairs for p, refs in self.notes.items()
                for group, link in refs if group == "text" and link == old]


FILES = {
    "in/Index.md": [("link", "Alpha"), ("link", "in/Beta#Part"), ("embed", "Gamma"), ("link", "Missing")],
    "in/Alpha.md": [("link", "Index")],
    "in/Beta.md": [("property main", "in/Alpha")],
    "in/Gamma.md": [],
}


def plan_of(*pairs):
    return {"moves": [{"from": a, "to": b} for a, b in pairs]}


PLAN = plan_of(("in/Alpha.md", "topics/Alpha.md"), ("in/Beta.md", "topics/Beta.md"),
               ("in/Gamma.md", "topics/Gamma renamed.md"))


class Base(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name) / "vault"
        self.root.mkdir()
        self.state = str(Path(self.folder.name) / "state.json")
        self.clock = Clock()
        self.said = []

    def vault(self, files=None):
        return StubVault(self.root, FILES if files is None else files)

    def plan_file(self, plan):
        file = Path(self.folder.name) / "plan.json"
        file.write_text(json.dumps(plan), encoding="utf-8")
        return str(file)

    def call(self, vault, *argv):
        self.said = []
        return reorganize.main(list(argv), vault=vault, out=self.said.append, clock=self.clock,
                               sleep=self.clock.sleep)

    def run_plan(self, vault, plan=PLAN):
        return self.call(vault, "run", self.plan_file(plan), "--state", self.state, "--approved",
                         reorganize.digest(plan["moves"]))

    def text(self):
        return "\n".join(self.said)

    def read_state(self):
        return json.loads(Path(self.state).read_text(encoding="utf-8"))


class Validation(Base):
    def refused(self, plan, expected, vault=None):
        vault = vault or self.vault()
        self.assertEqual(reorganize.REFUSED, self.call(vault, "check", self.plan_file(plan)), self.text())
        self.assertIn(expected, self.text())
        self.assertEqual([], vault.moved)

    def test_existing_destination_in_any_case(self):
        self.refused(plan_of(("in/Alpha.md", "IN/index.md")), "already exists")
        self.refused(plan_of(("in/Alpha.md", "IN/beta.md"), ("in/Beta.md", "x/Beta.md")), "chains and swaps")

    def test_two_to_the_same_path(self):
        self.refused(plan_of(("in/Alpha.md", "x/N.md"), ("in/Beta.md", "X/n.md")), "same path")

    def test_off_limits_source_and_destination(self):
        self.refused(plan_of(("Secret/a.md", "x/a.md")), "off-limits")
        self.refused(plan_of(("in/Alpha.md", "secret/Alpha.md")), "off-limits")

    def test_missing_source_folder_source_and_other_extension(self):
        self.refused(plan_of(("in/None.md", "x/None.md")), "does not exist")
        self.refused(plan_of(("in", "x")), "is a folder")
        self.refused(plan_of(("in/Alpha.md", "x/Alpha.txt")), "same extension")

    def test_file_in_the_way_of_a_folder(self):
        self.refused(plan_of(("in/Alpha.md", "in/Beta.md/Alpha.md")), "a file stands")

    def test_protected_link_found_before_any_move(self):
        vault = self.vault()
        vault.protected.add("in/Gamma.md")
        self.assertEqual(reorganize.REFUSED, self.run_plan(vault), self.text())
        self.assertEqual([], vault.moved)
        self.assertFalse(Path(self.state).exists())

    def test_every_error_is_listed(self):
        self.refused(plan_of(("in/None.md", "x/None.md"), ("in/Alpha.md", "in/Index.md")), "Move 2")
        self.assertIn("Move 1", self.text())


class Running(Base):
    def test_check_counts_and_prints_the_code_without_moving(self):
        vault = self.vault()
        self.assertEqual(reorganize.OK, self.call(vault, "check", self.plan_file(PLAN)))
        self.assertIn("5 working, 0 broken", self.text())
        self.assertIn(reorganize.digest(PLAN["moves"]), self.text())
        self.assertEqual([], vault.moved)

    def test_a_broken_link_that_names_a_moved_file_is_counted(self):
        files = {**FILES, "in/Other.md": [("link", "nowhere/Alpha")]}
        vault = self.vault(files)
        vault.resolve = lambda link, notes=None: None if "nowhere" in link else StubVault.resolve(vault, link, notes)
        self.call(vault, "check", self.plan_file(PLAN))
        self.assertIn("1 broken", self.text())
        self.assertIn("already broken: in/Other.md", self.text())

    def test_success(self):
        vault = self.vault()
        self.assertEqual(reorganize.OK, self.run_plan(vault), self.text())
        self.assertEqual(3, len(vault.moved))
        self.assertIn("After:  5 working, 0 broken", self.text())
        self.assertIn("source folder in: 1 files stay in it", self.text())
        self.assertEqual("done", self.read_state()["status"])
        report = Path(self.state + ".report.md").read_text(encoding="utf-8")
        self.assertIn("in/Gamma.md | topics/Gamma renamed.md | moved", report)

    def test_waits_for_the_links_to_be_rewritten(self):
        vault = self.vault({"in/Index.md": [("link", "in/Alpha")], "in/Alpha.md": []})
        vault.lag = 4
        plan = plan_of(("in/Alpha.md", "t/Alpha.md"))
        self.assertEqual(reorganize.OK, self.run_plan(vault, plan), self.text())

    def test_another_destination_needs_a_new_yes(self):
        vault = self.vault()
        code = reorganize.digest(PLAN["moves"])
        other = plan_of(("in/Alpha.md", "elsewhere/Alpha.md"))
        self.assertEqual(reorganize.REFUSED, self.call(vault, "run", self.plan_file(other), "--state", self.state,
                                                       "--approved", code))
        self.assertIn("new yes", self.text())
        self.assertEqual([], vault.moved)

    def test_state_among_the_notes_is_refused(self):
        vault = self.vault()
        self.state = str(self.root / "notes" / "state.json")
        self.assertEqual(reorganize.REFUSED, self.run_plan(vault))
        self.assertEqual([], vault.moved)
        self.state = str(self.root / ".work" / "state.json")
        self.assertEqual(reorganize.OK, self.run_plan(vault), self.text())

    def test_a_second_run_does_not_overwrite_the_state(self):
        self.run_plan(self.vault())
        self.assertEqual(reorganize.REFUSED, self.run_plan(self.vault()))


BREAKING = {**FILES, "in/Refs.md": [("reference one", "in/Beta")]}


class Unread(Base):
    def test_a_note_the_app_stops_indexing_is_told(self):
        vault = self.vault({"in/Index.md": [("link", "in/Alpha")], "in/Alpha.md": []})
        read = vault.link_map
        vault.link_map = lambda paths, names: {**read(paths, names),
                                               "stale": ["in/Index.md"] if vault.moved else []}
        plan = plan_of(("in/Alpha.md", "t/Alpha.md"))
        self.assertEqual(reorganize.STOPPED, self.run_plan(vault, plan), self.text())
        self.assertIn("NOT COUNTED  in/Index.md", self.text())


class Stopping(Base):
    def test_stops_at_the_first_broken_link(self):
        vault = self.vault(BREAKING)
        self.assertEqual(reorganize.STOPPED, self.run_plan(vault), self.text())
        self.assertEqual(2, len(vault.moved))
        self.assertIn("STOPPED after 2 of 3 moves", self.text())
        self.assertIn("BROKEN  in/Refs.md", self.text())
        self.assertEqual("stopped", self.read_state()["status"])

    def test_check_warns_of_it_before(self):
        self.call(self.vault(BREAKING), "check", self.plan_file(PLAN))
        self.assertIn("MAY BREAK", self.text())

    def test_resume_without_accept_stops_again(self):
        vault = self.vault(BREAKING)
        self.run_plan(vault)
        self.assertEqual(reorganize.STOPPED, self.call(vault, "resume", "--state", self.state))
        self.assertEqual(2, len(vault.moved))

    def test_resume_accepting(self):
        vault = self.vault(BREAKING)
        self.run_plan(vault)
        self.assertEqual(reorganize.OK, self.call(vault, "resume", "--state", self.state, "--accept"), self.text())
        self.assertEqual(3, len(vault.moved))

    def test_back_returns_to_the_count_of_the_beginning_in_reverse_order(self):
        vault = self.vault(BREAKING)
        self.run_plan(vault)
        self.assertEqual(reorganize.OK, self.call(vault, "back", "--state", self.state), self.text())
        self.assertEqual([("topics/Beta.md", "in/Beta.md"), ("topics/Alpha.md", "in/Alpha.md")], vault.moved[2:])
        self.assertIn("At the beginning: 6 working, 0 broken", self.text())
        self.assertIn("Now:              6 working, 0 broken", self.text())
        self.assertEqual(sorted(BREAKING), vault.files())
        self.assertEqual("back", self.read_state()["status"])
        self.assertEqual(reorganize.REFUSED, self.call(vault, "resume", "--state", self.state))

    def test_a_link_that_now_leads_to_another_note_of_the_same_name(self):
        # The reference stays written by name, and another note of that name is nearer to the root.
        vault = self.vault({"a/x/Same.md": [], "b/y/z/Same.md": [], "a/Note.md": [("reference r", "Same")]})
        plan = plan_of(("a/x/Same.md", "c/d/e/f/Same.md"))
        self.assertEqual(reorganize.STOPPED, self.run_plan(vault, plan), self.text())
        self.assertIn("OTHER NOTE  a/Note.md", self.text())

    def test_a_broken_link_that_comes_alive(self):
        files = {"in/Index.md": [("link", "Wanted")], "in/Draft.md": []}
        vault = self.vault(files)
        plan = plan_of(("in/Draft.md", "in/Wanted.md"))
        self.assertEqual(reorganize.STOPPED, self.run_plan(vault, plan), self.text())
        self.assertIn("WAS BROKEN", self.text())

    def test_a_note_edited_meanwhile(self):
        vault = self.vault(BREAKING)
        self.run_plan(vault)
        vault.notes["in/Index.md"].append(("link", "Gamma"))
        self.assertEqual(reorganize.STOPPED, self.call(vault, "back", "--state", self.state))
        self.assertIn("CHANGED  in/Index.md", self.text())
        self.assertIn("NOT as at the beginning", self.text())

    def test_a_refused_move_stops_and_resume_retries_it(self):
        vault = self.vault()
        vault.refuse.add("in/Beta.md")
        self.assertEqual(reorganize.STOPPED, self.run_plan(vault), self.text())
        self.assertIn("MOVE REFUSED", self.text())
        self.assertEqual([0], self.read_state()["done"])
        vault.refuse.clear()
        self.assertEqual(reorganize.OK, self.call(vault, "resume", "--state", self.state), self.text())
        self.assertEqual(3, len(vault.moved))

    def test_interrupted_during_a_move(self):
        vault = self.vault()
        vault.die.add("in/Beta.md")
        self.assertEqual(reorganize.NO_APP, self.run_plan(vault))
        self.assertEqual([1, "forward"], self.read_state()["doing"])
        vault.die.clear()
        self.assertEqual(reorganize.OK, self.call(vault, "resume", "--state", self.state), self.text())
        self.assertEqual(3, len(vault.moved))

    def test_interrupted_then_back(self):
        vault = self.vault()
        vault.die.add("in/Beta.md")
        self.run_plan(vault)
        vault.die.clear()
        self.assertEqual(reorganize.OK, self.call(vault, "back", "--state", self.state), self.text())
        self.assertEqual(sorted(FILES), vault.files())


if __name__ == "__main__":
    unittest.main()
