"""The MCP layer over the fake app. Skipped when the mcp package is not installed."""

import asyncio
import importlib.util
import os
import tempfile
import unittest

from fake import make_vault


@unittest.skipUnless(importlib.util.find_spec("mcp"), "mcp not installed")
class Server(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.vault, self.fake = make_vault(os.path.realpath(folder.name), {"Notes/a.md": "a"})
        from obsidian_cli_mcp import server
        self.module = server
        self.server = server.build_server(self.vault)

    def call(self, name, **arguments):
        result = asyncio.run(self.server.call_tool(name, arguments))
        return str(getattr(result, "content", result))

    def test_tools(self):
        names = sorted(tool.name for tool in asyncio.run(self.server.list_tools()))
        self.assertEqual(names, ["edit_note", "excalidraw", "links", "list", "move", "open_note", "properties",
                                 "read_note", "status", "trash", "write_note"])

    def test_run_command_offers_the_listed_ids_that_can_run(self):
        vault, fake = make_vault(self.vault.root,
                                 allowed_plugin_commands=["obsidian-git:push", "app:delete-file"])
        self.server = self.module.build_server(vault)
        tool = next(t for t in asyncio.run(self.server.list_tools()) if t.name == "run_command")
        self.assertIn("obsidian-git:push", tool.description)
        self.assertNotIn("app:delete-file", tool.description)
        self.assertIn("Executed", self.call("run_command", id="obsidian-git:push"))
        for refused in ("app:delete-file", "obsidian-git:pull"):
            with self.assertRaisesRegex(Exception, "Refused"):
                self.call("run_command", id=refused)

    def test_status_gives_the_running_versions(self):
        answer = self.call("status")
        self.assertIn("1.0.0", answer)
        self.assertIn("2.0.0", answer)

    def test_an_unreachable_app_says_to_stop(self):
        self.fake.answers["vault"] = ""
        with self.assertRaisesRegex(Exception, "do not fall back"):
            self.call("read_note", path="Notes/a.md")

    def test_a_refusal_is_reported(self):
        with self.assertRaisesRegex(Exception, "off-limits"):
            self.call("read_note", path="Secret/Privé/x.md")


if __name__ == "__main__":
    unittest.main()
