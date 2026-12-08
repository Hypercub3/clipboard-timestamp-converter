"""Unit tests for config persistence, auto/manual watcher modes, and Win32 tray icon creation."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import clipboard_win
import watcher as watcher_mod
from config import ICON_PATH, LAUNCHER_PATH, MAX_CUSTOM_FORMATS, AppConfig
from tray_win import (
    ID_CLEAR_IGNORE_APPS,
    ID_IGNORE_ITEM_BASE,
    ID_RECENT_CUSTOM_FORMAT_BASE,
    ID_TOGGLE_IGNORE_ENABLED,
    ID_TOGGLE_IGNORE_LAST_APP,
    TrayApp,
    _user32,
    create_clock_icon,
    load_app_icon,
)


class FakeClipboard:
    def __init__(self, initial: str = "") -> None:
        self.text: str | None = initial
        self.seq: int = 1

    def get_text(self) -> str | None:
        return self.text

    def set_text(self, value: str) -> bool:
        self.text = value
        self.seq += 1
        return True

    def get_seq(self) -> int:
        return self.seq


class TestConfigAndWatcher(unittest.TestCase):
    def test_config_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            original = AppConfig(
                auto_copy=False,
                output_mode="prefix",
                output_format="yyyy-MM-dd HH:mm",
                recent_custom_formats=["dd/MM/yyyy HH:mm", "MMM dd yyyy HH:mm"],
                joiner=", ",
                strip_ext=True,
                day_first=True,
                convert_tz=True,
                ignore_enabled=False,
                ignore_apps=["excel*", "*code*", "My App*.exe"],
                notifications=False,
                hotkey="Ctrl+Alt+T",
                interval=0.25,
            )
            original.save(cfg_path)
            loaded = AppConfig.load(cfg_path)
            self.assertEqual(loaded, original)

            # Also accepts a newline-separated string if edited manually in config.json
            cfg_path.write_text(
                json.dumps({"ignore_apps": "  excel*\n\n*CODE*\nexcel*\nMy App*  "}),
                encoding="utf-8",
            )
            loaded_from_str = AppConfig.load(cfg_path)
            self.assertEqual(loaded_from_str.ignore_apps, ["excel*", "*CODE*", "My App*"])

    def test_recent_custom_formats_mru_cap_and_filtering(self) -> None:
        cfg = AppConfig()
        # Built-in presets and blank strings are ignored
        cfg.record_custom_format("")
        cfg.record_custom_format("   ")
        cfg.record_custom_format("yyyy.MM.dd-HH.mm")
        self.assertEqual(cfg.recent_custom_formats, [])

        # Add 6 distinct custom formats -> only last 5 kept, newest first
        for i in range(1, 7):
            cfg.record_custom_format(f"yyyy/MM/dd HH:mm #{i}")
        self.assertEqual(len(cfg.recent_custom_formats), MAX_CUSTOM_FORMATS)
        self.assertEqual(
            cfg.recent_custom_formats,
            [
                "yyyy/MM/dd HH:mm #6",
                "yyyy/MM/dd HH:mm #5",
                "yyyy/MM/dd HH:mm #4",
                "yyyy/MM/dd HH:mm #3",
                "yyyy/MM/dd HH:mm #2",
            ],
        )

        # Re-recording an existing item moves it to the top without duplicating
        cfg.record_custom_format("yyyy/MM/dd HH:mm #3")
        self.assertEqual(
            cfg.recent_custom_formats,
            [
                "yyyy/MM/dd HH:mm #3",
                "yyyy/MM/dd HH:mm #6",
                "yyyy/MM/dd HH:mm #5",
                "yyyy/MM/dd HH:mm #4",
                "yyyy/MM/dd HH:mm #2",
            ],
        )

    def test_config_load_sanitizes_and_backfills_custom_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "output_format": "dd-MMM-yyyy HH:mm",
                        "recent_custom_formats": [
                            "yyyy.MM.dd-HH.mm",  # built-in preset -> filtered
                            "  fmt1  ",
                            "",
                            "fmt1",  # duplicate -> filtered
                            "fmt2",
                            "fmt3",
                            "fmt4",
                            "fmt5",
                            "fmt6",
                        ],
                    }
                ),
                encoding="utf-8",
            )
            loaded = AppConfig.load(cfg_path)
            self.assertEqual(loaded.output_format, "dd-MMM-yyyy HH:mm")
            self.assertEqual(
                loaded.recent_custom_formats,
                ["dd-MMM-yyyy HH:mm", "fmt1", "fmt2", "fmt3", "fmt4"],
            )

    def test_tray_select_recent_custom_format_command(self) -> None:
        cfg = AppConfig(
            output_format="yyyy.MM.dd-HH.mm",
            recent_custom_formats=["fmt_a", "fmt_b", "fmt_c"],
        )
        w = watcher_mod.ClipboardWatcher(output_format=cfg.output_format, quiet=True)
        tray = TrayApp(w, cfg)
        try:
            with (
                mock.patch.object(cfg, "save") as save_mock,
                mock.patch.object(tray, "_update_tray_icon"),
                mock.patch.object(w, "recheck_current_clipboard"),
            ):
                # Select the second recent custom format ("fmt_b")
                tray._handle_command(ID_RECENT_CUSTOM_FORMAT_BASE + 1)
                self.assertEqual(w.output_format, "fmt_b")
                self.assertEqual(cfg.output_format, "fmt_b")
                self.assertEqual(cfg.recent_custom_formats, ["fmt_b", "fmt_a", "fmt_c"])
                save_mock.assert_called_once()

                # Applying a new custom format via event records it at the front
                tray._events.put(("custom_format", "fmt_d", "fmt_d", 0))
                tray._process_queued_events()
                self.assertEqual(w.output_format, "fmt_d")
                self.assertEqual(cfg.recent_custom_formats, ["fmt_d", "fmt_b", "fmt_a", "fmt_c"])
        finally:
            for hicon in tray._icons.values():
                _user32.DestroyIcon(hicon)
            tray._icons.clear()

    def test_reload_patterns(self) -> None:
        w = watcher_mod.ClipboardWatcher(quiet=True)
        ok, msg = w.reload_patterns()
        self.assertTrue(ok)
        self.assertIn("regex patterns", msg)

    def test_auto_mode_and_undo_and_history(self) -> None:
        clip = FakeClipboard("WIN_20210429_19_12_23_Pro")
        events: list[tuple[str, str, str, int]] = []

        with (
            mock.patch.object(watcher_mod, "get_clipboard_text", clip.get_text),
            mock.patch.object(watcher_mod, "set_clipboard_text", clip.set_text),
            mock.patch.object(watcher_mod, "get_clipboard_sequence_number", clip.get_seq),
        ):
            w = watcher_mod.ClipboardWatcher(
                auto_copy=True,
                isolate=True,
                quiet=True,
                on_event=lambda *args: events.append(args),
            )
            self.assertTrue(w.process_clipboard_once())
            self.assertEqual(clip.text, "2021.04.29-19.12")
            self.assertEqual(w.last_original, "WIN_20210429_19_12_23_Pro")
            self.assertEqual(w.get_history(), [("2021.04.29-19.12", "WIN_20210429_19_12_23_Pro")])
            self.assertEqual(events[-1][0], "converted")

            # Undo restores original clipboard without re-triggering
            self.assertTrue(w.undo_last())
            self.assertEqual(clip.text, "WIN_20210429_19_12_23_Pro")
            self.assertFalse(w.process_clipboard_once())  # _last_written matches restored text

    def test_manual_mode_stages_then_copies_on_command(self) -> None:
        clip = FakeClipboard("2022-12-24 21-40-20_transcription")
        events: list[tuple[str, str, str, int]] = []

        with (
            mock.patch.object(watcher_mod, "get_clipboard_text", clip.get_text),
            mock.patch.object(watcher_mod, "set_clipboard_text", clip.set_text),
            mock.patch.object(watcher_mod, "get_clipboard_sequence_number", clip.get_seq),
        ):
            w = watcher_mod.ClipboardWatcher(
                auto_copy=False,
                isolate=False,
                quiet=True,
                on_event=lambda *args: events.append(args),
            )
            self.assertTrue(w.process_clipboard_once())
            # Clipboard is NOT overwritten in manual mode!
            self.assertEqual(clip.text, "2022-12-24 21-40-20_transcription")
            self.assertEqual(w.pending_converted, "2022.12.24-21.40_transcription")
            self.assertEqual(events[-1][0], "pending")

            # Switching to isolate mode and rechecking updates pending preview
            w.isolate = True
            w.recheck_current_clipboard()
            self.assertEqual(w.pending_converted, "2022.12.24-21.40")
            self.assertEqual(clip.text, "2022-12-24 21-40-20_transcription")

            # User clicks tray icon -> copy_pending writes to clipboard
            self.assertTrue(w.copy_pending())
            self.assertEqual(clip.text, "2022.12.24-21.40")
            self.assertIsNone(w.pending_converted)
            self.assertEqual(events[-1][0], "copied")

    def test_copy_current_time(self) -> None:
        clip = FakeClipboard("")
        with (
            mock.patch.object(watcher_mod, "get_clipboard_text", clip.get_text),
            mock.patch.object(watcher_mod, "set_clipboard_text", clip.set_text),
            mock.patch.object(watcher_mod, "get_clipboard_sequence_number", clip.get_seq),
        ):
            w = watcher_mod.ClipboardWatcher(quiet=True)
            ts = w.copy_current_time()
            self.assertIsNotNone(ts)
            self.assertEqual(clip.text, ts)
            self.assertRegex(ts or "", r"^\d{4}\.\d{2}\.\d{2}-\d{2}\.\d{2}$")

    def test_win32_icon_creation(self) -> None:
        hicon = create_clock_icon((30, 120, 215), badge_rgb=(255, 220, 40))
        self.assertTrue(bool(hicon))
        self.assertTrue(bool(_user32.DestroyIcon(hicon)))

    def test_app_ico_and_launcher_exe(self) -> None:
        self.assertTrue(ICON_PATH.exists(), f"Missing app icon: {ICON_PATH}")
        self.assertTrue(LAUNCHER_PATH.exists(), f"Missing launcher executable: {LAUNCHER_PATH}")
        hicon = load_app_icon(32)
        self.assertIsNotNone(hicon)
        assert hicon is not None
        self.assertTrue(bool(_user32.DestroyIcon(hicon)))

    def test_wildcard_app_ignore_matching(self) -> None:
        newline_rules = "excel*\n*code*\npwsh\ncmd?.exe\nMy Custom App*"
        self.assertTrue(watcher_mod.is_app_ignored("EXCEL.EXE", newline_rules))
        self.assertTrue(watcher_mod.is_app_ignored("Code.exe", newline_rules))
        self.assertTrue(watcher_mod.is_app_ignored("VSCodium-Code.exe", newline_rules))
        self.assertTrue(watcher_mod.is_app_ignored("pwsh.exe", newline_rules))
        self.assertTrue(watcher_mod.is_app_ignored("cmd2.exe", newline_rules))
        self.assertTrue(watcher_mod.is_app_ignored("My Custom App Helper.exe", newline_rules))

        # Exact stem/exe rule does not falsely match partial prefixes
        self.assertFalse(watcher_mod.is_app_ignored("code_helper.exe", ["code.exe"]))
        self.assertFalse(watcher_mod.is_app_ignored("notepad.exe", newline_rules))
        self.assertFalse(watcher_mod.is_app_ignored(None, newline_rules))
        self.assertFalse(watcher_mod.is_app_ignored("EXCEL.EXE", ""))

    def test_watcher_ignores_matching_apps_and_allows_force_override(self) -> None:
        clip = FakeClipboard("WIN_20210429_19_12_23_Pro")
        source_app = {"name": "EXCEL.EXE"}

        with (
            mock.patch.object(watcher_mod, "get_clipboard_text", clip.get_text),
            mock.patch.object(watcher_mod, "set_clipboard_text", clip.set_text),
            mock.patch.object(watcher_mod, "get_clipboard_sequence_number", clip.get_seq),
            mock.patch.object(watcher_mod, "get_clipboard_source_app", lambda: source_app["name"]),
        ):
            # 1. Auto mode skips ignored app
            w = watcher_mod.ClipboardWatcher(
                auto_copy=True,
                isolate=True,
                ignore_enabled=True,
                ignore_apps="excel*\n*code*",
                quiet=True,
            )
            self.assertFalse(w.process_clipboard_once())
            self.assertEqual(clip.text, "WIN_20210429_19_12_23_Pro")
            self.assertEqual(w.last_source_app, "EXCEL.EXE")

            # 2. Disabling ignore filter allows automatic conversion
            w.ignore_enabled = False
            self.assertTrue(w.process_clipboard_once())
            self.assertEqual(clip.text, "2021.04.29-19.12")

            # 3. Re-enable filter: explicit convert_now() (force_copy=True) still overrides!
            clip.set_text("240923_1430.mp3")
            w.ignore_enabled = True
            self.assertFalse(w.process_clipboard_once())
            self.assertEqual(clip.text, "240923_1430.mp3")
            self.assertTrue(w.convert_now())
            self.assertEqual(clip.text, "2024.09.23-14.30")

            # 4. Manual mode clears stale pending item when copying from an ignored app
            w_manual = watcher_mod.ClipboardWatcher(
                auto_copy=False,
                isolate=True,
                ignore_enabled=True,
                ignore_apps=["excel*"],
                quiet=True,
            )
            source_app["name"] = "explorer.exe"
            clip.set_text("WIN_20210429_19_12_23_Pro")
            self.assertTrue(w_manual.process_clipboard_once())
            self.assertEqual(w_manual.pending_converted, "2021.04.29-19.12")

            source_app["name"] = "EXCEL.EXE"
            clip.set_text("240923_1430.mp3")
            self.assertFalse(w_manual.process_clipboard_once())
            self.assertIsNone(w_manual.pending_converted)

    def test_tray_ignore_menu_commands(self) -> None:
        cfg = AppConfig(ignore_enabled=True, ignore_apps=["excel*"])
        w = watcher_mod.ClipboardWatcher(
            ignore_enabled=cfg.ignore_enabled,
            ignore_apps=cfg.ignore_apps,
            quiet=True,
        )
        w.last_source_app = "Code.exe"
        tray = TrayApp(w, cfg)
        try:
            with (
                mock.patch.object(cfg, "save"),
                mock.patch.object(tray, "_update_tray_icon"),
                mock.patch.object(w, "recheck_current_clipboard"),
            ):
                # Toggle last app on -> appends Code.exe
                tray._handle_command(ID_TOGGLE_IGNORE_LAST_APP)
                self.assertEqual(w.ignore_apps, ["excel*", "Code.exe"])

                # Toggle last app off -> removes matching pattern
                tray._handle_command(ID_TOGGLE_IGNORE_LAST_APP)
                self.assertEqual(w.ignore_apps, ["excel*"])

                # Remove item by index via Active Wildcards menu item
                w.ignore_apps = ["excel*", "*term*"]
                tray._handle_command(ID_IGNORE_ITEM_BASE + 0)
                self.assertEqual(w.ignore_apps, ["*term*"])

                # Toggle master enable switch
                tray._handle_command(ID_TOGGLE_IGNORE_ENABLED)
                self.assertFalse(w.ignore_enabled)

                # Clear ignore list
                tray._handle_command(ID_CLEAR_IGNORE_APPS)
                self.assertEqual(w.ignore_apps, [])
        finally:
            for hicon in tray._icons.values():
                _user32.DestroyIcon(hicon)
            tray._icons.clear()

    def test_win32_source_app_and_running_apps_helpers(self) -> None:
        src = clipboard_win.get_clipboard_source_app()
        self.assertTrue(src is None or isinstance(src, str))
        apps = clipboard_win.list_running_window_apps()
        self.assertIsInstance(apps, list)
        for app in apps:
            self.assertIsInstance(app, str)
            self.assertTrue(len(app) > 0)


if __name__ == "__main__":
    unittest.main()
