"""The running application: find it, start it, run one CLI command.

Everything that touches the operating system is a plain function, so tests can replace it.
Tried on Windows only.
"""

import os
import shutil
import subprocess
import sys
import urllib.parse

from .errors import AppError

WINDOWS = sys.platform == "win32"


def find_cli(configured=None) -> str:
    """Path of the command line client. On Windows it is Obsidian.com, not Obsidian.exe:
    the .exe drops the arguments of plugin commands and often prints nothing."""
    if configured:
        return configured
    if WINDOWS:
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES")):
            if not base:
                continue
            for folder in ("Obsidian", os.path.join("Programs", "Obsidian")):
                candidate = os.path.join(base, folder, "Obsidian.com")
                if os.path.isfile(candidate):
                    return candidate
        found = shutil.which("Obsidian.com")
    else:
        found = shutil.which("obsidian")
    if not found:
        raise AppError("The Obsidian command line client was not found. Enable it in Obsidian "
                       "(Settings, General, Command line interface) or set obsidian_cli in the configuration.")
    return found


def find_app(configured=None, cli=None) -> str:
    if configured:
        return configured
    if WINDOWS:
        candidate = os.path.join(os.path.dirname(cli or find_cli()), "Obsidian.exe")
        if os.path.isfile(candidate):
            return candidate
    elif sys.platform == "darwin":
        return "/Applications/Obsidian.app"
    else:
        found = shutil.which("obsidian")
        if found:
            return found
    raise AppError("The Obsidian application was not found: set obsidian_app in the configuration.")


def is_running() -> bool:
    """True when the application process exists (the CLI client has another image name on Windows)."""
    try:
        if WINDOWS:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Obsidian.exe", "/NH", "/FO", "CSV"],
                                 stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                                 creationflags=subprocess.CREATE_NO_WINDOW).stdout
            return b'"obsidian.exe"' in out.lower()
        return subprocess.run(["pgrep", "-i", "-x", "obsidian"], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError) as error:
        raise AppError(f"Cannot check whether Obsidian is running: {error}") from None


def launch(app_path: str, vault_path: str) -> None:
    """Start the application detached, on the given vault, so that it outlives this process."""
    uri = "obsidian://open?path=" + urllib.parse.quote(vault_path, safe="")
    quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
             "close_fds": True}
    try:
        if WINDOWS:
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            try:
                subprocess.Popen([app_path, uri], creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **quiet)
            except OSError:
                # The parent job does not allow breaking away.
                subprocess.Popen([app_path, uri], creationflags=flags, **quiet)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-a", app_path, uri], start_new_session=True, **quiet)
        else:
            subprocess.Popen([app_path, uri], start_new_session=True, **quiet)
    except OSError as error:
        raise AppError(f"Obsidian could not be started: {error}") from None


def run_cli(argv: list, timeout: float, cwd=None) -> tuple:
    """Run the client with an argument list, no shell. Returns (stdout, stderr, exit code) as text."""
    options = {"stdin": subprocess.DEVNULL, "capture_output": True, "timeout": timeout, "cwd": cwd}
    if WINDOWS:
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        done = subprocess.run(argv, **options)
    except subprocess.TimeoutExpired:
        raise AppError(f"Obsidian did not answer within {timeout:.0f} seconds.") from None
    except OSError as error:
        raise AppError(f"The Obsidian command line client could not be run: {error}") from None
    return (done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace"), done.returncode)
