"""Windows tray session. No service, scheduled task or extra login entry."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from collections import deque


def stopping() -> bool:
    return os.name == "nt" and bool(ctypes.windll.user32.GetSystemMetrics(0x2000))


def supervise(background, logger, *, run=subprocess.call, now=time.monotonic,
              sleep=time.sleep, shutting_down=stopping) -> int:
    # Only the packaged launcher owns retries. A user exit returns 0.
    failures = deque()
    while not shutting_down():
        command = [sys.executable, "--tray-worker"]
        if background:
            command.append("--background")
        try:
            code = run(command)
        except OSError as exc:
            logger.error("Cannot start worker: errno=%s", exc.errno)
            return 1
        if code == 0 or shutting_down():
            return 0
        stamp = now()
        while failures and stamp - failures[0] >= 600:
            failures.popleft()
        if len(failures) >= 2:
            logger.error("Worker exit code=%s; restart limit reached", code)
            return 1
        failures.append(stamp)
        logger.warning("Unexpected worker exit code=%s; restart %s/2", code, len(failures))
        sleep(3 * len(failures))
        background = True
    return 0


class Instance:
    """A second foreground launch asks the tray instance to show its panel."""

    def __init__(self, background):
        import ctypes.wintypes as w
        self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        self.api.CreateEventW.argtypes = [w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR]
        self.api.CreateEventW.restype = w.HANDLE
        self.api.SetEvent.argtypes = [w.HANDLE]
        self.api.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        self.api.CloseHandle.argtypes = [w.HANDLE]
        h = self.api.CreateEventW(None, False, False, r"Local\CSUSTAutoNet.ShowPanel.v1")
        error = ctypes.get_last_error()
        if not h:
            raise ctypes.WinError(error)
        self.handle = h
        self.first = error != 183
        if not self.first and not background:
            self.api.SetEvent(h)

    def requested(self):
        return self.api.WaitForSingleObject(self.handle, 0) == 0

    def close(self):
        self.api.CloseHandle(self.handle)


def windows_icon_present() -> bool | None:
    """Inspect this Qt GUI thread only. S_FALSE also means a registered icon."""
    import ctypes.wintypes as w

    class IconKey(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("uid", w.UINT),
                    ("guid", ctypes.c_ubyte * 16)]

    user = ctypes.windll.user32
    lookup = ctypes.windll.shell32.Shell_NotifyIconGetRect
    lookup.restype = ctypes.c_long
    found = []

    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def visit(hwnd, _):
        name = ctypes.create_unicode_buffer(160)
        user.GetClassNameW(w.HWND(hwnd), name, len(name))
        # Qt 6's Windows platform plugin uses one window per tray icon, uID 0.
        if name.value.endswith("TrayIconMessageWindowClass"):
            key = IconKey(ctypes.sizeof(IconKey), hwnd, 0)
            found.append(lookup(ctypes.byref(key), ctypes.byref(w.RECT())) >= 0)
        return True

    user.EnumThreadWindows(ctypes.windll.kernel32.GetCurrentThreadId(), visit, 0)
    return any(found) if found else None


class TrayHealth:
    def __init__(self):
        self.misses = 0
        self.identified = False

    def check(self, tray, logger, probe=windows_icon_present):
        # geometry() can be empty in the overflow area even for a working icon.
        if not tray.isSystemTrayAvailable():
            self.misses = 0
            return
        present = probe() if tray.isVisible() else False
        if present is True:
            self.identified = True
        if present or (present is None and not self.identified):
            self.misses = 0
            return
        self.misses += 1
        if self.misses >= 2:
            self.misses = 0
            tray.hide()
            tray.show()
            logger.warning("Tray icon missing twice; requested re-registration")
