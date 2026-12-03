"""Clipboard Timestamp Converter — watches the Windows clipboard and reformats timestamps.

Runs by default as a Windows taskbar notification-area (system tray) icon with a
right-click configuration menu. Also supports console, one-shot, and dry-run modes.
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib
import os
import threading
from datetime import datetime
from typing import Callable

import converter as converter_mod
from clipboard_win import (
    get_clipboard_sequence_number,
    get_clipboard_source_app,
    get_clipboard_text,
    set_clipboard_text,
)
from config import AppConfig, clean_ignore_apps

EventCallback = Callable[[str, str, str, int], None]


def is_app_ignored(source_app: str | None, ignore_patterns: list[str] | str | None) -> bool:
    """Return True if *source_app* matches any newline/list wildcard pattern."""
    if not source_app:
        return False
    patterns = clean_ignore_apps(ignore_patterns)
    if not patterns:
        return False

    exe_name = os.path.basename(source_app.strip()).lower()
    if not exe_name:
        return False
    stem = exe_name[:-4] if exe_name.endswith(".exe") else exe_name

    for raw_pat in patterns:
        pat = raw_pat.lower()
        pat_stem = pat[:-4] if pat.endswith(".exe") else pat
        if (
            fnmatch.fnmatchcase(exe_name, pat)
            or fnmatch.fnmatchcase(stem, pat)
            or fnmatch.fnmatchcase(stem, pat_stem)
        ):
            return True
    return False


def _preview(text: str, limit: int = 80) -> str:
    flat = text.replace("\r\n", "\\n").replace("\n", "\\n")
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."


class ClipboardWatcher:
    MAX_HISTORY = 10

    def __init__(
        self,
        *,
        interval: float = 0.15,
        auto_copy: bool = True,
        output_mode: str | None = None,
        output_format: str = converter_mod.DEFAULT_OUTPUT_FORMAT,
        day_first: bool = False,
        convert_tz: bool = False,
        isolate: bool = False,
        joiner: str = "\n",
        strip_ext: bool = False,
        ignore_enabled: bool = True,
        ignore_apps: list[str] | str | None = None,
        quiet: bool = False,
        on_event: EventCallback | None = None,
    ) -> None:
        self.interval = max(0.05, interval)
        self.auto_copy = auto_copy
        self.output_mode = output_mode if output_mode is not None else ("isolate" if isolate else "replace")
        self.output_format = output_format or converter_mod.DEFAULT_OUTPUT_FORMAT
        self.day_first = day_first
        self.convert_tz = convert_tz
        self.joiner = joiner
        self.strip_ext = strip_ext
        self.ignore_enabled = ignore_enabled
        self.ignore_apps: list[str] = clean_ignore_apps(ignore_apps)
        self.quiet = quiet
        self.on_event = on_event

        self.paused = False
        self._stop_event = threading.Event()
        self._lock = threading.RLock()
        self._last_seq: int | None = None
        self._last_written: str | None = None
        self.last_source_app: str | None = None

        # Pending conversion (used in Manual mode)
        self.pending_converted: str | None = None
        self.pending_original: str | None = None
        self.pending_count: int = 0

        # Undo & history state
        self.last_original: str | None = None
        self.last_converted: str | None = None
        self._history: list[tuple[str, str]] = []

    @property
    def isolate(self) -> bool:
        return self.output_mode == "isolate"

    @isolate.setter
    def isolate(self, value: bool) -> None:
        self.output_mode = "isolate" if value else "replace"

    def stop(self) -> None:
        self._stop_event.set()

    def reload_patterns(self) -> tuple[bool, str]:
        """Hot-reload ``converter.py`` without restarting the app."""
        with self._lock:
            try:
                importlib.reload(converter_mod)
            except Exception as exc:
                return False, str(exc)
            count = len(converter_mod.PATTERNS)
            return True, f"Loaded {count} regex patterns from converter.py"

    def _emit(self, event_type: str, converted: str = "", original: str = "", count: int = 0) -> None:
        if self.on_event is not None:
            self.on_event(event_type, converted, original, count)

    def _record_history(self, converted: str, original: str) -> None:
        self._history = [(c, o) for c, o in self._history if c != converted]
        self._history.insert(0, (converted, original))
        del self._history[self.MAX_HISTORY :]

    def get_history(self) -> list[tuple[str, str]]:
        with self._lock:
            return list(self._history)

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()

    def clear_pending(self) -> None:
        with self._lock:
            self.pending_converted = None
            self.pending_original = None
            self.pending_count = 0

    def _write_clipboard(self, text: str) -> bool:
        if set_clipboard_text(text):
            self._last_written = text
            self._last_seq = get_clipboard_sequence_number()
            return True
        return False

    def copy_text_raw(self, text: str) -> bool:
        """Copy *text* directly to the clipboard without triggering re-conversion."""
        with self._lock:
            if self._write_clipboard(text):
                self._emit("copied", text, text, 1)
                return True
            return False

    def copy_current_time(self) -> str | None:
        """Copy the current local timestamp formatted using the active output format."""
        now_ts = converter_mod.format_datetime(datetime.now(), self.output_format)
        with self._lock:
            if self._write_clipboard(now_ts):
                self._record_history(now_ts, now_ts)
                self._emit("copied", now_ts, now_ts, 1)
                return now_ts
            return None

    def copy_pending(self) -> bool:
        """Copy the pending manual conversion back to the clipboard."""
        with self._lock:
            if self.pending_converted is None or self.pending_original is None:
                return False
            converted = self.pending_converted
            original = self.pending_original
            count = self.pending_count
            if not self._write_clipboard(converted):
                return False
            self.last_original = original
            self.last_converted = converted
            self._record_history(converted, original)
            self.pending_converted = None
            self.pending_original = None
            self.pending_count = 0
            self._emit("copied", converted, original, count)
            return True

    def undo_last(self) -> bool:
        """Restore the clipboard to the text before the most recent conversion."""
        with self._lock:
            if self.last_original is None:
                return False
            original = self.last_original
            if not self._write_clipboard(original):
                return False
            self.last_original = None
            self.last_converted = None
            self._emit("undone", original, original, 0)
            return True

    def convert_now(self) -> bool:
        """Force-convert the current clipboard text immediately and copy it back."""
        return self.process_clipboard_once(force_copy=True, ignore_last_written=True)

    def recheck_current_clipboard(self) -> None:
        """Re-evaluate the current clipboard in manual mode after a settings change."""
        if not self.auto_copy and not self.paused:
            self.process_clipboard_once(force_copy=False, ignore_last_written=True)

    def process_clipboard_once(
        self,
        *,
        force_copy: bool = False,
        ignore_last_written: bool = False,
    ) -> bool:
        """Inspect clipboard; convert and either auto-copy or stage as pending."""
        with self._lock:
            text = get_clipboard_text()
            if text is None:
                return False
            if not ignore_last_written and text == self._last_written:
                return False

            detected_app = get_clipboard_source_app()
            if not ignore_last_written and detected_app:
                self.last_source_app = detected_app
            effective_app = detected_app or self.last_source_app

            if not force_copy and self.ignore_enabled and is_app_ignored(effective_app, self.ignore_apps):
                if not self.auto_copy:
                    self.clear_pending()
                    self._emit("idle")
                if not self.quiet:
                    now = datetime.now().strftime("%H:%M:%S")
                    print(f"[{now}] Ignored clipboard copy from {effective_app}", flush=True)
                return False

            result = converter_mod.convert_timestamps(
                text,
                day_first=self.day_first,
                convert_tz=self.convert_tz,
                output_mode=self.output_mode,
                output_format=self.output_format,
                joiner=self.joiner,
                strip_ext=self.strip_ext,
            )
            if result.replacements == 0 or result.converted_text == text:
                if not self.auto_copy and not force_copy:
                    self.clear_pending()
                    self._emit("idle")
                return False

            should_copy = force_copy or self.auto_copy
            if should_copy:
                if not self._write_clipboard(result.converted_text):
                    return False
                self.last_original = text
                self.last_converted = result.converted_text
                self._record_history(result.converted_text, text)
                self.clear_pending()
                if not self.quiet:
                    now = datetime.now().strftime("%H:%M:%S")
                    action = {"isolate": "Isolated", "prefix": "Prefixed"}.get(self.output_mode, "Converted")
                    print(
                        f"[{now}] {action} {result.replacements} item(s):\n"
                        f"  before: {_preview(text)}\n"
                        f"  after:  {_preview(result.converted_text)}",
                        flush=True,
                    )
                self._emit("converted", result.converted_text, text, result.replacements)
                return True

            # Manual mode: stage result without touching clipboard
            self.pending_converted = result.converted_text
            self.pending_original = text
            self.pending_count = result.replacements
            if not self.quiet:
                now = datetime.now().strftime("%H:%M:%S")
                print(
                    f"[{now}] Pending {result.replacements} item(s) (manual mode):\n"
                    f"  before: {_preview(text)}\n"
                    f"  ready:  {_preview(result.converted_text)}",
                    flush=True,
                )
            self._emit("pending", result.converted_text, text, result.replacements)
            return True

    def run(self) -> None:
        self._last_seq = get_clipboard_sequence_number()
        if not self.quiet:
            copy_mode = "auto-copy" if self.auto_copy else "manual copy"
            print(
                f"Clipboard Timestamp Converter is running (format: {self.output_format}, "
                f"{copy_mode}, mode: {self.output_mode}).\n"
                "Press Ctrl+C to stop.",
                flush=True,
            )

        while not self._stop_event.is_set():
            if not self.paused:
                seq = get_clipboard_sequence_number()
                if seq != self._last_seq:
                    self._last_seq = seq
                    self.process_clipboard_once()
            self._stop_event.wait(self.interval)


def _decode_joiner(value: str) -> str:
    return value.replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Monitor the Windows clipboard and reformat timestamps."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=None,
        help="Clipboard check interval in seconds (default from config.json or 0.15).",
    )
    copy_group = parser.add_mutually_exclusive_group()
    copy_group.add_argument(
        "--auto",
        action="store_true",
        help="Automatically copy converted timestamps back to the clipboard.",
    )
    copy_group.add_argument(
        "--manual",
        action="store_true",
        help="Manual mode: detect timestamps and wait for tray click / hotkey / menu action to copy.",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "-i",
        "--isolate",
        action="store_true",
        default=None,
        help="Output only the extracted formatted timestamp(s), discarding surrounding text.",
    )
    mode_group.add_argument(
        "--prefix",
        action="store_true",
        default=None,
        help="File-rename helper: move each line's timestamp to the front of the filename.",
    )
    parser.add_argument(
        "--format",
        dest="output_format",
        default=None,
        metavar="FMT",
        help="Output timestamp format (e.g. yyyy.MM.dd-HH.mm, yyyy-MM-dd HH:mm).",
    )
    parser.add_argument(
        "--strip-ext",
        action="store_true",
        default=None,
        help="In --prefix mode, strip file extensions from renamed filenames.",
    )
    parser.add_argument(
        "--day-first",
        action="store_true",
        default=None,
        help="Interpret ambiguous numeric dates like 05/06/2026 as DD/MM/YYYY instead of MM/DD/YYYY.",
    )
    parser.add_argument(
        "--convert-tz",
        action="store_true",
        default=None,
        help="Convert timestamps with timezone offsets (e.g. Z or +02:00) to local time.",
    )
    parser.add_argument(
        "--join",
        default=None,
        metavar="SEP",
        help="Separator between multiple timestamps in --isolate mode (default: newline; supports \\n, \\t).",
    )
    parser.add_argument(
        "--ignore-app",
        action="append",
        dest="ignore_apps",
        default=None,
        metavar="PATTERN",
        help="Wildcard app pattern to ignore (repeatable or \\n-separated, e.g. 'excel*').",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Convert the current clipboard contents once and exit.",
    )
    parser.add_argument(
        "--test",
        metavar="TEXT",
        help="Test conversion on TEXT and print the result without touching the clipboard.",
    )
    parser.add_argument(
        "--tray",
        action="store_true",
        help="Run as a Windows taskbar notification-area icon (this is the default).",
    )
    parser.add_argument(
        "--console",
        action="store_true",
        help="Run in console mode without a taskbar icon.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress console log messages.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = AppConfig.load()

    if args.test is not None:
        mode = "isolate" if args.isolate else ("prefix" if args.prefix else "replace")
        result = converter_mod.convert_timestamps(
            args.test,
            day_first=bool(args.day_first),
            convert_tz=bool(args.convert_tz),
            output_mode=mode,
            output_format=args.output_format or converter_mod.DEFAULT_OUTPUT_FORMAT,
            joiner=_decode_joiner(args.join) if args.join is not None else "\n",
            strip_ext=bool(args.strip_ext),
        )
        print(result.converted_text)
        return 0

    if args.auto:
        config.auto_copy = True
    elif args.manual:
        config.auto_copy = False
    if args.isolate:
        config.output_mode = "isolate"
    elif args.prefix:
        config.output_mode = "prefix"
    if args.output_format is not None:
        config.output_format = args.output_format
        config.record_custom_format(config.output_format)
    if args.strip_ext is not None:
        config.strip_ext = args.strip_ext
    if args.day_first is not None:
        config.day_first = args.day_first
    if args.convert_tz is not None:
        config.convert_tz = args.convert_tz
    if args.join is not None:
        config.joiner = _decode_joiner(args.join)
    if args.ignore_apps is not None:
        raw_joined = "\n".join(p.replace("\\n", "\n") for p in args.ignore_apps)
        config.ignore_apps = clean_ignore_apps(raw_joined)
        config.ignore_enabled = True
    if args.interval is not None:
        config.interval = max(0.05, args.interval)

    watcher = ClipboardWatcher(
        interval=config.interval,
        auto_copy=config.auto_copy,
        output_mode=config.output_mode,
        output_format=config.output_format,
        day_first=config.day_first,
        convert_tz=config.convert_tz,
        joiner=config.joiner,
        strip_ext=config.strip_ext,
        ignore_enabled=config.ignore_enabled,
        ignore_apps=config.ignore_apps,
        quiet=args.quiet or (not args.console and not args.once),
    )

    if args.once:
        watcher.process_clipboard_once(force_copy=True)
        return 0

    if args.console:
        try:
            watcher.run()
        except KeyboardInterrupt:
            watcher.stop()
            if not args.quiet:
                print("\nStopped.")
        return 0

    from tray_win import TrayApp

    return TrayApp(watcher, config).run()


if __name__ == "__main__":
    raise SystemExit(main())
