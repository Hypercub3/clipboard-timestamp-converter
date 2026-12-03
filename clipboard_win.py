"""Zero-dependency Windows clipboard helpers using Win32 ctypes."""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

_WRAPPER_EXES = frozenset({
    "applicationframehost.exe",
    "svchost.exe",
    "rdpclip.exe",
    "csrss.exe",
})

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL

_user32.CloseClipboard.argtypes = []
_user32.CloseClipboard.restype = wintypes.BOOL

_user32.EmptyClipboard.argtypes = []
_user32.EmptyClipboard.restype = wintypes.BOOL

_user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
_user32.IsClipboardFormatAvailable.restype = wintypes.BOOL

_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE

_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE

_user32.GetClipboardSequenceNumber.argtypes = []
_user32.GetClipboardSequenceNumber.restype = wintypes.DWORD

_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL

_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = wintypes.LPVOID

_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL

_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL

_user32.GetClipboardOwner.argtypes = []
_user32.GetClipboardOwner.restype = wintypes.HWND

_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND

_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD

_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL

_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int

_user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE

_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def _pid_to_exe_name(pid: int) -> str | None:
    if pid <= 0:
        return None
    hproc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not hproc:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            name = os.path.basename(buf.value)
            return name or None
        return None
    finally:
        _kernel32.CloseHandle(hproc)


def _hwnd_to_exe_name(hwnd: int | None) -> tuple[int, str | None]:
    if not hwnd:
        return 0, None
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return 0, None
    return int(pid.value), _pid_to_exe_name(int(pid.value))


def get_clipboard_source_app() -> str | None:
    """Return the executable basename (e.g. ``Code.exe``) that owns the current clipboard."""
    own_pid = os.getpid()

    owner_pid, owner_exe = _hwnd_to_exe_name(_user32.GetClipboardOwner())
    if owner_pid == own_pid:
        return None
    if owner_exe and owner_exe.lower() not in _WRAPPER_EXES:
        return owner_exe

    fg_pid, fg_exe = _hwnd_to_exe_name(_user32.GetForegroundWindow())
    if fg_pid != own_pid and fg_exe and fg_exe.lower() not in _WRAPPER_EXES:
        return fg_exe

    if owner_pid != own_pid and owner_exe:
        return owner_exe
    return None


def list_running_window_apps() -> list[str]:
    """Return a sorted list of running executable basenames with visible top-level windows."""
    own_pid = os.getpid()
    seen: dict[str, str] = {}

    @WNDENUMPROC
    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if _user32.GetWindowTextLengthW(hwnd) <= 0:
            return True
        pid, exe = _hwnd_to_exe_name(hwnd)
        if pid != own_pid and exe:
            lower = exe.lower()
            if lower not in _WRAPPER_EXES and lower not in seen:
                seen[lower] = exe
        return True

    _user32.EnumWindows(_enum_cb, 0)
    return sorted(seen.values(), key=str.lower)


def get_clipboard_sequence_number() -> int:
    """Return the Windows clipboard sequence counter (increments on every change)."""
    return int(_user32.GetClipboardSequenceNumber())


def _open_clipboard_with_retry(retries: int = 8, delay: float = 0.025) -> bool:
    for _ in range(retries):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def get_clipboard_text() -> str | None:
    """Read Unicode text from the clipboard, or return None if unavailable/non-text."""
    if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    if not _open_clipboard_with_retry():
        return None
    try:
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = _kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            return ctypes.wstring_at(ptr)
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def set_clipboard_text(text: str) -> bool:
    """Write Unicode text to the Windows clipboard. Returns True on success."""
    if not _open_clipboard_with_retry():
        return False
    try:
        if not _user32.EmptyClipboard():
            return False

        encoded = text.encode("utf-16-le") + b"\x00\x00"
        hglobal = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hglobal:
            return False

        ptr = _kernel32.GlobalLock(hglobal)
        if not ptr:
            _kernel32.GlobalFree(hglobal)
            return False

        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            _kernel32.GlobalUnlock(hglobal)

        if not _user32.SetClipboardData(CF_UNICODETEXT, hglobal):
            _kernel32.GlobalFree(hglobal)
            return False

        return True
    finally:
        _user32.CloseClipboard()
