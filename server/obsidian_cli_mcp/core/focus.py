"""Keeps the keyboard and the foreground where the user left them while Obsidian is driven.

Obsidian brings itself forward on some commands (`open`, the Excalidraw plugin's `open`, also when it was
minimized), when Windows lets it, and it may do so when it starts. While a command runs, and shortly after it,
a thread watches: the window that had the focus gets it back, and an Obsidian window that came on top of it goes
behind it. A window the user picks (mouse button, Alt+Tab, Windows key, taskbar) is left alone, and so is an
Obsidian that was already in front.

Windows only, standard library only; elsewhere nothing happens. Nothing here may make a command fail or wait.
"""

import atexit
import contextlib
import os
import sys
import threading
import time

APP_IMAGE = "obsidian.exe"
SAMPLE = 0.01  # seconds between two looks at the foreground
# Windows through which the user picks a program: what comes to the front right after them was chosen.
SHELL_CLASSES = frozenset({"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "XamlExplorerHostIslandWindow",
                           "MultitaskingViewFrame", "TaskListThumbnailWnd", "Windows.UI.Core.CoreWindow"})
# In front only while the system moves the focus: it says nothing about the user.
PASSING_CLASSES = frozenset({"ForegroundStaging"})
DESKTOP_CLASSES = frozenset({"Progman", "WorkerW"})


class NoFocusKeeper:
    """Switched off, or not on Windows."""

    def hold(self, linger=0.0):
        return contextlib.nullcontext()


class FocusKeeper:
    """`with keeper.hold(seconds):` watches during the block and for `seconds` after it, without waiting for them.

    `desktop` answers for the system: foreground(), kind(window), picked(), give_back(window), send_behind(user)
    and reset()."""

    def __init__(self, desktop, clock=time.monotonic, sleep=time.sleep, background=True):
        self._desktop = desktop
        self._clock = clock
        self._sleep = sleep
        self._background = background
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread = None
        self._active = 0
        self._until = 0.0
        self._forget()

    def _forget(self) -> None:
        self._user = None          # the window to give the focus back to
        self._picked = False       # the user chose Obsidian: leave it
        self._after_shell = False  # the last thing in front was the taskbar, the task switcher...

    def watching(self) -> bool:
        return self._active > 0 or self._clock() < self._until

    @contextlib.contextmanager
    def hold(self, linger=0.0):
        self._enter()
        try:
            yield
        finally:
            with self._lock:
                self._active -= 1
                self._until = max(self._until, self._clock() + linger)
                self.step()

    def _enter(self) -> None:
        with self._lock:
            if not self.watching():
                self._forget()
                with contextlib.suppress(Exception):
                    self._desktop.reset()
            self._active += 1
            self.step()  # before the command: who has the focus now
        if self._background:
            with contextlib.suppress(RuntimeError):  # no thread to be had: the command runs anyway
                if self._thread is None:
                    thread = threading.Thread(target=self._watch, name="keep-focus", daemon=True)
                    thread.start()
                    self._thread = thread
                    atexit.register(self.settle)
            self._wake.set()

    def step(self) -> None:
        """One look at the foreground."""
        with self._lock, contextlib.suppress(Exception):
            # Read at every look: «pressed since the last reading» must not carry an old click over to a moment
            # when Obsidian has come up under the pointer.
            chose = self._desktop.picked()
            front = self._desktop.foreground()
            if not front:
                return
            kind = self._desktop.kind(front)
            if kind is None:
                return
            if kind == "app":
                if self._user is None or self._picked:
                    return
                if self._after_shell or chose:
                    self._picked = True
                else:
                    self._desktop.give_back(self._user)
                return
            self._picked = False
            self._after_shell = kind == "shell"
            if kind == "window":
                self._user = front
                self._desktop.send_behind(front)

    def _watch(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            while self.watching():
                self.step()
                self._sleep(SAMPLE)

    def settle(self) -> None:
        """At the end of the process: let the watch of the last command finish."""
        while self._thread is not None and self._thread.is_alive() and self._clock() < self._until:
            self._sleep(SAMPLE)


class WindowsDesktop:
    """The few calls of user32 and kernel32 that the keeper needs. No window title is ever read."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._types = ctypes, wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32, self._kernel32 = user32, kernel32

        def declare(library, name, result, *arguments):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

        window, boolean, word = wintypes.HWND, wintypes.BOOL, wintypes.DWORD
        class MouseInput(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", word), ("flags", word),
                        ("time", word), ("extra", ctypes.c_size_t)]

        class Input(ctypes.Structure):
            _fields_ = [("type", word), ("mouse", MouseInput)]

        # A mouse event that moves nothing: type mouse, relative move (0x0001) by (0, 0).
        self._nothing = Input(0, MouseInput(0, 0, 0, 0x0001, 0, 0))
        declare(user32, "SendInput", wintypes.UINT, wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        declare(user32, "GetForegroundWindow", window)
        declare(user32, "SetForegroundWindow", boolean, window)
        declare(user32, "GetWindowThreadProcessId", word, window, ctypes.POINTER(word))
        declare(user32, "SetWindowPos", boolean, window, window, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, wintypes.UINT)
        declare(user32, "IsWindow", boolean, window)
        declare(user32, "IsIconic", boolean, window)
        declare(user32, "IsWindowVisible", boolean, window)
        declare(user32, "GetWindow", window, window, wintypes.UINT)
        declare(user32, "GetAncestor", window, window, wintypes.UINT)
        declare(user32, "GetWindowLongW", wintypes.LONG, window, ctypes.c_int)
        declare(user32, "GetClassNameW", ctypes.c_int, window, wintypes.LPWSTR, ctypes.c_int)
        declare(user32, "GetAsyncKeyState", wintypes.SHORT, ctypes.c_int)
        declare(user32, "GetCursorPos", boolean, ctypes.POINTER(wintypes.POINT))
        declare(user32, "WindowFromPoint", window, wintypes.POINT)
        declare(kernel32, "OpenProcess", wintypes.HANDLE, word, boolean, word)
        declare(kernel32, "QueryFullProcessImageNameW", boolean, wintypes.HANDLE, word, wintypes.LPWSTR,
                ctypes.POINTER(word))
        declare(kernel32, "CloseHandle", boolean, wintypes.HANDLE)
        self._names = {}
        self._above_already = set()
        self._giving = None
        self._gave_at = 0.0

    def reset(self) -> None:
        """A new watch: forget old clicks and old process ids, note what is on top of the user's window already."""
        self._names.clear()
        self.picked()  # reading the buttons clears «pressed since the last time»
        front = self.foreground()
        self._above_already = set(self._above(front)) if front and self.kind(front) == "window" else set()

    def foreground(self):
        return self._user32.GetForegroundWindow()

    def _class(self, window) -> str:
        name = self._ctypes.create_unicode_buffer(128)
        self._user32.GetClassNameW(window, name, len(name))
        return name.value

    def _is_app(self, window) -> bool:
        pid = self._types.DWORD()
        self._user32.GetWindowThreadProcessId(window, self._ctypes.byref(pid))
        if pid.value not in self._names:
            image = ""
            process = self._kernel32.OpenProcess(0x1000, False, pid.value)  # query limited information
            if process:
                path = self._ctypes.create_unicode_buffer(1024)
                size = self._types.DWORD(len(path))
                if self._kernel32.QueryFullProcessImageNameW(process, 0, path, self._ctypes.byref(size)):
                    image = os.path.basename(path.value).lower()
                self._kernel32.CloseHandle(process)
            self._names[pid.value] = image
        return self._names[pid.value] == APP_IMAGE

    def kind(self, window) -> str | None:
        """'app', 'shell', 'window' (any other one), or None for a window to ignore."""
        name = self._class(window)
        if name in SHELL_CLASSES:
            return "shell"
        if name in PASSING_CLASSES:
            return None
        return "app" if self._is_app(window) else "window"

    def picked(self) -> bool:
        """Alt or the Windows key held, or a mouse button on Obsidian or on the taskbar: the user wants it."""
        state = self._user32.GetAsyncKeyState
        if any(state(key) & 0x8000 for key in (0x12, 0x5B, 0x5C)):
            return True
        clicked = [state(button) & 0x8001 for button in (0x01, 0x02, 0x04)]  # every one is read, to clear it
        point = self._types.POINT()
        if not any(clicked) or not self._user32.GetCursorPos(self._ctypes.byref(point)):
            return False
        under = self._user32.GetAncestor(self._user32.WindowFromPoint(point), 2)  # the top-level window
        return bool(under) and self.kind(under) in ("app", "shell")

    def give_back(self, window) -> None:
        """Focus to `window`, from another thread: the call can block while a program is busy loading."""
        if self._giving is not None and self._giving.is_alive():
            return
        if time.monotonic() - self._gave_at < 0.05:  # the last call may still be taking effect
            return
        if not self._user32.IsWindow(window) or self._user32.IsIconic(window):
            return
        self._gave_at = time.monotonic()
        self._giving = threading.Thread(target=self._give, args=(window,), daemon=True)
        self._giving.start()
        self._giving.join(0.03)

    def _give(self, window) -> None:
        # Windows refuses SetForegroundWindow to a process that did not receive the last input. A mouse move by
        # (0, 0) moves and clicks nothing, and makes this process that one.
        self._user32.SendInput(1, self._ctypes.byref(self._nothing), self._ctypes.sizeof(self._nothing))
        self._user32.SetForegroundWindow(window)

    def _above(self, window):
        """The visible Obsidian windows on top of this one."""
        above = self._user32.GetWindow(window, 3)  # the previous one in the z-order
        while above:
            if self._user32.IsWindowVisible(above) and not self._user32.IsIconic(above) and self._is_app(above):
                yield above
            above = self._user32.GetWindow(above, 3)

    def send_behind(self, user) -> None:
        """Put just below the user's window an Obsidian window that came on top of it. Nothing is activated."""
        if self._user32.GetWindowLongW(user, -20) & 0x8 or self._class(user) in DESKTOP_CLASSES:
            return  # a topmost window stays on top anyway; the desktop is below every window
        for window in list(self._above(user)):
            if window not in self._above_already:
                # no size, no move, no activation, without waiting for Obsidian
                self._user32.SetWindowPos(window, user, 0, 0, 0, 0, 0x4013)


def keeper_for(enabled: bool):
    """The keeper of one vault. Never raises."""
    if not enabled or sys.platform != "win32":
        return NoFocusKeeper()
    try:
        return FocusKeeper(WindowsDesktop())
    except Exception:  # an unusual system: the commands matter more
        return NoFocusKeeper()
