"""Tests of the core. They need neither Obsidian nor a real vault."""

import json
import os
import sys
import tempfile
import unicodedata
import unittest

from fake import OFF, Vault, make_vault

from obsidian_cli_mcp.core import (AppError, BannedError, Config, ConfigError, CoreError, EditError,
                                   NotFoundError, PathError)
from obsidian_cli_mcp.core import commands, excalidraw, vault as vault_module


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)

    def vault(self, files=None, **settings):
        return make_vault(self.root, files, **settings)


def operations(vault, path):
    """Every public operation that takes a path, applied to `path`."""
    return {
        "read": lambda: vault.read(path), "create": lambda: vault.create(path, "x"),
        "overwrite": lambda: vault.create(path, "x", overwrite=True),
        "append": lambda: vault.append(path, "x"), "prepend": lambda: vault.prepend(path, "x"),
        "edit": lambda: vault.edit(path, "a", "b"),
        "move from": lambda: vault.move(path, "Notes/y.md"), "move to": lambda: vault.move("Notes/a.md", path),
        "trash": lambda: vault.trash(path), "properties": lambda: vault.properties(path),
        "set": lambda: vault.set_property(path, "k", "v"), "remove": lambda: vault.remove_property(path, "k"),
        "links": lambda: vault.links(path), "backlinks": lambda: vault.backlinks(path),
        "unresolved": lambda: vault.unresolved(path), "files": lambda: vault.files(folder=path),
        "folders": lambda: vault.folders(folder=path), "tags": lambda: vault.tags(path=path),
        "tags folder": lambda: vault.tags(folder=path), "tasks": lambda: vault.tasks(path=path),
        "tasks folder": lambda: vault.tasks(folder=path), "open": lambda: vault.open(path),
        "excalidraw read": lambda: vault.excalidraw("read", {"path": path}),
        "excalidraw asset": lambda: vault.excalidraw("apply", {"path": "Notes/d.excalidraw.md",
                                                               "operations": [{"op": "image", "asset": path}]}),
        "excalidraw out": lambda: vault.excalidraw("export", {"path": "Notes/d.excalidraw.md", "out": path}),
    }


class Bans(Case):
    SPELLINGS = [
        "Secret/Privé/a.md", "secret/PRIVÉ/a.md", "SECRET/privé/A.MD", "Secret\\Privé\\a.md",
        "Secret//Privé/a.md", "./Secret/./Privé/a.md", unicodedata.normalize("NFD", "Secret/Privé/a.md"),
        "Secret/Privé", "Secret/Privé/sub/deeper/a.md",
        "Notes/../Secret/Privé/a.md", "Secret/Privé./a.md", "Secret/Privé /a.md", "SECRET~1/a.md",
        "Secret/PRIV~1/a.md", "Secret/Privé/*.md", "Secret/Priv?/a.md", "Secret/Privé::$DATA",
        "/Secret/Privé/a.md", "C:/vault/Secret/Privé/a.md", "../vault/Secret/Privé/a.md",
    ]

    def test_off_limits_in_every_spelling_never_reaches_the_app(self):
        for spelling in self.SPELLINGS:
            vault, fake = self.vault({"Notes/a.md": "a", "Notes/d.excalidraw.md": "d"}, running=False)
            for name, operation in operations(vault, spelling).items():
                with self.subTest(spelling=spelling, operation=name):
                    with self.assertRaises((BannedError, PathError)):
                        operation()
                    self.assertEqual(fake.calls, [], "the refusal must come before the call to the app")
                    self.assertEqual((fake.launched, fake.process_checks), ([], 0))

    def test_ancestors_of_off_limits_cannot_move_or_go_to_the_trash(self):
        vault, fake = self.vault()
        for operation in (lambda: vault.trash("Secret"), lambda: vault.trash("secret/"),
                          lambda: vault.move("Secret", "Elsewhere")):
            with self.assertRaises(BannedError):
                operation()
        self.assertEqual(fake.calls, [])

    def test_hidden_folders_are_refused(self):
        vault, fake = self.vault()
        for path in (".obsidian/app.json", "Notes/.trash/a.md", ".claude/settings.json"):
            with self.assertRaises(PathError):
                vault.read(path)
        self.assertEqual(fake.calls, [])

    def link(self, target, name):
        """A link to a folder, at the root of the vault."""
        link = os.path.join(self.root, name)
        try:
            if sys.platform == "win32":
                import _winapi
                _winapi.CreateJunction(target, link)
            else:
                os.symlink(target, link)
        except OSError as error:
            self.skipTest(f"cannot make a link here: {error}")
        self.addCleanup(os.rmdir if sys.platform == "win32" else os.remove, link)

    def test_a_junction_into_off_limits_is_refused(self):
        os.makedirs(os.path.join(self.root, "Secret", "Privé"))
        self.link(os.path.join(self.root, "Secret", "Privé"), "Shortcut")
        vault, fake = self.vault()
        with self.assertRaises(BannedError):
            vault.read("Shortcut/a.md")
        self.assertEqual(fake.calls, [])

    def test_the_target_of_an_off_limits_link_is_refused_whatever_letters_its_name_has(self):
        os.makedirs(os.path.join(self.root, "Real"))
        self.link(os.path.join(self.root, "Real"), "Straße")
        vault, fake = self.vault(off_limits=["Straße"])
        with self.assertRaises(BannedError):
            vault.read("Real/a.md")
        self.assertEqual(fake.calls, [])

    def test_a_name_the_app_resolves_into_off_limits_is_not_found(self):
        vault, fake = self.vault({OFF + "/diary.md": "secret"})
        fake.resolve["diary"] = [OFF + "/diary.md"]
        with self.assertRaises(NotFoundError):
            vault.read("diary")
        self.assertNotIn("read", [call[2] for call in fake.calls])

    def test_a_unique_name_is_resolved_and_an_ambiguous_one_is_not(self):
        vault, fake = self.vault({"Notes/idea.md": "hi"})
        fake.resolve["idea"] = ["Notes/idea.md"]
        self.assertEqual(vault.read("idea"), {"path": "Notes/idea.md", "content": "hi"})
        fake.resolve["two"] = ["Notes/two.md", "Other/two.md"]
        with self.assertRaises(PathError):
            vault.read("two")

    def test_lists_drop_off_limits_entries(self):
        vault, _ = self.vault({"Notes/a.md": "a", OFF + "/x.md": "s", OFF + "/deep/y.md": "s"})
        self.assertEqual(vault.files(), ["Notes/a.md"])
        self.assertEqual(vault.folders(), ["Notes", "Secret"])
        self.assertEqual(vault.links("Notes/a.md"), ["Notes/b.md"])
        self.assertEqual([r["file"] for r in vault.backlinks("Notes/a.md")], ["Notes/b.md"])
        self.assertEqual([r["file"] for r in vault.tasks()], ["Notes/a.md"])
        self.assertEqual(vault.excalidraw("list")["data"], {"paths": ["Notes/d.excalidraw.md"]})

    def test_visible_folders_restrict_paths_and_lists(self):
        vault, fake = self.vault({"Notes/a.md": "a", "docs/b.md": "b"}, visible_folders=["Notes", "Root.md"])
        self.assertEqual(vault.files(), ["Notes/a.md"])
        with self.assertRaises(PathError):
            vault.read("docs/b.md")

    def test_outgoing_links_follow_the_visible_folders(self):
        vault, fake = self.vault({"Notes/a.md": "a"}, visible_folders=["Notes"])
        fake.answers["links"] = f"Notes/b.md\ndocs/c.md\nRoot.md\n{OFF}/x.md\nNotes/.old/d.md\n"
        self.assertEqual(vault.links("Notes/a.md"), ["Notes/b.md"])

    def test_a_bare_name_never_reaches_a_hidden_file_of_the_root(self):
        files = {"AGENTS.md": "hidden", "README.md": "hidden", "Other/x.md": "x", "Notes/README.md": "seen",
                 "Root.md": "root"}
        settings = {"visible_folders": ["Notes", "Root.md"]}

        def refusals(vault, name):
            found = {}
            for operation, call in operations(vault, name).items():
                if operation in ("read", "append", "prepend", "edit", "properties", "set", "remove", "links",
                                 "backlinks", "unresolved", "tags", "tasks", "open"):
                    with self.subTest(name=name, operation=operation):
                        with self.assertRaises(NotFoundError) as caught:
                            call()
                        found[operation] = str(caught.exception)
            return found

        for name in ("AGENTS.md", "Other"):  # a file and a folder
            vault, fake = self.vault(files, **settings)
            there = refusals(vault, name)
            self.assertEqual(fake.files, files)
            self.assertEqual(there, refusals(self.vault({}, **settings)[0], name))

        vault, fake = self.vault(files, **settings)
        fake.resolve["README.md"] = ["README.md", "Notes/README.md"]
        self.assertEqual(vault.read("README.md"), {"path": "Notes/README.md", "content": "seen"})
        vault.append("README.md", "more")
        self.assertEqual((fake.files["README.md"], fake.files["Notes/README.md"]), ("hidden", "seen\nmore"))
        self.assertEqual(vault.read("Root.md")["content"], "root")

    def test_a_hidden_link_in_the_root_does_not_change_the_answer_to_a_bare_name(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        self.link(outside.name, "Shortcut")
        vault, fake = self.vault({"Notes/Shortcut.md": "seen"}, visible_folders=["Notes"])
        with self.assertRaisesRegex(NotFoundError, "^Not found: Shortcut$"):
            vault.read("Shortcut")
        fake.resolve["Shortcut"] = ["Notes/Shortcut.md"]
        self.assertEqual(vault.read("Shortcut")["content"], "seen")


class Contents(Case):
    def test_long_contents_go_through_a_file_that_is_removed(self):
        vault, fake = self.vault()
        text = "è$&\\n \"q\"\n" * 3000
        vault.create("Notes/long.md", text)
        self.assertEqual(fake.files["Notes/long.md"], text)
        self.assertNotIn("create", [call[2] for call in fake.calls])
        self.assertTrue(fake.used_payload_files)
        self.assertFalse(any(os.path.exists(p) for p in fake.used_payload_files))
        for call in fake.calls:
            self.assertLessEqual(sum(len(a.encode("utf-8")) for a in call[1:]), vault_module.MAX_ARGS_BYTES)

    def test_short_contents_use_the_native_command_raw(self):
        vault, fake = self.vault()
        vault.create("Notes/short.md", "a\\nb\nc")
        create = next(call for call in fake.calls if call[2] == "create")
        self.assertIn("raw", create)
        self.assertIn("content=a\\nb\nc", create)

    def test_create_refuses_an_existing_note(self):
        vault, fake = self.vault({"Notes/a.md": "old"})
        for path in ("Notes/a.md", "Notes/A.md"):
            with self.assertRaises(CoreError):
                vault.create(path, "new")
        self.assertEqual(fake.files, {"Notes/a.md": "old"})

    def test_content_over_the_limit(self):
        vault, fake = self.vault(limits={"max_content_bytes": 10})
        with self.assertRaises(CoreError):
            vault.create("Notes/a.md", "x" * 11)
        self.assertEqual(fake.calls, [])

    def test_read_back_detects_a_write_that_did_not_happen(self):
        vault, fake = self.vault({"Notes/a.md": "old"})
        fake.answers["append"] = "Appended\n"  # says yes and does nothing
        with self.assertRaises(AppError):
            vault.append("Notes/a.md", "new")

    def test_inserted(self):
        yes = vault_module.was_inserted
        self.assertTrue(yes("a\n", "b", "a\n\nb"))
        self.assertTrue(yes("", "b", "b"))
        self.assertTrue(yes("---\nk: v\n---\nbody\n", "PRE", "---\nk: v\n---\nPRE\nbody\n"))
        self.assertTrue(yes("aa", "a", "aaa"))
        self.assertFalse(yes("a", "b", "a"))
        self.assertFalse(yes("a", "b", "b"))
        self.assertFalse(yes("abc", "Z", "aZXc"))


class Errors(Case):
    def test_silent_failure_is_an_error(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        fake.answers["open"] = ""
        with self.assertRaisesRegex(AppError, "answered nothing"):
            vault.open("Notes/a.md")

    def test_error_text_is_read_despite_exit_code_zero(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        fake.answers["open"] = "Error: boom\n"
        with self.assertRaisesRegex(AppError, "boom"):
            vault.open("Notes/a.md")
        fake.answers["open"] = 'Error: File "x" not found.\n'
        with self.assertRaises(NotFoundError):
            vault.open("Notes/a.md")

    def test_reading_is_exact(self):
        for text in ("Error: not one", "a", "a\n", "a\n\n", "uno\r\n", ""):
            vault, _ = self.vault({"Notes/a.md": text})
            self.assertEqual(vault.read("Notes/a.md")["content"], text)

    def test_unexpected_eval_answer(self):
        vault, fake = self.vault()
        fake.answers["eval"] = "(no output)\n"
        with self.assertRaises(AppError):
            vault.create("Notes/a.md", "a")

    def test_console_errors_before_the_eval_answer(self):
        # The CLI may print the app's console errors in front of the answer of the running eval.
        vault, fake = self.vault({"Notes/a.md": "a"})
        answer = fake.cmd_eval
        fake.cmd_eval = lambda options, flags: "[error] {}\n[error] something else\n" + answer(options, flags)
        self.assertEqual(vault.read("Notes/a.md")["content"], "a")

    def test_console_errors_without_an_answer(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        for output in ("[error] {}\n", "[error] {}\nnothing\n", 'noise\n=> {"ok": true}\n'):
            fake.answers["eval"] = output
            with self.assertRaisesRegex(AppError, "Unexpected answer"):
                vault.create("Notes/b.md", "b")


class Edits(Case):
    def test_zero_one_two_matches(self):
        vault, fake = self.vault({"Notes/a.md": "one two two"})
        with self.assertRaises(EditError):
            vault.edit("Notes/a.md", "three", "x")
        with self.assertRaises(EditError):
            vault.edit("Notes/a.md", "two", "x")
        self.assertEqual(fake.files["Notes/a.md"], "one two two")
        vault.edit("Notes/a.md", "one", "1")
        self.assertEqual(fake.files["Notes/a.md"], "1 two two")
        with self.assertRaises(EditError):
            vault.edit("Notes/a.md", "", "x")


class Operations(Case):
    def test_move_keeps_the_extension_and_moves_into_folders(self):
        vault, fake = self.vault({"Notes/a.md": "a", "Other/x.md": "x"})
        self.assertEqual(vault.move("Notes/a.md", "Notes/b")["destination"], "Notes/b.md")
        self.assertEqual(vault.move("Notes/b.md", "Other")["destination"], "Other/b.md")

    def test_move_refuses_an_existing_destination(self):
        vault, fake = self.vault({"Notes/a.md": "a", "Notes/b.md": "b"})
        with self.assertRaises(CoreError):
            vault.move("Notes/a.md", "Notes/b.md")
        self.assertEqual(len(fake.files), 2)

    def test_check_move_moves_nothing(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        self.assertEqual(vault.check_move("Notes/a.md")["path"], "Notes/a.md")
        with self.assertRaises(NotFoundError):
            vault.check_move("Notes/none.md")
        self.assertEqual(list(fake.files), ["Notes/a.md"])
        self.assertNotIn("move", [call[2] for call in fake.calls])

    def test_link_map_and_mentions_refuse_off_limits_paths_before_asking(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        for call in (lambda: vault.link_map([OFF + "/s.md"], ["s"]), lambda: vault.check_move(OFF + "/s.md"),
                     lambda: vault.mentions([("Notes/a.md", OFF + "/a.md")])):
            with self.assertRaises(BannedError):
                call()
        self.assertEqual(fake.calls, [])

    def test_trash_never_asks_for_permanent_deletion(self):
        vault, fake = self.vault({"Notes/a.md": "a", "Old/b.md": "b"})
        vault.trash("Notes/a.md")
        vault.trash("Old")
        self.assertEqual(fake.files, {})
        self.assertFalse(any("permanent" in call for call in fake.calls))

    def test_a_file_and_a_folder_go_where_the_setting_says(self):
        for setting, where, said in (("local", "local", "vault .trash"), ("system", "system", "system"),
                                     ("none", "local", "vault .trash")):
            with self.subTest(setting=setting):
                vault, fake = self.vault({"Notes/a.md": "a", "Old/b.md": "b"})
                fake.trash_option = setting
                for path in ("Notes/a.md", "Old"):
                    self.assertEqual(vault.trash(path), {"path": path, "trash": said})
                self.assertEqual(fake.trashed, {"Notes/a.md": where, "Old": where})

    def test_trash_says_where_it_went_when_the_system_bin_fails(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        fake.trash_option, fake.system_bin_works = "system", False
        self.assertEqual(vault.trash("Notes/a.md")["trash"], "vault .trash")

    def test_the_vault_wide_type_changes_only_when_asked(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        vault.set_property("Notes/a.md", "due", "soon")
        self.assertNotIn("property:set", [call[2] for call in fake.calls])
        vault.set_property("Notes/a.md", "due", "later", "text")
        self.assertIn("property:set", [call[2] for call in fake.calls])

    def test_property_values_are_checked(self):
        convert = vault_module.convert_property
        self.assertEqual(convert("12", "number"), ("number", 12))
        self.assertEqual(convert(True), ("checkbox", True))
        self.assertEqual(convert("a, b", "list"), ("list", ["a, b"]))
        for value, kind in (("maybe", "checkbox"), ("x", "number"), ("2026-13-45", "date"), ({}, "text")):
            with self.assertRaises(CoreError):
                convert(value, kind)


class AppState(Case):
    def test_a_closed_app_is_started_and_awaited(self):
        vault, fake = self.vault({"Notes/a.md": "a"}, running=False)
        fake.starts_after = 3
        self.assertEqual(vault.read("Notes/a.md")["content"], "a")
        self.assertEqual(fake.launched, [("fake-app", self.root)])

    def test_no_command_is_sent_before_the_process_exists(self):
        vault, fake = self.vault(running=False, timeouts={"startup": 5})
        fake.starts_after = 10_000
        with self.assertRaisesRegex(AppError, "did not appear"):
            vault.ensure_ready()
        self.assertEqual(fake.calls, [])

    def test_an_app_that_never_answers(self):
        vault, fake = self.vault(running=False, timeouts={"startup": 10})
        fake.answers["vault"] = ""
        with self.assertRaisesRegex(AppError, "not answering"):
            vault.ensure_ready()

    def test_another_vault_stops_everything(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        fake.vault_path = os.path.dirname(self.root)
        with self.assertRaisesRegex(AppError, "another vault"):
            vault.create("Notes/b.md", "b")
        self.assertEqual([call[2] for call in fake.calls], ["vault"])

    def test_every_command_names_the_vault(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        vault.read("Notes/a.md")
        self.assertEqual({call[1] for call in fake.calls}, {"vault=" + os.path.basename(self.root)})


class Drawing(Case):
    """What a drawing skill needs: measuring, tabs, export, temporary files, its settings."""

    PATH = "Notes/d.excalidraw.md"

    def test_texts_are_measured_in_the_app(self):
        vault, fake = self.vault()
        self.assertEqual(vault.measure_texts(["ab", "c"], "10px Arial"), [20.0, 10.0])
        self.assertEqual(vault.measure_texts([], "10px Arial"), [])
        with self.assertRaises(CoreError):
            vault.measure_texts([1], "10px Arial")

    def test_only_the_tabs_the_user_did_not_have_are_closed(self):
        vault, fake = self.vault({self.PATH: "d"})
        fake.tabs[self.PATH] = ["mine"]
        kept = vault.drawing_tabs(self.PATH)
        fake.tabs[self.PATH].append("opened")
        self.assertEqual(vault.close_drawing(self.PATH, keep=kept), 1)
        self.assertEqual(fake.tabs[self.PATH], ["mine"])

    def test_export_outside_the_notes(self):
        vault, fake = self.vault({self.PATH: "d"}, visible_folders=["Notes"], work_folder="Notes/work")
        with tempfile.TemporaryDirectory() as outside:
            target = os.path.join(outside, "sub", "d.png")
            vault.export_drawing(self.PATH, target, theme="dark")
            with open(target, "rb") as stream:
                self.assertEqual(stream.read(), b"picture")
        self.assertTrue(fake.last_request["out"].startswith("Notes/work/obsidian-cli-mcp-export-"))
        self.assertFalse(os.path.exists(os.path.join(self.root, fake.last_request["out"])))

    def test_export_never_lands_among_the_notes_or_off_limits(self):
        vault, fake = self.vault({self.PATH: "d"}, visible_folders=["Notes"])
        for target in ("Notes/d.png", OFF + "/d.png", "Notes/d.txt"):
            with self.subTest(target=target), self.assertRaises((BannedError, PathError)):
                vault.export_drawing(self.PATH, os.path.join(self.root, target))
        self.assertEqual(fake.calls, [])
        vault.export_drawing(self.PATH, os.path.join(self.root, ".scratch", "d.png"))

    def test_only_the_products_own_files_are_removed(self):
        vault, fake = self.vault({"Notes/a.md": "a"})
        for path in ("Notes/a.md", "Notes/obsidian-cli-mcp-x/a.md"):
            with self.assertRaises(BannedError):
                vault.remove_temporary(path)
        own = vault.temporary_path("sheet", ".excalidraw.md")
        fake.files[own] = "x"
        vault.remove_temporary(own)
        self.assertNotIn(own, fake.files)

    def test_a_long_request_waits_until_the_app_sees_its_file(self):
        vault, fake = self.vault({})
        fake.unseen = 2
        vault.excalidraw("create", {"path": self.PATH, "elements": [{"type": "text", "text": "x" * 6000}]})
        self.assertEqual(fake.unseen, 0)
        self.assertTrue(fake.last_request_file.startswith("obsidian-cli-mcp-request-"))
        fake.unseen = 1000
        with self.assertRaises(AppError):
            vault.excalidraw("create", {"path": self.PATH, "elements": [{"type": "text", "text": "x" * 6000}]})
        self.assertFalse([n for n in os.listdir(self.root) if n.startswith("obsidian-cli-mcp-")])

    def test_the_skills_key(self):
        vault, _ = self.vault(skills={"excalidraw": {"palette": "p.json"}})
        self.assertEqual(vault.config.skills["excalidraw"]["palette"], "p.json")
        self.assertEqual(self.vault()[0].config.skills, {})
        for bad in ([], {"excalidraw": "x"}):
            with self.assertRaises(ConfigError):
                self.vault(skills=bad)


class Configuration(Case):
    def test_without_configuration_only_status_answers(self):
        vault = Vault(Config())
        self.assertFalse(vault.status()["configured"])
        with self.assertRaises(ConfigError):
            vault.read("a.md")
        with self.assertRaises(ConfigError):
            vault.files()

    def test_nothing_declared_means_unconfigured(self):
        original = Config.load.__globals__["default_config_file"]
        Config.load.__globals__["default_config_file"] = lambda: __import__("pathlib").Path(self.root) / "none.json"
        try:
            self.assertFalse(Config.load(environ={}).configured)
        finally:
            Config.load.__globals__["default_config_file"] = original

    def test_relative_vault_path_and_environment_variable(self):
        os.makedirs(os.path.join(self.root, "conf"))
        file = os.path.join(self.root, "conf", "c.json")
        with open(file, "w", encoding="utf-8") as stream:
            json.dump({"vault_path": "..", "off_limits": [OFF]}, stream)
        config = Config.load(environ={"OBSIDIAN_CLI_MCP_CONFIG": file})
        self.assertEqual(config.vault_path, self.root)
        self.assertEqual(config.off_limits, (OFF,))

    def test_mistakes_are_errors_not_silently_ignored(self):
        for data in ({"vault_path": self.root, "off_limit": []}, {"off_limits": []},
                     {"vault_path": self.root, "off_limits": "x"}, {"vault_path": self.root, "limits": {"x": 1}}):
            with self.assertRaises(ConfigError):
                Config.from_dict(data)
        with self.assertRaises(ConfigError):
            Config.load(os.path.join(self.root, "missing.json"), environ={})


class Commands(Case):
    BANNED = ["plugin:install", "plugin:enable", "plugins:restrict", "theme:install", "snippet:enable", "dev:cdp",
              "devtools", "history:restore", "restart", "reload", "sync", "sync:history", "publish:add",
              "obsidian-git:push", "remotely-save:start-sync"]

    def test_banned_and_unknown_commands_never_run(self):
        vault, fake = self.vault()
        for command in self.BANNED + ["brand:new", "obsidian-excalidraw-plugin:brandnew"]:
            with self.subTest(command=command), self.assertRaises(BannedError):
                vault._cli(command)
        self.assertEqual(fake.calls, [])
        self.assertEqual(commands.classify("brand:new"), "unknown")

    # Refused by default, allowed by their exact id in the configuration.
    LIFTABLE = ["obsidian-git:push", "remotely-save:start-sync", "sync:setup", "publish:view-changes"]
    # Refused whatever the configuration says.
    FIXED = ["app:delete-file", "app:reload", "app:quit", "app:open-vault", "some:install", "some:uninstall",
             "obsidian-git:install", "editor:delete-paragraph", "workspace:delete-layout",
             "file-explorer:delete-file", "file-recovery:open", "theme:switch"]

    def test_app_commands_only_from_the_list(self):
        vault, fake = self.vault(allowed_plugin_commands=["some:refresh"])
        for command in ["other:thing", None] + self.LIFTABLE:
            with self.subTest(command=command), self.assertRaises(BannedError):
                vault.run_command(command)
        self.assertEqual(fake.calls, [])
        self.assertEqual(vault.run_command("some:refresh")["answer"], "Executed")

    def test_git_and_sync_commands_run_only_by_their_exact_id(self):
        vault, fake = self.vault(allowed_plugin_commands=self.LIFTABLE)
        for command in ("obsidian-git:pull", "Obsidian-Git:push", "obsidian-git:push ", "sync:open"):
            with self.subTest(command=command), self.assertRaises(BannedError):
                vault.run_command(command)
        self.assertEqual(fake.calls, [])
        for command in self.LIFTABLE:
            with self.subTest(command=command):
                self.assertEqual(vault.run_command(command)["answer"], "Executed")

    def test_other_bans_prevail_over_the_list(self):
        listed = self.FIXED + ["sync", "publish", "obsidian-git:push"]
        vault, fake = self.vault(allowed_plugin_commands=listed)
        for command in self.FIXED:
            with self.subTest(command=command), self.assertRaises(BannedError):
                vault.run_command(command)
        for command in self.BANNED:  # as commands of the CLI, listed or not
            with self.subTest(command=command), self.assertRaises(BannedError):
                vault._cli(command)
        self.assertEqual(fake.calls, [])

    def test_the_list_takes_no_wildcards(self):
        for entry in ("obsidian-git*", "sync:?etup", "publish:[a]dd", "*"):
            with self.subTest(entry=entry), self.assertRaisesRegex(ConfigError, "wildcards"):
                self.vault(allowed_plugin_commands=["some:refresh", entry])

    def test_no_public_method_takes_code(self):
        public = [n for n in dir(Vault) if not n.startswith("_")]
        self.assertNotIn("eval", public)
        self.assertNotIn("cli", public)


class Excalidraw(Case):
    DRAWING = "Notes/d.excalidraw.md"

    def test_refused_commands_keys_and_links(self):
        vault, fake = self.vault({self.DRAWING: "d"})
        for command, request in (("script", {"path": self.DRAWING}), ("brandnew", {}),
                                 ("create", {"path": self.DRAWING, "input": "x.json"}),
                                 ("create", {"path": self.DRAWING, "script": "x.md", "trusted": True}),
                                 ("create", {"path": self.DRAWING,
                                             "elements": [{"type": "text", "link": "[[%s/x]]" % OFF}]}),
                                 ("create", {"path": self.DRAWING, "template": OFF + "/t.excalidraw.md"})):
            with self.subTest(command=command, request=request), self.assertRaises(BannedError):
                vault.excalidraw(command, request)
        for command, request in (("read", {}), ("open", None), ("export", {"path": self.DRAWING, "out": "a.exe"})):
            with self.assertRaises(PathError):
                vault.excalidraw(command, request)
        self.assertEqual(fake.calls, [])

    def test_a_drawing_that_embeds_off_limits_is_not_read(self):
        vault, fake = self.vault({self.DRAWING: "![[%s/photo.png]]" % OFF})
        with self.assertRaises(BannedError):
            vault.excalidraw("read", {"path": self.DRAWING})
        self.assertNotIn("obsidian-excalidraw-plugin:read", [c[2] for c in fake.calls])

    def test_short_requests_inline_long_ones_in_a_file_that_is_removed(self):
        os.makedirs(os.path.join(self.root, "Work"))
        vault, fake = self.vault(work_folder="Work")
        vault.excalidraw("create", {"path": self.DRAWING})
        self.assertIsNone(fake.last_request_file)
        self.assertEqual(fake.last_request["command"], "create")
        self.assertTrue(fake.last_request["requestId"])
        elements = [{"type": "rectangle", "id": str(i), "x": i, "y": 0} for i in range(300)]
        answer = vault.excalidraw("create", {"path": self.DRAWING, "elements": elements})
        self.assertEqual((answer["mutation"], answer["persistence"]), ("applied", "saved"))
        self.assertTrue(fake.last_request_file.startswith("Work/"))
        self.assertEqual(os.listdir(os.path.join(self.root, "Work")), [])
        self.assertEqual(len(fake.last_request["elements"]), 300)

    def test_scripts_only_from_the_skills_folder(self):
        vault, fake = self.vault({self.DRAWING: "d"})
        outside = os.path.join(self.root, "evil.md")
        with open(outside, "w", encoding="utf-8") as stream:
            stream.write("code")
        for script in (outside, os.path.join(excalidraw.SKILLS_DIR, "..", "README.md"), "missing.md"):
            with self.assertRaises(BannedError):
                vault.excalidraw_script(script, {"path": self.DRAWING})
        self.assertEqual(fake.calls, [])

    def test_a_shipped_script_runs_and_its_copy_is_removed(self):
        os.makedirs(excalidraw.SKILLS_DIR, exist_ok=True)
        handle, script = tempfile.mkstemp(suffix=".md", dir=excalidraw.SKILLS_DIR)
        os.write(handle, b"return 1")
        os.close(handle)
        self.addCleanup(os.remove, script)
        vault, fake = self.vault({self.DRAWING: "d"})
        vault.excalidraw_script(script, {"path": self.DRAWING})
        self.assertTrue(fake.last_request["trusted"])
        self.assertTrue(fake.last_request["script"].startswith("obsidian-cli-mcp-script-"))
        self.assertEqual(list(fake.files), [self.DRAWING])


if __name__ == "__main__":
    unittest.main()
