import sys
import tempfile
import threading
import time
import unittest

from fake import Clock, make_vault

from obsidian_cli_mcp.core import Config, ConfigError
from obsidian_cli_mcp.core import focus
from obsidian_cli_mcp.core.focus import FocusKeeper, NoFocusKeeper, keeper_for

APP, EDITOR, BROWSER, TASKBAR, STAGING = "app", "editor", "browser", "taskbar", "staging"
KINDS = {APP: "app", EDITOR: "window", BROWSER: "window", TASKBAR: "shell", STAGING: None}


class FakeDesktop:
    def __init__(self, front=EDITOR):
        self.front = front
        self.clicked = False
        self.returns = True   # giving the focus back works
        self.given = []
        self.lowered = []
        self.resets = 0

    def reset(self):
        self.resets += 1

    def foreground(self):
        return self.front

    def kind(self, window):
        return KINDS[window]

    def picked(self):
        return self.clicked

    def give_back(self, window):
        self.given.append(window)
        if self.returns:
            self.front = window

    def send_behind(self, user):
        self.lowered.append(user)


def keeper(front=EDITOR):
    desktop, clock = FakeDesktop(front), Clock()
    return FocusKeeper(desktop, clock=clock, sleep=clock.sleep, background=False), desktop, clock


class Keeping(unittest.TestCase):
    def test_the_focus_taken_during_a_command_goes_back(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            desktop.front = APP
            kept.step()
        self.assertEqual(desktop.given, [EDITOR])
        self.assertEqual(desktop.front, EDITOR)

    def test_it_goes_back_to_the_window_used_last(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            desktop.front = BROWSER
            kept.step()
            desktop.front = APP
            kept.step()
        self.assertEqual(desktop.given, [BROWSER])

    def test_an_app_already_in_front_is_left_alone(self):
        kept, desktop, _ = keeper(front=APP)
        with kept.hold():
            kept.step()
        self.assertEqual(desktop.given, [])

    def test_a_click_on_the_app_is_the_users_choice_until_another_window(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            desktop.clicked, desktop.front = True, APP
            kept.step()
            desktop.clicked = False
            kept.step()
            self.assertEqual(desktop.given, [])
            desktop.front = EDITOR
            kept.step()
            desktop.front = APP
            kept.step()
        self.assertEqual(desktop.given, [EDITOR])

    def test_an_old_click_elsewhere_is_not_a_choice(self):
        kept, desktop, _ = keeper()

        def since_the_last_reading():  # like the buttons: a click is reported once
            seen, desktop.clicked = desktop.clicked, False
            return seen

        desktop.picked = since_the_last_reading
        with kept.hold():
            desktop.clicked = True  # in the editor
            kept.step()
            desktop.front = APP
            kept.step()
        self.assertEqual(desktop.given, [EDITOR])

    def test_what_comes_after_the_taskbar_was_chosen(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            desktop.front = TASKBAR
            kept.step()
            desktop.front = APP
            kept.step()
        self.assertEqual(desktop.given, [])

    def test_a_passing_window_changes_nothing(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            for front in (STAGING, APP):
                desktop.front = front
                kept.step()
        self.assertEqual(desktop.given, [EDITOR])

    def test_the_watch_goes_on_for_the_linger_without_waiting(self):
        kept, desktop, clock = keeper()
        with kept.hold(1.5):
            pass
        self.assertEqual(clock(), 0.0)
        self.assertTrue(kept.watching())
        desktop.front = APP
        with kept.hold():  # the next command: the app that just took the focus is not taken for the user's choice
            pass
        self.assertEqual(desktop.given, [EDITOR])
        self.assertEqual(desktop.resets, 1)
        clock.sleep(2)
        self.assertFalse(kept.watching())

    def test_after_the_watch_a_new_one_starts_afresh(self):
        kept, desktop, clock = keeper()
        with kept.hold(0.3):
            pass
        clock.sleep(1)
        desktop.front = APP
        with kept.hold():
            kept.step()
        self.assertEqual(desktop.given, [])
        self.assertEqual(desktop.resets, 2)

    def test_a_nested_hold_keeps_the_longest_linger(self):
        kept, _, clock = keeper()
        with kept.hold(5.0):
            with kept.hold(0.3):
                pass
            self.assertTrue(kept.watching())
        clock.sleep(4)
        self.assertTrue(kept.watching())

    def test_the_users_window_is_kept_on_top(self):
        kept, desktop, _ = keeper()
        with kept.hold():
            pass
        self.assertEqual(set(desktop.lowered), {EDITOR})

    def test_a_system_that_fails_never_fails_the_command(self):
        kept, desktop, _ = keeper()

        def broken(*args):
            raise OSError("no desktop")

        desktop.foreground = desktop.reset = broken
        with kept.hold():
            done = True
        self.assertTrue(done)

    def test_an_error_of_the_command_passes_and_ends_the_hold(self):
        kept, _, _ = keeper()
        with self.assertRaises(KeyError):
            with kept.hold():
                raise KeyError("x")
        self.assertFalse(kept.watching())

    def test_the_thread_watches_while_the_command_runs(self):
        desktop = FakeDesktop()
        kept = FocusKeeper(desktop)
        given = threading.Event()
        desktop.give_back = lambda window: given.set()
        with kept.hold(0.05):
            desktop.front = APP  # nothing calls step() from here on: only the thread
            self.assertTrue(given.wait(2))
        started = time.monotonic()
        kept.settle()
        self.assertLess(time.monotonic() - started, 1)
        self.assertFalse(kept.watching())


class Setting(unittest.TestCase):
    def test_on_by_default_and_switched_off_by_one_key(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(Config.from_dict({"vault_path": root}).keep_focus)
            self.assertFalse(Config.from_dict({"vault_path": root, "keep_focus": False}).keep_focus)
            for value in ("no", 0, None):
                with self.assertRaises(ConfigError):
                    Config.from_dict({"vault_path": root, "keep_focus": value})

    def test_nothing_when_switched_off_or_not_on_windows(self):
        self.assertIsInstance(keeper_for(False), NoFocusKeeper)
        platform = focus.sys.platform
        focus.sys.platform = "linux"
        try:
            self.assertIsInstance(keeper_for(True), NoFocusKeeper)
        finally:
            focus.sys.platform = platform
        with keeper_for(False).hold(1.0):
            pass


class InTheVault(unittest.TestCase):
    def test_every_command_runs_watched(self):
        with tempfile.TemporaryDirectory() as root:
            vault, fake = make_vault(root, {"Notes/a.md": "a"})
            vault.open("Notes/a.md")
        self.assertTrue(fake.watched)
        self.assertTrue(all(held for _, held in fake.watched), fake.watched)
        self.assertEqual(fake.focus.held, 0)
        self.assertIn("hold 1.5", fake.focus.log)  # `open` is watched longer

    def test_the_start_of_the_app_is_watched_from_before_it_to_the_end(self):
        with tempfile.TemporaryDirectory() as root:
            vault, fake = make_vault(root, running=False)
            fake.starts_after = 2
            vault.ensure_ready()
        self.assertEqual(fake.watched[0], ("start", True))
        self.assertEqual(fake.focus.log[0], "hold 5.0")
        self.assertEqual(fake.focus.log[-1], "release")
        self.assertEqual(fake.focus.held, 0)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class TheRealSystem(unittest.TestCase):
    def test_the_calls_that_only_read_answer(self):
        self.assertIsInstance(keeper_for(True), FocusKeeper)
        desktop = focus.WindowsDesktop()
        desktop.reset()
        front = desktop.foreground()
        if front:
            self.assertIn(desktop.kind(front), ("app", "shell", "window", None))
            desktop.send_behind(front)
        self.assertIsInstance(desktop.picked(), bool)
        self.assertFalse(desktop._is_app(None))


if __name__ == "__main__":
    unittest.main()
