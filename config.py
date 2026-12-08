"""Persistent JSON configuration and Windows Startup shortcut helper."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from converter import DEFAULT_OUTPUT_FORMAT, FORMAT_PRESETS

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "config.json"
ICON_PATH = APP_DIR / "app.ico"
LAUNCHER_PATH = APP_DIR / "ClipboardTimestampConverter.exe"
STARTUP_SCRIPT_NAME = "ClipboardTimestampConverter.vbs"
VALID_OUTPUT_MODES = ("replace", "isolate", "prefix")
MAX_CUSTOM_FORMATS = 5
_PRESET_FORMATS = frozenset(fmt for fmt, _label in FORMAT_PRESETS)


def _clean_custom_formats(raw_formats: object) -> list[str]:
    if not isinstance(raw_formats, list):
        return []
    cleaned: list[str] = []
    for item in raw_formats:
        if not isinstance(item, str):
            continue
        fmt = item.strip()
        if not fmt or fmt in _PRESET_FORMATS or fmt in cleaned:
            continue
        cleaned.append(fmt)
        if len(cleaned) >= MAX_CUSTOM_FORMATS:
            break
    return cleaned


def clean_ignore_apps(raw_patterns: object) -> list[str]:
    """Normalize a list or newline-separated string of wildcard app patterns."""
    if isinstance(raw_patterns, str):
        items = raw_patterns.splitlines()
    elif isinstance(raw_patterns, list):
        items = [x for x in raw_patterns if isinstance(x, str)]
    else:
        return []

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in items:
        pat = item.strip()
        if not pat:
            continue
        key = pat.lower()
        if key in seen_lower:
            continue
        seen_lower.add(key)
        cleaned.append(pat)
    return cleaned


@dataclass
class AppConfig:
    auto_copy: bool = True
    output_mode: str = "replace"  # "replace" | "isolate" | "prefix"
    output_format: str = DEFAULT_OUTPUT_FORMAT
    recent_custom_formats: list[str] = field(default_factory=list)
    joiner: str = "\n"
    strip_ext: bool = False
    day_first: bool = False
    convert_tz: bool = False
    ignore_enabled: bool = True
    ignore_apps: list[str] = field(default_factory=list)
    notifications: bool = True
    hotkey: str = "Ctrl+Shift+T"  # "" to disable
    interval: float = 0.15

    @property
    def isolate(self) -> bool:
        return self.output_mode == "isolate"

    def record_custom_format(self, fmt: str) -> None:
        """Remember *fmt* as the most recent custom format (capped at MAX_CUSTOM_FORMATS)."""
        cleaned = fmt.strip()
        if not cleaned or cleaned in _PRESET_FORMATS:
            return
        self.recent_custom_formats = [f for f in self.recent_custom_formats if f != cleaned]
        self.recent_custom_formats.insert(0, cleaned)
        del self.recent_custom_formats[MAX_CUSTOM_FORMATS:]

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(data, dict):
            return cls()

        defaults = cls()
        raw_mode = data.get("output_mode")
        if raw_mode in VALID_OUTPUT_MODES:
            output_mode = raw_mode
        elif data.get("isolate"):
            # Backwards compatibility with older config.json
            output_mode = "isolate"
        else:
            output_mode = defaults.output_mode

        output_format = str(data.get("output_format", defaults.output_format)).strip() or DEFAULT_OUTPUT_FORMAT
        recent_custom = _clean_custom_formats(data.get("recent_custom_formats"))
        if output_format not in _PRESET_FORMATS and output_format not in recent_custom:
            recent_custom.insert(0, output_format)
            del recent_custom[MAX_CUSTOM_FORMATS:]

        return cls(
            auto_copy=bool(data.get("auto_copy", defaults.auto_copy)),
            output_mode=output_mode,
            output_format=output_format,
            recent_custom_formats=recent_custom,
            joiner=str(data.get("joiner", defaults.joiner)),
            strip_ext=bool(data.get("strip_ext", defaults.strip_ext)),
            day_first=bool(data.get("day_first", defaults.day_first)),
            convert_tz=bool(data.get("convert_tz", defaults.convert_tz)),
            ignore_enabled=bool(data.get("ignore_enabled", defaults.ignore_enabled)),
            ignore_apps=clean_ignore_apps(data.get("ignore_apps")),
            notifications=bool(data.get("notifications", defaults.notifications)),
            hotkey=str(data.get("hotkey", defaults.hotkey)),
            interval=max(0.05, float(data.get("interval", defaults.interval))),
        )

    def save(self, path: Path = CONFIG_PATH) -> None:
        try:
            path.write_text(
                json.dumps(asdict(self), indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass


def get_startup_folder() -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def get_startup_script_path() -> Path | None:
    folder = get_startup_folder()
    return folder / STARTUP_SCRIPT_NAME if folder else None


def is_startup_enabled() -> bool:
    path = get_startup_script_path()
    return bool(path and path.exists())


def set_startup_enabled(enabled: bool) -> bool:
    """Create or remove a silent VBScript launcher in the Windows Startup folder."""
    path = get_startup_script_path()
    if path is None:
        return False

    if not enabled:
        try:
            if path.exists():
                path.unlink()
            return True
        except OSError:
            return False

    python_exe = Path(sys.executable)
    pythonw = python_exe.with_name("pythonw.exe")
    runner = str(pythonw if pythonw.exists() else python_exe)
    watcher_script = str(APP_DIR / "watcher.py")
    vbs = (
        "' Auto-generated by Clipboard Timestamp Converter\r\n"
        'Set shell = CreateObject("WScript.Shell")\r\n'
        f'shell.Run """{runner}"" ""{watcher_script}""", 0, False\r\n'
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(vbs, encoding="utf-8")
        return True
    except OSError:
        return False
