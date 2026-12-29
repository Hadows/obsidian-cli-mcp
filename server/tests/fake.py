"""A stand-in for Obsidian: an in-memory vault behind the same command line interface."""

import contextlib
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from obsidian_cli_mcp.core import Config, Vault  # noqa: E402
from obsidian_cli_mcp.core import js  # noqa: E402

CLI = os.path.join(tempfile.gettempdir(), "fake-obsidian-cli")
OFF = "Secret/Privé"


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeFocus:
    """Records when the focus is watched: no test touches the real desktop through a Vault."""

    def __init__(self):
        self.held = 0
        self.log = []  # "hold 1.5", ..., "release"

    @contextlib.contextmanager
    def hold(self, linger=0.0):
        self.held += 1
        self.log.append(f"hold {linger}")
        try:
            yield
        finally:
            self.held -= 1
            self.log.append("release")


class FakeObsidian:
    def __init__(self, root, files=None, running=True):
        self.root = root
        self.files = dict(files or {})
        self.running = running
        self.calls = []          # argv of every CLI call
        self.launched = []       # (app path, vault path)
        self.process_checks = 0
        self.starts_after = 0    # process checks before a launched app shows up
        self.answers = {}        # command -> forced raw output
        self.vault_path = root
        self.used_payload_files = []
        self.resolve = {}
        self.props = {}
        self.tabs = {}           # path -> ids of the tabs that show it
        self.unseen = 0          # checks before a file written on disk is known to the app
        self.theme = "dark"      # what the app shows
        self.trash_option = "local"   # the vault setting: "local", "system" or "none" (permanent)
        self.system_bin_works = True
        self.trashed = {}             # path -> "local" (.trash) or "system" (the bin of the system)
        self.focus = FakeFocus()
        self.watched = []        # (what, was the focus watched) for every start and command

    # -- injected functions --------------------------------------------------

    def is_running(self):
        self.process_checks += 1
        if not self.running and self.launched:
            if self.starts_after <= 0:
                self.running = True
            else:
                self.starts_after -= 1
        return self.running

    def launcher(self, app_path, vault_path):
        self.watched.append(("start", self.focus.held > 0))
        self.launched.append((app_path, vault_path))

    def runner(self, argv, timeout, cwd=None):
        self.watched.append((argv[2], self.focus.held > 0))
        self.calls.append(argv)
        vault, command, params = argv[1], argv[2], argv[3:]
        if command in self.answers:
            return self.answers[command], "", 0
        options = dict(p.split("=", 1) for p in params if "=" in p)
        flags = {p for p in params if "=" not in p}
        return getattr(self, "cmd_" + command.replace(":", "_").replace("-", "_"))(options, flags), "", 0

    # -- commands ------------------------------------------------------------

    def cmd_vault(self, options, flags):
        return self.vault_path + "\n"

    def folders_of(self):
        found = set()
        for path in self.files:
            parts = path.split("/")[:-1]
            for i in range(len(parts)):
                found.add("/".join(parts[: i + 1]))
        return found

    def cmd_create(self, options, flags):
        self.files[options["path"]] = options["content"]
        return f"Created: {options['path']}\n"

    def cmd_append(self, options, flags):
        gap = "" if "inline" in flags else "\n"
        self.files[options["path"]] += gap + options["content"]
        return "Appended\n"

    def cmd_delete(self, options, flags):
        # As the app (1.16.2): without `permanent` it calls vault.trash(file, true), whatever the setting says.
        del self.files[options["path"]]
        self.trashed[options["path"]] = "system" if self.system_bin_works else "local"
        return "Moved to trash\n"

    def cmd_move(self, options, flags):
        self.files[options["to"]] = self.files.pop(options["path"])
        return "Moved\n"

    def cmd_files(self, options, flags):
        folder = options.get("folder", "")
        rows = [p for p in sorted(self.files) if not folder or p.startswith(folder + "/")]
        return "\n".join(rows) + "\n" if rows else "No files found.\n"

    def cmd_folders(self, options, flags):
        folder = options.get("folder", "")
        rows = [p for p in sorted(self.folders_of()) if not folder or p.startswith(folder)]
        return "\n".join(["/"] + rows) + "\n"

    def cmd_links(self, options, flags):
        return f"Notes/b.md\n{OFF}/x.md\n.obsidian/x.json\n"

    def cmd_backlinks(self, options, flags):
        return json.dumps([{"file": "Notes/b.md", "count": "1"}, {"file": OFF + "/x.md", "count": "1"}]) + "\n"

    def cmd_tasks(self, options, flags):
        return json.dumps([{"file": "Notes/a.md", "line": "1", "status": " ", "text": "- [ ] a"},
                           {"file": OFF + "/x.md", "line": "1", "status": " ", "text": "- [ ] secret"}]) + "\n"

    def cmd_properties(self, options, flags):
        return json.dumps(self.props) + "\n" if self.props else "No frontmatter found.\n"

    def cmd_property_set(self, options, flags):
        self.props[options["name"]] = options["value"]
        return "Set\n"

    def js_set_property(self, args):
        self.props[args["name"]] = args["value"]

    def cmd_open(self, options, flags):
        return "Opened\n"

    def cmd_command(self, options, flags):
        return "Executed\n"

    def cmd_obsidian_excalidraw_plugin_list(self, options, flags):
        data = {"paths": ["Notes/d.excalidraw.md", OFF + "/d.excalidraw.md"], "total": 2}
        return json.dumps({"ok": True, "data": data, "session": "s"}) + "\n"

    def excalidraw_ok(self, options, flags):
        if "input" in options:
            with open(os.path.join(self.root, options["input"]), encoding="utf-8") as stream:
                self.last_request = json.load(stream)
            self.last_request_file = options["input"]
        elif "json" in options:
            self.last_request = json.loads(options["json"])
            self.last_request_file = None
        return json.dumps({"ok": True, "mutation": "applied", "persistence": "saved"}) + "\n"

    cmd_obsidian_excalidraw_plugin_create = excalidraw_ok

    def cmd_obsidian_excalidraw_plugin_export(self, options, flags):
        answer = self.excalidraw_ok(options, flags)
        out = os.path.join(self.root, self.last_request["out"])
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as stream:
            stream.write(b"picture")
        return answer

    cmd_obsidian_excalidraw_plugin_read = excalidraw_ok
    cmd_obsidian_excalidraw_plugin_script = excalidraw_ok

    # -- eval: the templates are recognised and emulated ----------------------

    def cmd_eval(self, options, flags):
        code = options["code"]
        loader = re.fullmatch(r"eval\(require\('fs'\)\.readFileSync\((\".*\"),'utf8'\)\)", code)
        if loader:
            path = json.loads(loader.group(1))
            self.used_payload_files.append(path)
            with open(path, encoding="utf-8", newline="") as stream:
                code = stream.read()
        name = next(n for n, body in js.TEMPLATES.items() if "{%s}" % body in code)
        args = json.loads(code[code.rindex("} })(") + len("} })("):-1])
        try:
            data = getattr(self, "js_" + name)(args)
        except KeyError as error:
            return "=> " + json.dumps({"ok": False, "code": "not_found", "error": f"Not found: {error}"}) + "\n"
        except FakeFailure as error:
            return "=> " + json.dumps({"ok": False, "code": error.code, "error": str(error)}) + "\n"
        return "=> " + json.dumps({"ok": True, "data": data}) + "\n"

    def js_info(self, args):
        return {"version": "1.0.0", "excalidraw": "2.0.0", "ready": True, "trash": "local",
                "updates_links": True, "active_file": None}

    def js_stat(self, args):
        path = args["path"]
        on_disk = os.path.isfile(os.path.join(self.root, path))
        if on_disk and self.unseen > 0:  # written on disk, not yet known to the app
            self.unseen, on_disk = self.unseen - 1, False
        kind = "file" if path in self.files or on_disk else "folder" if path in self.folders_of() else None
        exists = kind is not None or path.lower() in {p.lower() for p in self.files}
        return {"exists": exists, "kind": kind}

    def js_resolve(self, args):
        return self.resolve.get(args["name"], [])

    def js_read(self, args):
        return self.files[args["path"]]

    def js_write(self, args):
        path, content, mode = args["path"], args["content"], args["mode"]
        if mode in ("create", "overwrite"):
            self.files[path] = content
        elif mode == "append":
            self.files[path] += ("" if args["inline"] else "\n") + content
        else:
            self.files[path] = content + ("" if args["inline"] else "\n") + self.files[path]

    def js_edit(self, args):
        count = self.files[args["path"]].count(args["old"])
        if count != 1:
            raise FakeFailure("edit_missing" if count == 0 else "edit_repeated", "Nothing was written.")
        self.files[args["path"]] = self.files[args["path"]].replace(args["old"], args["new"])

    def js_move_check(self, args):
        return {"folder": args["path"] not in self.files, "files": 1}

    def js_parents(self, args):
        return None

    def js_move_folder(self, args):
        src, dst = args["path"], args["destination"]
        for path in [p for p in self.files if p.startswith(src + "/")]:
            self.files[dst + path[len(src):]] = self.files.pop(path)

    def js_trash(self, args):
        src = args["path"]
        for path in [p for p in self.files if p == src or p.startswith(src + "/")]:
            del self.files[path]
        where = "system" if self.trash_option == "system" and self.system_bin_works else "local"
        self.trashed[src] = where
        return where

    def js_embeds_off(self, args):
        return OFF in self.files[args["path"]]

    def js_unresolved(self, args):
        return {}

    def js_tags(self, args):
        return {}

    def js_remove_own_file(self, args):
        self.files.pop(args["path"], None)
        on_disk = os.path.join(self.root, args["path"])
        if os.path.isfile(on_disk):
            os.remove(on_disk)

    def js_theme(self, args):
        return self.theme

    def js_measure(self, args):
        return [10.0 * len(t) for t in args["texts"]]

    def js_drawing_tabs(self, args):
        return list(self.tabs.get(args["path"], []))

    def js_close_tabs(self, args):
        open_tabs = self.tabs.get(args["path"], [])
        self.tabs[args["path"]] = [t for t in open_tabs if t in args["keep"]]
        return len(open_tabs) - len(self.tabs[args["path"]])


class FakeFailure(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def make_vault(root, files=None, running=True, **settings):
    """A Vault over a FakeObsidian, on an empty temporary folder that stands for the vault."""
    root = os.path.realpath(root)
    fake = FakeObsidian(root, files, running)
    clock = Clock()
    data = {"vault_path": root, "off_limits": [OFF], "obsidian_cli": CLI, "obsidian_app": "fake-app"}
    data.update(settings)
    vault = Vault(Config.from_dict(data), runner=fake.runner, is_running=fake.is_running,
                  launcher=fake.launcher, clock=clock, sleep=clock.sleep, focus=fake.focus)
    return vault, fake
