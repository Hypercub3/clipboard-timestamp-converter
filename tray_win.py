"""Zero-dependency native Windows taskbar/tray icon & context menu via Win32 ctypes."""

from __future__ import annotations

import ctypes
import math
import os
import queue
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import TYPE_CHECKING

import converter as converter_mod
from config import APP_DIR, ICON_PATH, MAX_CUSTOM_FORMATS, AppConfig, is_startup_enabled, set_startup_enabled
from watcher import is_app_ignored

if TYPE_CHECKING:
    from watcher import ClipboardWatcher

LRESULT = ctypes.c_ssize_t

# Window & Tray message constants
WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_APP = 0x8000
WM_TRAYICON = WM_USER + 20
WM_APP_SYNC = WM_APP + 1

WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

# Global hotkey constants
HOTKEY_ID = 1
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

# Shell_NotifyIcon constants
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002

NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010

NIIF_INFO = 0x00000001
NIIF_ERROR = 0x00000003
NIIF_NOSOUND = 0x00000010

# Menu constants
MF_STRING = 0x00000000
MF_GRAYED = 0x00000001
MF_CHECKED = 0x00000008
MF_POPUP = 0x00000010
MF_SEPARATOR = 0x00000800
TPM_LEFTALIGN = 0x0000
TPM_BOTTOMALIGN = 0x0020
TPM_RIGHTBUTTON = 0x0002

# GDI / Icon constants
DIB_RGB_COLORS = 0
BI_RGB = 0
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

APP_USER_MODEL_ID = "ClipboardTimestampConverter.App"

CREATE_NO_WINDOW = 0x08000000

# Menu command IDs
ID_COPY_PENDING = 1001
ID_CONVERT_NOW = 1002
ID_UNDO_LAST = 1003

ID_MODE_AUTO = 1010
ID_MODE_MANUAL = 1011
ID_TOGGLE_PAUSE = 1012

ID_OUTPUT_REPLACE = 1020
ID_OUTPUT_ISOLATE = 1021
ID_OUTPUT_PREFIX = 1022
ID_TOGGLE_STRIP_EXT = 1025

ID_JOIN_NEWLINE = 1030
ID_JOIN_COMMA = 1031
ID_JOIN_SPACE = 1032
ID_JOIN_TAB = 1033

ID_TOGGLE_DAY_FIRST = 1040
ID_TOGGLE_CONVERT_TZ = 1041

ID_TOGGLE_IGNORE_ENABLED = 1045
ID_TOGGLE_IGNORE_LAST_APP = 1046
ID_EDIT_IGNORE_APPS = 1047
ID_CLEAR_IGNORE_APPS = 1048

ID_COPY_NOW_TS = 1050
ID_OPEN_SCRATCHPAD = 1051

ID_TOGGLE_NOTIFY = 1060
ID_TOGGLE_STARTUP = 1061
ID_EDIT_PATTERNS = 1062
ID_RELOAD_PATTERNS = 1063
ID_OPEN_FOLDER = 1064

ID_CLEAR_HISTORY = 1070
ID_CUSTOM_FORMAT = 1080
ID_QUIT = 1099

ID_FORMAT_BASE = 1200
ID_RECENT_CUSTOM_FORMAT_BASE = 1250
ID_HOTKEY_BASE = 1300
ID_IGNORE_ITEM_BASE = 1400
ID_HISTORY_BASE = 2000

MAX_MENU_IGNORE_ITEMS = 25

JOIN_OPTIONS: list[tuple[int, str, str]] = [
    (ID_JOIN_NEWLINE, "Newline (\\n)", "\n"),
    (ID_JOIN_COMMA, "Comma + Space (, )", ", "),
    (ID_JOIN_SPACE, "Space ( )", " "),
    (ID_JOIN_TAB, "Tab (\\t)", "\t"),
]

HOTKEY_OPTIONS: list[tuple[str, str, int, int]] = [
    ("Ctrl+Shift+T", "Ctrl+Shift+T", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("T")),
    ("Ctrl+Alt+T", "Ctrl+Alt+T", MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("T")),
    ("Ctrl+Shift+D", "Ctrl+Shift+D", MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, ord("D")),
    ("", "Disabled", 0, 0),
]

WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE

_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
_user32.RegisterWindowMessageW.restype = wintypes.UINT

_user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
_user32.RegisterClassExW.restype = wintypes.ATOM

_user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_user32.UnregisterClassW.restype = wintypes.BOOL

_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_user32.CreateWindowExW.restype = wintypes.HWND

_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL

_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.DefWindowProcW.restype = LRESULT

_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.GetMessageW.restype = wintypes.BOOL

_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.TranslateMessage.restype = wintypes.BOOL

_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = LRESULT

_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostMessageW.restype = wintypes.BOOL

_user32.PostQuitMessage.argtypes = [ctypes.c_int]
_user32.PostQuitMessage.restype = None

_user32.CreatePopupMenu.argtypes = []
_user32.CreatePopupMenu.restype = wintypes.HMENU

_user32.DestroyMenu.argtypes = [wintypes.HMENU]
_user32.DestroyMenu.restype = wintypes.BOOL

_user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
_user32.AppendMenuW.restype = wintypes.BOOL

_user32.CheckMenuRadioItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT, wintypes.UINT, wintypes.UINT]
_user32.CheckMenuRadioItem.restype = wintypes.BOOL

_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL

_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL

_user32.TrackPopupMenuEx.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.LPVOID
]
_user32.TrackPopupMenuEx.restype = wintypes.BOOL

_user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
_user32.CreateIconIndirect.restype = wintypes.HICON

_user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE,
    wintypes.LPCWSTR,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
_user32.LoadImageW.restype = wintypes.HANDLE

_user32.DestroyIcon.argtypes = [wintypes.HICON]
_user32.DestroyIcon.restype = wintypes.BOOL

_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL

_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL

_shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
_shell32.Shell_NotifyIconW.restype = wintypes.BOOL

if hasattr(_shell32, "SetCurrentProcessExplicitAppUserModelID"):
    _shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
    _shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long

_gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
]
_gdi32.CreateDIBSection.restype = wintypes.HBITMAP

_gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, wintypes.LPVOID]
_gdi32.CreateBitmap.restype = wintypes.HBITMAP

_gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
_gdi32.DeleteObject.restype = wintypes.BOOL


def _dist_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def create_clock_icon(
    bg_rgb: tuple[int, int, int],
    *,
    badge_rgb: tuple[int, int, int] | None = None,
    size: int = 32,
) -> wintypes.HICON:
    """Create a crisp 32x32 ARGB clock HICON in memory (no external files or Pillow)."""
    pixels = bytearray(size * size * 4)
    cx = cy = (size - 1) / 2.0
    outer_r = size * 0.45
    ring_inner = size * 0.34
    ring_outer = size * 0.41
    r0, g0, b0 = bg_rgb

    for y in range(size):
        for x in range(size):
            dist = math.hypot(x - cx, y - cy)
            idx = (y * size + x) * 4

            alpha = max(0.0, min(1.0, outer_r + 0.7 - dist))
            if alpha <= 0.0:
                continue

            r, g, b = float(r0), float(g0), float(b0)

            if ring_inner - 0.8 <= dist <= ring_outer + 0.8:
                ring_cov = min(
                    max(0.0, min(1.0, dist - (ring_inner - 0.8))),
                    max(0.0, min(1.0, (ring_outer + 0.8) - dist)),
                )
                r = r * (1 - ring_cov) + 255.0 * ring_cov
                g = g * (1 - ring_cov) + 255.0 * ring_cov
                b = b * (1 - ring_cov) + 255.0 * ring_cov

            d_hand1 = _dist_to_segment(x, y, cx, cy, cx, cy - size * 0.24)
            d_hand2 = _dist_to_segment(x, y, cx, cy, cx + size * 0.19, cy + size * 0.08)
            hand_d = min(d_hand1, d_hand2)
            if hand_d < 1.65:
                hand_cov = max(0.0, min(1.0, 1.65 - hand_d))
                r = r * (1 - hand_cov) + 255.0 * hand_cov
                g = g * (1 - hand_cov) + 255.0 * hand_cov
                b = b * (1 - hand_cov) + 255.0 * hand_cov

            if badge_rgb is not None:
                bx, by = size * 0.78, size * 0.78
                bd = math.hypot(x - bx, y - by)
                if bd < size * 0.23:
                    br, bg, bb = badge_rgb
                    if bd < size * 0.16:
                        r, g, b, alpha = float(br), float(bg), float(bb), 1.0
                    else:
                        r, g, b, alpha = 255.0, 255.0, 255.0, max(alpha, max(0.0, min(1.0, size * 0.23 - bd)))

            a_byte = int(round(alpha * 255))
            pixels[idx] = int(round(b))
            pixels[idx + 1] = int(round(g))
            pixels[idx + 2] = int(round(r))
            pixels[idx + 3] = a_byte

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = size
    bmi.biHeight = -size
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = BI_RGB

    bits_ptr = ctypes.c_void_p()
    hbm_color = _gdi32.CreateDIBSection(None, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits_ptr), None, 0)
    if not hbm_color or not bits_ptr.value:
        raise OSError("CreateDIBSection failed")

    ctypes.memmove(bits_ptr.value, bytes(pixels), len(pixels))
    hbm_mask = _gdi32.CreateBitmap(size, size, 1, 1, None)

    info = ICONINFO()
    info.fIcon = True
    info.xHotspot = 0
    info.yHotspot = 0
    info.hbmMask = hbm_mask
    info.hbmColor = hbm_color

    hicon = _user32.CreateIconIndirect(ctypes.byref(info))
    _gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        _gdi32.DeleteObject(hbm_mask)
    if not hicon:
        raise OSError("CreateIconIndirect failed")
    return hicon


def load_app_icon(size: int = 0) -> wintypes.HICON | None:
    """Load the bundled app.ico file as a Win32 HICON, or return None if unavailable."""
    if not ICON_PATH.exists():
        return None
    flags = LR_LOADFROMFILE | (LR_DEFAULTSIZE if size <= 0 else 0)
    handle = _user32.LoadImageW(None, str(ICON_PATH), IMAGE_ICON, size, size, flags)
    return wintypes.HICON(handle) if handle else None


def _truncate(text: str, limit: int = 38) -> str:
    flat = text.replace("\r\n", " / ").replace("\n", " / ")
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


def _python_gui_exe() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return str(pythonw if pythonw.exists() else exe)


class TrayApp:
    """Windows taskbar notification-area icon and context menu controller."""

    CLASS_NAME = "ClipboardTimestampConverterTrayWindow"
    MUTEX_NAME = "Global\\ClipboardTimestampConverterSingleton"

    def __init__(self, watcher: ClipboardWatcher, config: AppConfig) -> None:
        self.watcher = watcher
        self.config = config
        self.hwnd: wintypes.HWND | None = None
        self._hinst = _kernel32.GetModuleHandleW(None)
        self._taskbar_created_msg = _user32.RegisterWindowMessageW("TaskbarCreated")
        self._wndproc = WNDPROC(self._window_proc)
        self._events: queue.Queue[tuple[str, str, str, int]] = queue.Queue()
        self._mutex: wintypes.HANDLE | None = None
        self._icon_added = False
        self._hotkey_registered = False

        self._icons: dict[str, wintypes.HICON] = {
            "auto": create_clock_icon((30, 120, 215)),
            "manual": create_clock_icon((196, 122, 24)),
            "ready": create_clock_icon((32, 152, 82), badge_rgb=(255, 220, 40)),
            "paused": create_clock_icon((115, 115, 115)),
        }

        self.watcher.on_event = self._enqueue_event

    def _enqueue_event(self, event_type: str, converted: str, original: str, count: int) -> None:
        self._events.put((event_type, converted, original, count))
        if self.hwnd:
            _user32.PostMessageW(self.hwnd, WM_APP_SYNC, 0, 0)

    def _current_icon(self) -> wintypes.HICON:
        if self.watcher.paused:
            return self._icons["paused"]
        if not self.watcher.auto_copy:
            if self.watcher.pending_converted is not None:
                return self._icons["ready"]
            return self._icons["manual"]
        return self._icons["auto"]

    def _current_tooltip(self) -> str:
        if self.watcher.paused:
            return "Timestamp Converter — Paused"
        mode = "Auto" if self.watcher.auto_copy else "Manual"
        out_map = {"replace": "Replace", "isolate": "Isolate", "prefix": "Prefix"}
        out = out_map.get(self.watcher.output_mode, "Replace")
        if not self.watcher.auto_copy and self.watcher.pending_converted:
            tip = f"Timestamp Ready (click to copy): {_truncate(self.watcher.pending_converted, 70)}"
        else:
            hk = f" · {self.config.hotkey}" if self.config.hotkey else ""
            tip = f"Timestamp Converter ({mode} · {out}{hk})"
        return tip[:127]

    def _make_nid(
        self,
        flags: int,
        *,
        info_title: str = "",
        info_text: str = "",
        is_error: bool = False,
    ) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = flags
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._current_icon()
        nid.szTip = self._current_tooltip()
        if info_text:
            nid.szInfoTitle = info_title[:63]
            nid.szInfo = info_text[:255]
            nid.dwInfoFlags = (NIIF_ERROR if is_error else NIIF_INFO) | NIIF_NOSOUND
        return nid

    def _add_tray_icon(self) -> None:
        nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        self._icon_added = bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _update_tray_icon(
        self,
        *,
        notify_title: str = "",
        notify_text: str = "",
        is_error: bool = False,
        force_notify: bool = False,
    ) -> None:
        if not self._icon_added:
            self._add_tray_icon()
            if not self._icon_added:
                return
        flags = NIF_ICON | NIF_TIP
        if notify_text and (self.config.notifications or force_notify):
            flags |= NIF_INFO
        nid = self._make_nid(flags, info_title=notify_title, info_text=notify_text, is_error=is_error)
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _remove_tray_icon(self) -> None:
        if self._icon_added and self.hwnd:
            nid = self._make_nid(0)
            _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._icon_added = False

    def _unregister_hotkey(self) -> None:
        if self._hotkey_registered and self.hwnd:
            _user32.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            self._hotkey_registered = False

    def _apply_hotkey(self, *, notify_on_fail: bool = False) -> bool:
        self._unregister_hotkey()
        if not self.hwnd or not self.config.hotkey:
            return True
        for key_id, _label, mods, vk in HOTKEY_OPTIONS:
            if key_id == self.config.hotkey and vk:
                ok = bool(_user32.RegisterHotKey(self.hwnd, HOTKEY_ID, mods, vk))
                self._hotkey_registered = ok
                if not ok and notify_on_fail:
                    self._update_tray_icon(
                        notify_title="Hotkey unavailable",
                        notify_text=f"Could not register {self.config.hotkey} (already in use by another app).",
                        is_error=True,
                        force_notify=True,
                    )
                return ok
        return False

    def _sync_config_and_save(self) -> None:
        self.config.auto_copy = self.watcher.auto_copy
        self.config.output_mode = self.watcher.output_mode
        self.config.output_format = self.watcher.output_format
        self.config.joiner = self.watcher.joiner
        self.config.strip_ext = self.watcher.strip_ext
        self.config.day_first = self.watcher.day_first
        self.config.convert_tz = self.watcher.convert_tz
        self.config.ignore_enabled = self.watcher.ignore_enabled
        self.config.ignore_apps = list(self.watcher.ignore_apps)
        self.config.save()

    def _reload_config_from_disk(self) -> None:
        fresh = AppConfig.load()
        self.config.output_mode = fresh.output_mode
        self.config.output_format = fresh.output_format
        self.config.recent_custom_formats = list(fresh.recent_custom_formats)
        self.config.joiner = fresh.joiner
        self.config.strip_ext = fresh.strip_ext
        self.config.day_first = fresh.day_first
        self.config.convert_tz = fresh.convert_tz
        self.config.ignore_enabled = fresh.ignore_enabled
        self.config.ignore_apps = list(fresh.ignore_apps)

        self.watcher.output_mode = fresh.output_mode
        self.watcher.output_format = fresh.output_format
        self.watcher.joiner = fresh.joiner
        self.watcher.strip_ext = fresh.strip_ext
        self.watcher.day_first = fresh.day_first
        self.watcher.convert_tz = fresh.convert_tz
        self.watcher.ignore_enabled = fresh.ignore_enabled
        self.watcher.ignore_apps = list(fresh.ignore_apps)
        self.watcher.recheck_current_clipboard()

    def _process_queued_events(self) -> None:
        while True:
            try:
                event_type, converted, _original, count = self._events.get_nowait()
            except queue.Empty:
                break

            preview = _truncate(converted, 120)
            if event_type == "converted":
                self._update_tray_icon(
                    notify_title=f"Converted {count} item(s)",
                    notify_text=preview,
                )
            elif event_type == "pending":
                hk = f" or press {self.config.hotkey}" if self.config.hotkey else ""
                self._update_tray_icon(
                    notify_title=f"Timestamp ready (click icon{hk})",
                    notify_text=preview,
                )
            elif event_type == "copied":
                self._update_tray_icon(
                    notify_title="Copied to clipboard",
                    notify_text=preview,
                )
            elif event_type == "undone":
                self._update_tray_icon(
                    notify_title="Restored original clipboard",
                    notify_text=preview,
                )
            elif event_type == "custom_format":
                self.watcher.output_format = converted
                self.config.record_custom_format(converted)
                self._sync_config_and_save()
                self.watcher.recheck_current_clipboard()
                self._update_tray_icon(
                    notify_title="Output format updated",
                    notify_text=f"Format set to {converted}",
                )
            elif event_type == "config_sync":
                self._reload_config_from_disk()
                self._update_tray_icon()
            else:
                self._update_tray_icon()

    def _launch_custom_format_prompt(self) -> None:
        def _worker() -> None:
            script = str(APP_DIR / "scratchpad_ui.py")
            try:
                proc = subprocess.run(
                    [sys.executable, script, "--custom-format", self.watcher.output_format],
                    capture_output=True,
                    text=True,
                    creationflags=CREATE_NO_WINDOW,
                )
            except OSError:
                return
            if proc.returncode == 0:
                chosen = proc.stdout.strip()
                if chosen:
                    self._enqueue_event("custom_format", chosen, chosen, 0)

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_scratchpad(self) -> None:
        def _worker() -> None:
            script = str(APP_DIR / "scratchpad_ui.py")
            try:
                proc = subprocess.Popen(
                    [_python_gui_exe(), script],
                    creationflags=CREATE_NO_WINDOW,
                )
                proc.wait()
                # If user clicked "Save as Default" in the scratchpad, sync settings back.
                self._enqueue_event("config_sync", "", "", 0)
            except OSError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _launch_ignore_apps_dialog(self) -> None:
        def _worker() -> None:
            script = str(APP_DIR / "scratchpad_ui.py")
            try:
                proc = subprocess.Popen(
                    [_python_gui_exe(), script, "--ignore-apps-dialog"],
                    creationflags=CREATE_NO_WINDOW,
                )
                proc.wait()
                if proc.returncode == 0:
                    self._enqueue_event("config_sync", "", "", 0)
            except OSError:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _on_hotkey_pressed(self) -> None:
        if not self.watcher.auto_copy and self.watcher.pending_converted is not None:
            self.watcher.copy_pending()
            return
        if not self.watcher.convert_now():
            self._update_tray_icon(
                notify_title="No timestamp found",
                notify_text="Current clipboard does not contain a convertible timestamp.",
            )

    def _show_context_menu(self) -> None:
        menu = _user32.CreatePopupMenu()
        if not menu:
            return

        format_submenu = _user32.CreatePopupMenu()
        join_submenu = _user32.CreatePopupMenu()
        dt_submenu = _user32.CreatePopupMenu()
        ignore_submenu = _user32.CreatePopupMenu()
        hotkey_submenu = _user32.CreatePopupMenu()
        history_submenu = _user32.CreatePopupMenu()

        try:
            # --- 1. Primary actions ---
            pending = self.watcher.pending_converted
            if pending is not None:
                _user32.AppendMenuW(
                    menu,
                    MF_STRING,
                    ID_COPY_PENDING,
                    f"Copy Converted: {_truncate(pending, 34)}",
                )
            hk_hint = f"\t{self.config.hotkey}" if self.config.hotkey else ""
            _user32.AppendMenuW(menu, MF_STRING, ID_CONVERT_NOW, f"Convert Current Clipboard Now{hk_hint}")
            undo_flags = MF_STRING if self.watcher.last_original is not None else (MF_STRING | MF_GRAYED)
            _user32.AppendMenuW(menu, undo_flags, ID_UNDO_LAST, "Undo Last Conversion")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            # --- 2. Automatic vs Manual mode ---
            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if self.watcher.auto_copy else 0),
                ID_MODE_AUTO,
                "Automatic Copy to Clipboard",
            )
            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if not self.watcher.auto_copy else 0),
                ID_MODE_MANUAL,
                "Manual Copy (Click Icon / Hotkey to Copy)",
            )
            _user32.CheckMenuRadioItem(
                menu,
                ID_MODE_AUTO,
                ID_MODE_MANUAL,
                ID_MODE_AUTO if self.watcher.auto_copy else ID_MODE_MANUAL,
                0,
            )
            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if self.watcher.paused else 0),
                ID_TOGGLE_PAUSE,
                "Pause Monitoring",
            )
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            # --- 3. Output mode & file-rename helper ---
            _user32.AppendMenuW(menu, MF_STRING, ID_OUTPUT_REPLACE, "Replace Timestamps in Text")
            _user32.AppendMenuW(menu, MF_STRING, ID_OUTPUT_ISOLATE, "Isolate Timestamps Only")
            _user32.AppendMenuW(menu, MF_STRING, ID_OUTPUT_PREFIX, "Prefix Filename with Timestamp")
            selected_output_id = {
                "replace": ID_OUTPUT_REPLACE,
                "isolate": ID_OUTPUT_ISOLATE,
                "prefix": ID_OUTPUT_PREFIX,
            }.get(self.watcher.output_mode, ID_OUTPUT_REPLACE)
            _user32.CheckMenuRadioItem(menu, ID_OUTPUT_REPLACE, ID_OUTPUT_PREFIX, selected_output_id, 0)

            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if self.watcher.strip_ext else 0),
                ID_TOGGLE_STRIP_EXT,
                "Strip File Extensions (Prefix Mode)",
            )

            # Output Format submenu
            presets = converter_mod.FORMAT_PRESETS
            matched_listed = False
            for idx, (fmt_val, label) in enumerate(presets):
                is_cur = self.watcher.output_format == fmt_val
                if is_cur:
                    matched_listed = True
                _user32.AppendMenuW(
                    format_submenu,
                    MF_STRING | (MF_CHECKED if is_cur else 0),
                    ID_FORMAT_BASE + idx,
                    label,
                )
            recent_custom = self.config.recent_custom_formats[:MAX_CUSTOM_FORMATS]
            if recent_custom:
                _user32.AppendMenuW(format_submenu, MF_SEPARATOR, 0, None)
                for idx, fmt_val in enumerate(recent_custom):
                    is_cur = self.watcher.output_format == fmt_val
                    if is_cur:
                        matched_listed = True
                    _user32.AppendMenuW(
                        format_submenu,
                        MF_STRING | (MF_CHECKED if is_cur else 0),
                        ID_RECENT_CUSTOM_FORMAT_BASE + idx,
                        fmt_val.replace("&", "&&"),
                    )
            _user32.AppendMenuW(format_submenu, MF_SEPARATOR, 0, None)
            custom_label = (
                f"Custom Format... ({self.watcher.output_format.replace('&', '&&')})"
                if not matched_listed
                else "Custom Format..."
            )
            _user32.AppendMenuW(
                format_submenu,
                MF_STRING | (MF_CHECKED if not matched_listed else 0),
                ID_CUSTOM_FORMAT,
                custom_label,
            )
            _user32.AppendMenuW(
                menu,
                MF_POPUP,
                format_submenu,
                f"Output Format ({self.watcher.output_format})",
            )

            # Multi-timestamp separator submenu
            for cmd_id, label, sep_val in JOIN_OPTIONS:
                _user32.AppendMenuW(
                    join_submenu,
                    MF_STRING | (MF_CHECKED if self.watcher.joiner == sep_val else 0),
                    cmd_id,
                    label,
                )
            _user32.AppendMenuW(menu, MF_POPUP, join_submenu, "Multi-Timestamp Separator")

            # Date & Time parsing options submenu
            _user32.AppendMenuW(
                dt_submenu,
                MF_STRING | (MF_CHECKED if self.watcher.day_first else 0),
                ID_TOGGLE_DAY_FIRST,
                "Day-First Ambiguous Dates (DD/MM)",
            )
            _user32.AppendMenuW(
                dt_submenu,
                MF_STRING | (MF_CHECKED if self.watcher.convert_tz else 0),
                ID_TOGGLE_CONVERT_TZ,
                "Convert Timezone Offsets to Local Time",
            )
            _user32.AppendMenuW(menu, MF_POPUP, dt_submenu, "Date && Time Options")

            # Ignore Apps Filter submenu
            _user32.AppendMenuW(
                ignore_submenu,
                MF_STRING | (MF_CHECKED if self.watcher.ignore_enabled else 0),
                ID_TOGGLE_IGNORE_ENABLED,
                "Enable App Ignore Filter",
            )
            _user32.AppendMenuW(ignore_submenu, MF_SEPARATOR, 0, None)

            last_app = self.watcher.last_source_app
            if last_app:
                matched_last = is_app_ignored(last_app, self.watcher.ignore_apps)
                _user32.AppendMenuW(
                    ignore_submenu,
                    MF_STRING | (MF_CHECKED if matched_last else 0),
                    ID_TOGGLE_IGNORE_LAST_APP,
                    f"Ignore Last App: {last_app.replace('&', '&&')}",
                )
            else:
                _user32.AppendMenuW(
                    ignore_submenu,
                    MF_STRING | MF_GRAYED,
                    0,
                    "(No external app copy detected yet)",
                )

            ignore_list = self.watcher.ignore_apps
            if ignore_list:
                _user32.AppendMenuW(ignore_submenu, MF_SEPARATOR, 0, None)
                _user32.AppendMenuW(
                    ignore_submenu,
                    MF_STRING | MF_GRAYED,
                    0,
                    "Active Wildcards (click to remove):",
                )
                for idx, pat in enumerate(ignore_list[:MAX_MENU_IGNORE_ITEMS]):
                    _user32.AppendMenuW(
                        ignore_submenu,
                        MF_STRING | MF_CHECKED,
                        ID_IGNORE_ITEM_BASE + idx,
                        pat.replace("&", "&&"),
                    )
                if len(ignore_list) > MAX_MENU_IGNORE_ITEMS:
                    _user32.AppendMenuW(
                        ignore_submenu,
                        MF_STRING | MF_GRAYED,
                        0,
                        f"... +{len(ignore_list) - MAX_MENU_IGNORE_ITEMS} more",
                    )

            _user32.AppendMenuW(ignore_submenu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(ignore_submenu, MF_STRING, ID_EDIT_IGNORE_APPS, "Edit Ignore Wildcards...")
            clear_ignore_flags = MF_STRING if ignore_list else (MF_STRING | MF_GRAYED)
            _user32.AppendMenuW(ignore_submenu, clear_ignore_flags, ID_CLEAR_IGNORE_APPS, "Clear Ignore List")

            if not self.watcher.ignore_enabled and ignore_list:
                ignore_title = "Ignore Apps Filter (Paused)"
            elif ignore_list:
                ignore_title = f"Ignore Apps Filter ({len(ignore_list)})"
            else:
                ignore_title = "Ignore Apps Filter"
            _user32.AppendMenuW(menu, MF_POPUP, ignore_submenu, ignore_title)
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            # --- 4. Quick tools & history ---
            _user32.AppendMenuW(
                menu,
                MF_STRING,
                ID_COPY_NOW_TS,
                f"Copy Current Time ({self.watcher.output_format})",
            )
            _user32.AppendMenuW(menu, MF_STRING, ID_OPEN_SCRATCHPAD, "Quick Test / Scratchpad...")

            history = self.watcher.get_history()
            if history:
                for i, (converted, _orig) in enumerate(history):
                    _user32.AppendMenuW(
                        history_submenu,
                        MF_STRING,
                        ID_HISTORY_BASE + i,
                        _truncate(converted, 40),
                    )
                _user32.AppendMenuW(history_submenu, MF_SEPARATOR, 0, None)
                _user32.AppendMenuW(history_submenu, MF_STRING, ID_CLEAR_HISTORY, "Clear History")
            else:
                _user32.AppendMenuW(history_submenu, MF_STRING | MF_GRAYED, 0, "(No conversions yet)")
            _user32.AppendMenuW(menu, MF_POPUP, history_submenu, "Recent Conversions")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            # --- 5. Global Hotkey & App Preferences ---
            for idx, (hk_val, label, _mods, _vk) in enumerate(HOTKEY_OPTIONS):
                _user32.AppendMenuW(
                    hotkey_submenu,
                    MF_STRING | (MF_CHECKED if self.config.hotkey == hk_val else 0),
                    ID_HOTKEY_BASE + idx,
                    label,
                )
            hk_title = f"Global Hotkey ({self.config.hotkey or 'Off'})"
            _user32.AppendMenuW(menu, MF_POPUP, hotkey_submenu, hk_title)

            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if self.config.notifications else 0),
                ID_TOGGLE_NOTIFY,
                "Show Notifications",
            )
            _user32.AppendMenuW(
                menu,
                MF_STRING | (MF_CHECKED if is_startup_enabled() else 0),
                ID_TOGGLE_STARTUP,
                "Launch on Windows Startup",
            )
            _user32.AppendMenuW(menu, MF_STRING, ID_EDIT_PATTERNS, "Edit Regex Patterns (converter.py)")
            _user32.AppendMenuW(menu, MF_STRING, ID_RELOAD_PATTERNS, "Reload Regex Patterns")
            _user32.AppendMenuW(menu, MF_STRING, ID_OPEN_FOLDER, "Open App Folder")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)

            # --- 6. Quit ---
            _user32.AppendMenuW(menu, MF_STRING, ID_QUIT, "Quit")

            pt = wintypes.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            _user32.SetForegroundWindow(self.hwnd)
            _user32.TrackPopupMenuEx(
                menu,
                TPM_LEFTALIGN | TPM_BOTTOMALIGN | TPM_RIGHTBUTTON,
                pt.x,
                pt.y,
                self.hwnd,
                None,
            )
            _user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            _user32.DestroyMenu(menu)

    def _handle_command(self, cmd_id: int) -> None:
        if cmd_id == ID_COPY_PENDING:
            self.watcher.copy_pending()
        elif cmd_id == ID_CONVERT_NOW:
            if not self.watcher.convert_now():
                self._update_tray_icon(
                    notify_title="No timestamp found",
                    notify_text="Current clipboard does not contain a convertible timestamp.",
                )
        elif cmd_id == ID_UNDO_LAST:
            self.watcher.undo_last()
        elif cmd_id == ID_MODE_AUTO:
            self.watcher.auto_copy = True
            self.watcher.clear_pending()
            self._sync_config_and_save()
            self._update_tray_icon()
        elif cmd_id == ID_MODE_MANUAL:
            self.watcher.auto_copy = False
            self._sync_config_and_save()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_PAUSE:
            self.watcher.paused = not self.watcher.paused
            self._update_tray_icon()
        elif cmd_id in (ID_OUTPUT_REPLACE, ID_OUTPUT_ISOLATE, ID_OUTPUT_PREFIX):
            self.watcher.output_mode = {
                ID_OUTPUT_REPLACE: "replace",
                ID_OUTPUT_ISOLATE: "isolate",
                ID_OUTPUT_PREFIX: "prefix",
            }[cmd_id]
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_STRIP_EXT:
            self.watcher.strip_ext = not self.watcher.strip_ext
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif ID_FORMAT_BASE <= cmd_id < ID_FORMAT_BASE + len(converter_mod.FORMAT_PRESETS):
            fmt_val = converter_mod.FORMAT_PRESETS[cmd_id - ID_FORMAT_BASE][0]
            self.watcher.output_format = fmt_val
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif ID_RECENT_CUSTOM_FORMAT_BASE <= cmd_id < ID_RECENT_CUSTOM_FORMAT_BASE + MAX_CUSTOM_FORMATS:
            idx = cmd_id - ID_RECENT_CUSTOM_FORMAT_BASE
            if 0 <= idx < len(self.config.recent_custom_formats):
                fmt_val = self.config.recent_custom_formats[idx]
                self.watcher.output_format = fmt_val
                self.config.record_custom_format(fmt_val)
                self._sync_config_and_save()
                self.watcher.recheck_current_clipboard()
                self._update_tray_icon()
        elif cmd_id == ID_CUSTOM_FORMAT:
            self._launch_custom_format_prompt()
        elif cmd_id in {opt[0] for opt in JOIN_OPTIONS}:
            for opt_id, _label, sep_val in JOIN_OPTIONS:
                if opt_id == cmd_id:
                    self.watcher.joiner = sep_val
                    break
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_DAY_FIRST:
            self.watcher.day_first = not self.watcher.day_first
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_CONVERT_TZ:
            self.watcher.convert_tz = not self.watcher.convert_tz
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_IGNORE_ENABLED:
            self.watcher.ignore_enabled = not self.watcher.ignore_enabled
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_IGNORE_LAST_APP:
            last_app = self.watcher.last_source_app
            if last_app:
                if is_app_ignored(last_app, self.watcher.ignore_apps):
                    self.watcher.ignore_apps = [
                        p for p in self.watcher.ignore_apps if not is_app_ignored(last_app, [p])
                    ]
                else:
                    self.watcher.ignore_apps.append(last_app)
                self.watcher.ignore_enabled = True
                self._sync_config_and_save()
                self.watcher.recheck_current_clipboard()
                self._update_tray_icon()
        elif cmd_id == ID_EDIT_IGNORE_APPS:
            self._launch_ignore_apps_dialog()
        elif cmd_id == ID_CLEAR_IGNORE_APPS:
            self.watcher.ignore_apps.clear()
            self._sync_config_and_save()
            self.watcher.recheck_current_clipboard()
            self._update_tray_icon()
        elif ID_IGNORE_ITEM_BASE <= cmd_id < ID_IGNORE_ITEM_BASE + MAX_MENU_IGNORE_ITEMS:
            idx = cmd_id - ID_IGNORE_ITEM_BASE
            if 0 <= idx < len(self.watcher.ignore_apps):
                del self.watcher.ignore_apps[idx]
                self._sync_config_and_save()
                self.watcher.recheck_current_clipboard()
                self._update_tray_icon()
        elif cmd_id == ID_COPY_NOW_TS:
            self.watcher.copy_current_time()
        elif cmd_id == ID_OPEN_SCRATCHPAD:
            self._launch_scratchpad()
        elif ID_HOTKEY_BASE <= cmd_id < ID_HOTKEY_BASE + len(HOTKEY_OPTIONS):
            self.config.hotkey = HOTKEY_OPTIONS[cmd_id - ID_HOTKEY_BASE][0]
            self.config.save()
            self._apply_hotkey(notify_on_fail=True)
            self._update_tray_icon()
        elif cmd_id == ID_TOGGLE_NOTIFY:
            self.config.notifications = not self.config.notifications
            self.config.save()
        elif cmd_id == ID_TOGGLE_STARTUP:
            set_startup_enabled(not is_startup_enabled())
        elif cmd_id == ID_EDIT_PATTERNS:
            target = APP_DIR / "converter.py"
            if target.exists():
                os.startfile(str(target))  # type: ignore[attr-defined]
        elif cmd_id == ID_RELOAD_PATTERNS:
            ok, msg = self.watcher.reload_patterns()
            if ok:
                self.watcher.recheck_current_clipboard()
            self._update_tray_icon(
                notify_title="Patterns reloaded" if ok else "Pattern reload failed",
                notify_text=msg,
                is_error=not ok,
                force_notify=True,
            )
        elif cmd_id == ID_OPEN_FOLDER:
            os.startfile(str(APP_DIR))  # type: ignore[attr-defined]
        elif cmd_id == ID_CLEAR_HISTORY:
            self.watcher.clear_history()
        elif ID_HISTORY_BASE <= cmd_id < ID_HISTORY_BASE + 50:
            idx = cmd_id - ID_HISTORY_BASE
            history = self.watcher.get_history()
            if 0 <= idx < len(history):
                self.watcher.copy_text_raw(history[idx][0])
        elif cmd_id == ID_QUIT:
            self.watcher.stop()
            if self.hwnd:
                _user32.DestroyWindow(self.hwnd)

    def _window_proc(
        self,
        hwnd: wintypes.HWND,
        msg: wintypes.UINT,
        wparam: wintypes.WPARAM,
        lparam: wintypes.LPARAM,
    ) -> int:
        if msg == WM_TRAYICON:
            event = lparam & 0xFFFF
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_context_menu()
                return 0
            if event == WM_LBUTTONUP:
                if not self.watcher.auto_copy and self.watcher.pending_converted is not None:
                    self.watcher.copy_pending()
                else:
                    self._show_context_menu()
                return 0
        elif msg == WM_COMMAND:
            self._handle_command(wparam & 0xFFFF)
            return 0
        elif msg == WM_HOTKEY and wparam == HOTKEY_ID:
            self._on_hotkey_pressed()
            return 0
        elif msg == WM_APP_SYNC:
            self._process_queued_events()
            return 0
        elif msg == self._taskbar_created_msg and self._taskbar_created_msg != 0:
            self._add_tray_icon()
            return 0
        elif msg == WM_DESTROY:
            self._unregister_hotkey()
            self._remove_tray_icon()
            _user32.PostQuitMessage(0)
            return 0
        return int(_user32.DefWindowProcW(hwnd, msg, wparam, lparam))

    def run(self) -> int:
        try:
            _shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
        except Exception:
            pass

        ERROR_ALREADY_EXISTS = 183
        self._mutex = _kernel32.CreateMutexW(None, False, self.MUTEX_NAME)
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            if self._mutex:
                _kernel32.CloseHandle(self._mutex)
                self._mutex = None
            return 0

        app_icon_lg = load_app_icon(32)
        app_icon_sm = load_app_icon(16)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = self._hinst
        wc.hIcon = app_icon_lg or self._icons["auto"]
        wc.hIconSm = app_icon_sm or self._icons["auto"]
        wc.lpszClassName = self.CLASS_NAME
        _user32.RegisterClassExW(ctypes.byref(wc))

        self.hwnd = _user32.CreateWindowExW(
            0,
            self.CLASS_NAME,
            "Clipboard Timestamp Converter",
            0,
            0, 0, 0, 0,
            None,
            None,
            self._hinst,
            None,
        )
        if not self.hwnd:
            if app_icon_lg:
                _user32.DestroyIcon(app_icon_lg)
            if app_icon_sm:
                _user32.DestroyIcon(app_icon_sm)
            return 1

        self._add_tray_icon()
        self._apply_hotkey(notify_on_fail=False)

        worker = threading.Thread(target=self.watcher.run, daemon=True)
        worker.start()

        msg = wintypes.MSG()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self.watcher.stop()
            self._unregister_hotkey()
            self._remove_tray_icon()
            worker.join(timeout=2.0)
            for hicon in self._icons.values():
                _user32.DestroyIcon(hicon)
            self._icons.clear()
            if app_icon_lg:
                _user32.DestroyIcon(app_icon_lg)
            if app_icon_sm:
                _user32.DestroyIcon(app_icon_sm)
            _user32.UnregisterClassW(self.CLASS_NAME, self._hinst)
            if self._mutex:
                _kernel32.CloseHandle(self._mutex)
                self._mutex = None
        return 0
