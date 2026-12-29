"""The JavaScript templates, run with Node.js against a stub of the app. Skipped without Node."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fake import make_vault  # noqa: E402

from obsidian_cli_mcp.core import js  # noqa: E402
from obsidian_cli_mcp.core import paths as paths_module  # noqa: E402

STUB = r"""
const files = %s;
const links = %s;
const wrap = p => ({path: p, extension: "md"});
globalThis.app = {
  vault: {
    adapter: {getBasePath: () => "C:\\Vault", exists: async p => p in files},
    getAbstractFileByPath: p => p in files ? wrap(p) : null,
    getMarkdownFiles: () => Object.keys(files).map(wrap),
    getConfig: k => k === "alwaysUpdateLinks" ? true : undefined,
    process: async (f, fn) => { const next = fn(files[f.path]); files[f.path] = next; return next; },
    read: async f => files[f.path],
  },
  metadataCache: {resolvedLinks: links, getFileCache: () => ({}), getFirstLinkpathDest: () => null},
};
(async () => { const out = await eval(%s); process.stdout.write(JSON.stringify([JSON.parse(out), files])); })();
"""


@unittest.skipUnless(shutil.which("node"), "Node.js not available")
class Templates(unittest.TestCase):
    def run_template(self, name, args, files, links=None):
        args = {"base": "c:/vault", "off": ["secret"], "visible": [], **args}
        script = STUB % (json.dumps(files), json.dumps(links or {}), json.dumps(js.build(name, args)))
        with tempfile.TemporaryDirectory() as folder:
            file = os.path.join(folder, "t.js")
            with open(file, "w", encoding="utf-8") as stream:
                stream.write(script)
            done = subprocess.run(["node", file], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return json.loads(done.stdout.decode("utf-8"))

    def edit(self, text, old, new):
        answer, files = self.run_template("edit", {"path": "a.md", "old": old, "new": new}, {"a.md": text})
        return answer, files["a.md"]

    def test_edit_once(self):
        answer, text = self.edit("x one y", "one", "$& $1 \\n")
        self.assertTrue(answer["ok"])
        self.assertEqual(text, "x $& $1 \\n y")

    def test_edit_missing_or_repeated_writes_nothing(self):
        for old, code in (("zzz", "edit_missing"), ("a", "edit_repeated")):
            answer, text = self.edit("a a", old, "b")
            self.assertEqual((answer["ok"], answer["code"], text), (False, code, "a a"))

    def test_edit_on_a_crlf_note(self):
        answer, text = self.edit("uno\r\ndue\r\ntre\r\n", "uno\ndue", "1\n2")
        self.assertTrue(answer["ok"])
        self.assertEqual(text, "1\r\n2\r\ntre\r\n")

    def test_prepend_after_the_properties(self):
        for before, expected in (("---\nk: v\n---\nbody", "---\nk: v\n---\nNEW\nbody"),
                                 ("---\n---\nbody", "---\n---\nNEW\nbody"),
                                 ("body --- x", "NEW\nbody --- x")):
            _, files = self.run_template("write", {"path": "a.md", "content": "NEW", "mode": "prepend",
                                                   "inline": False}, {"a.md": before})
            self.assertEqual(files["a.md"], expected)

    def test_move_is_refused_when_a_protected_note_links_to_it(self):
        files = {"a.md": "", "Secret/s.md": ""}
        answer, _ = self.run_template("move_check", {"path": "a.md"}, files, {"Secret/s.md": {"a.md": 1}})
        self.assertEqual(answer["code"], "protected_link")
        self.assertNotIn("s.md", answer["error"])
        answer, _ = self.run_template("move_check", {"path": "a.md"}, files, {"other.md": {"a.md": 1}})
        self.assertEqual(answer["data"], {"folder": False, "files": 1})

    def test_close_tabs_saves_and_keeps_the_users_ones(self):
        code = js.build("close_tabs", {"base": "c:/vault", "off": [], "visible": [], "path": "d.md", "keep": ["a"]})
        stub = r"""
        const seen = [];
        const leaf = (id, loaded) => ({id, view: loaded ? {file: {path: "d.md"}, forceSave: async () => seen.push("save " + id)} : {},
          getViewState: () => ({state: {file: "d.md"}}), detach: () => seen.push("close " + id)});
        globalThis.app = {vault: {adapter: {getBasePath: () => "C:\\Vault"}},
          workspace: {getLeavesOfType: () => [leaf("a", true), leaf("b", true), leaf("c", false)]}};
        (async () => { const out = await eval(%s); process.stdout.write(JSON.stringify([JSON.parse(out), seen])); })();
        """ % json.dumps(code)
        done = subprocess.run(["node", "-e", stub], capture_output=True, stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        answer, seen = json.loads(done.stdout.decode("utf-8"))
        self.assertEqual(answer["data"], 2)
        self.assertEqual(seen, ["save b", "close b", "close c"])

    def test_trash_follows_the_setting_and_tells_where_the_file_went(self):
        stub = r"""
        const seen = [];
        globalThis.app = {vault: {adapter: {getBasePath: () => "C:\\Vault",
            trashSystem: async p => { seen.push("system " + p); return %s; },
            trashLocal: async p => { seen.push("local " + p); }},
          getConfig: () => %s, getAbstractFileByPath: p => ({path: p})}};
        (async () => { const out = await eval(%s); process.stdout.write(JSON.stringify([JSON.parse(out), seen])); })();
        """
        code = json.dumps(js.build("trash", {"base": "c:/vault", "off": [], "visible": [], "path": "a.md"}))
        for setting, bin_works, where, calls in (
                ("local", True, "local", ["local a.md"]),
                ("system", True, "system", ["system a.md"]),
                ("system", False, "local", ["system a.md", "local a.md"]),
                ("none", True, "local", ["local a.md"]),           # permanent deletion is never followed
                (None, True, "system", ["system a.md"])):          # not set: the app's default
            with self.subTest(setting=setting, bin_works=bin_works):
                answer, seen = node_json(stub % (json.dumps(bin_works), json.dumps(setting), code))
                self.assertEqual((answer["data"], seen), (where, calls))

    def test_another_vault_writes_nothing(self):
        answer, files = self.run_template("write", {"base": "c:/other", "path": "b.md", "content": "x",
                                                    "mode": "create", "inline": False}, {})
        self.assertEqual((answer["code"], files), ("wrong_vault", {}))


LINKS_STUB = r"""
const data = %s;
const file = p => ({path: p, extension: p.split(".").pop(), stat: {mtime: 1, size: 1}});
const resolve = name => Object.keys(data.files).find(p => p === name || p === name + ".md" ||
  p.endsWith("/" + name) || p.endsWith("/" + name + ".md"));
globalThis.app = {
  vault: {adapter: {getBasePath: () => "C:\\Vault"}, getFiles: () => Object.keys(data.files).map(file),
    getAbstractFileByPath: p => p in data.files ? file(p) : null, cachedRead: async f => data.files[f.path]},
  metadataCache: {getFileCache: f => data.cache[f.path] || null, fileCache: data.seen,
    getFirstLinkpathDest: name => { const p = resolve(name); return p ? file(p) : null; }},
};
(async () => process.stdout.write(await eval(%s)))();
"""


@unittest.skipUnless(shutil.which("node"), "Node.js not available")
class LinkTemplates(unittest.TestCase):
    def run_template(self, name, args, files, cache=None, seen=None):
        args = {"base": "c:/vault", "off": ["Secret"], "visible": ["In"], **args}
        data = {"files": files, "cache": cache or {}, "seen": seen or {}}
        answer = node_json(LINKS_STUB % (json.dumps(data), json.dumps(js.build(name, args))))
        self.assertTrue(answer["ok"], answer)
        return answer["data"]

    def test_link_map(self):
        files = {"In/a.md": "", "In/b.md": "", "In/other.md": "", "Out/x.md": "", "Secret/s.md": "",
                 "In/m.canvas": json.dumps({"nodes": [
                     {"id": "1", "type": "file", "file": "In/a.md", "subpath": "#h"},
                     {"id": "2", "type": "text", "text": "[[b|B]] [m](In/a.md) [w](https://e.x/a)"}]})}
        cache = {
            "In/a.md": {"links": [{"link": "#here"}, {"link": "other"}],
                        "referenceLinks": [{"id": "r", "link": "In/b%20.md"}, {"id": "u", "link": "https://e.x"}]},
            "In/b.md": {"links": [{"link": "other"}], "embeds": [{"link": "a#^k"}],
                        "frontmatterLinks": [{"key": "up", "link": "gone/a"}]},
            "Out/x.md": {"links": [{"link": "a"}]},
            "Secret/s.md": {"links": [{"link": "a"}]},
            # Broken, and naming a moved file only once decoded.
            "In/other.md": {"referenceLinks": [{"id": "b", "link": "gone/%61.md"}]},
        }
        found = self.run_template("link_map", {"paths": ["In/a.md"], "names": ["a.md", "a"]}, files, cache,
                                  seen={"In/b.md": {"mtime": 0, "size": 1}})
        rows = {(r["source"].split()[0], r["group"], r["link"], r["sub"], r["target"]) for r in found["links"]}
        self.assertEqual(rows, {
            ("In/a.md", "link", "other", "", "In/other.md"),
            ("In/a.md", "reference r", "In/b%20.md", "", None),
            ("In/b.md", "embed", "a#^k", "#^k", "In/a.md"),
            ("In/b.md", "property up", "gone/a", "", None),
            ("In/m.canvas", "canvas file 1", "In/a.md", "#h", "In/a.md"),
            ("In/m.canvas", "canvas text 2", "In/a.md", "", "In/a.md"),
            ("(not", "link", None, "", "In/a.md"),
            ("In/other.md", "reference b", "gone/%61.md", "", None),
        })
        hidden = next(r for r in found["links"] if r["link"] is None)
        self.assertNotIn("x.md", hidden["source"])
        # A note with no cache, or with an old one, is told as not indexed.
        self.assertIn("In/b.md", found["stale"])
        self.assertNotIn("In/other.md", found["stale"])
        self.assertNotIn("Secret/s.md", found["stale"])

    def test_mentions_of_old_paths(self):
        files = {"In/a.md": "see old/n.md", "In/b.md": "obsidian://open?file=old%2Fn", "In/c.md": "`old/n`",
                 "In/d.md": "new home: moved/old/n.md", "In/e.png": "old/n.md", "Out/x.md": "old/n.md",
                 "Secret/s.md": "old/n.md"}
        found = self.run_template("mentions", {"pairs": [{"old": "old/n.md", "new": "moved/old/n.md"}],
                                               "extensions": [".md"]}, files)
        self.assertEqual([r["file"] for r in found], ["In/a.md", "In/b.md", "In/c.md"])

    def test_real_links_are_not_mentions(self):
        link = "[[In/old]]"
        files = {"In/a.md": "x " + link + " y", "In/b.md": "---\nup: \"[[In/old]]\"\n---\n",
                 "In/m.canvas": json.dumps({"nodes": [{"type": "file", "file": "In/old.md"},
                                                      {"type": "text", "text": link}]}),
                 "In/n.canvas": json.dumps({"nodes": [{"type": "text", "text": "see In/old.md"}]})}
        cache = {"In/a.md": {"links": [{"link": "In/old", "position": {"start": {"offset": 2},
                                                                      "end": {"offset": 2 + len(link)}}}]},
                 "In/b.md": {"frontmatterLinks": [{"key": "up", "link": "In/old", "original": link}]}}
        found = self.run_template("mentions", {"pairs": [{"old": "In/old.md", "new": "In/new.md"}],
                                               "extensions": [".md", ".canvas"]}, files, cache)
        self.assertEqual([r["file"] for r in found], ["In/n.canvas"])


def node_json(script):
    with tempfile.TemporaryDirectory() as folder:
        file = os.path.join(folder, "t.js")
        with open(file, "w", encoding="utf-8") as stream:
            stream.write(script)
        done = subprocess.run(["node", file], capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    if done.returncode:
        raise AssertionError(done.stderr.decode())
    return json.loads(done.stdout.decode("utf-8"))


def nfd(text):
    return unicodedata.normalize("NFD", text)


@unittest.skipUnless(shutil.which("node"), "Node.js not available")
class SameComparison(unittest.TestCase):
    """Python refuses before the call, the templates filter inside the app: both must judge a path alike."""

    def judge(self, paths, **settings):
        """(off, shown) of every path, as Python says and as the app says with what the Vault sends it."""
        with tempfile.TemporaryDirectory() as root:
            vault, fake = make_vault(root, **settings)
            vault.unresolved()
            code = next(a for a in fake.calls[-1] if a.startswith("code="))[len("code="):]
        sent = json.loads(code[code.rindex("} })(") + len("} })("):-1])
        with patch.dict(js.TEMPLATES, {"probe": "return A.paths.map(p => [off(p), shown(p)]);"}):
            probe = js.build("probe", {**sent, "paths": paths})
        answer = node_json("globalThis.app = {vault: {adapter: {getBasePath: () => %s}}};\n"
                           "(async () => process.stdout.write(await eval(%s)))();\n"
                           % (json.dumps(vault.root), json.dumps(probe)))
        self.assertTrue(answer["ok"], answer)
        here = [[vault.policy.is_off(p), vault.policy.shown(p)] for p in paths]
        return here, answer["data"]

    def test_off_limits_in_any_case_of_any_letter(self):
        for name, others in (("Straße", ["Straße", "straße", "STRASSE", "Strasse", "STRAẞE", nfd("straße")]),
                             ("STRASSE", ["Straße", "STRAẞE"]),
                             ("Οδός", ["ΟΔΌΣ", "οδός", "οδόσ", nfd("ΟΔΌΣ")]),
                             ("ΟΔΟΣ", ["οδοσ", "οδος", "Οδος"]),
                             ("ΣΟΦΙΑ", ["σοφια", "ςοφια"]),
                             ("İzmir", ["i̇zmir", nfd("İZMIR")]),
                             ("ﬁle", ["FILE", "File"])):
            with self.subTest(off_limits=name):
                paths = [other + "/a.md" for other in others]
                here, there = self.judge(paths, off_limits=["Secret", name])
                self.assertEqual(here, [[True, False]] * len(paths))
                self.assertEqual(there, here)

    def test_visible_folders_do_not_widen(self):
        paths = ["straße/a.md", "STRAẞE/a.md", "Strasse/a.md", "οδόσ/a.md", "ΟΔΌΣ/a.md", "Other/a.md"]
        here, there = self.judge(paths, visible_folders=["Straße", "Οδός"])
        self.assertEqual([shown for _, shown in here], [True, True, False, True, True, False])
        self.assertEqual(there, here)

    def test_both_sides_fold_every_character_alike(self):
        # Every character that this Python knows: the app's Unicode is newer, so it knows them too.
        characters = [c for c in map(chr, range(sys.maxunicode + 1))
                      if unicodedata.category(c) not in ("Cn", "Cs", "Co")]
        with patch.dict(js.TEMPLATES, {"probe": "return A.paths.map(p => [fold(p), exact(p)]);"}):
            probe = js.build("probe", {"base": "c:/v", "off": [], "visible": [], "paths": characters})
        answer = node_json("globalThis.app = {vault: {adapter: {getBasePath: () => 'c:/v'}}};\n"
                           "(async () => process.stdout.write(await eval(%s)))();\n" % json.dumps(probe))
        self.assertTrue(answer["ok"], answer)
        different = [f"U+{ord(c):04X}" for c, there in zip(characters, answer["data"])
                     if there != [paths_module.fold(c), paths_module.exact(c)]]
        self.assertEqual(different, [])

    def test_fold_equates_whatever_a_case_mapping_equates(self):
        fold = paths_module.fold
        different = [f"U+{ord(c):04X}" for c in map(chr, range(sys.maxunicode + 1))
                     if unicodedata.category(c) not in ("Cn", "Cs", "Co")
                     and {fold(c.casefold()), fold(c.upper()), fold(c.lower()), fold(fold(c))} != {fold(c)}]
        self.assertEqual(different, [])


if __name__ == "__main__":
    unittest.main()
