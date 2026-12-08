"""Quick Test / Scratchpad window and Custom Format prompt using built-in Tkinter."""

from __future__ import annotations

import argparse
import ctypes
import importlib
import sys
import tkinter as tk
from datetime import datetime
from tkinter import ttk

import converter as converter_mod
from clipboard_win import get_clipboard_text, list_running_window_apps, set_clipboard_text
from config import ICON_PATH, AppConfig, clean_ignore_apps
from watcher import is_app_ignored

APP_USER_MODEL_ID = "ClipboardTimestampConverter.App"


def _set_windows_app_id() -> None:
    """Register an explicit AppUserModelID so Windows displays our app icon on the taskbar."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        pass


def _apply_window_icon(root: tk.Tk) -> None:
    """Apply app.ico to a Tkinter window (title bar and taskbar)."""
    if not ICON_PATH.exists():
        return
    try:
        root.iconbitmap(default=str(ICON_PATH))
    except tk.TclError:
        pass

SAMPLE_TEXT = (
    "WIN_20210429_19_12_23_Pro.jpg\n"
    "22-12-24 21-40-59_transcription.txt\n"
    "240923_143059.mp3\n"
    "8:23:59 PM 11/27/26\n"
    "dictation140 22 08 26 16 53 54.wav\n"
    "[27/Nov/26:20:23:59 -0800] EXIF 24:09:23 14:30:59\n"
    "clip_24-09-23_14h30m59s.mp4"
)

JOINER_LABELS = [
    ("Newline (\\n)", "\n"),
    ("Comma + Space (, )", ", "),
    ("Space ( )", " "),
    ("Tab (\\t)", "\t"),
]


def run_custom_format_dialog(current_format: str) -> int:
    """Show a small dialog for entering a custom output format; prints chosen format to stdout."""
    _set_windows_app_id()
    root = tk.Tk()
    _apply_window_icon(root)
    root.title("Custom Timestamp Format")
    root.resizable(False, False)
    root.attributes("-topmost", True)

    frame = ttk.Frame(root, padding=14)
    frame.grid(sticky="nsew")

    ttk.Label(
        frame,
        text="Enter output format (tokens: yyyy, MM, dd, HH, mm, ss, MMM, tt — or strftime %Y, %m...):",
    ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))

    cfg = AppConfig.load()
    fmt_var = tk.StringVar(value=current_format)
    entry = ttk.Combobox(frame, textvariable=fmt_var, values=cfg.recent_custom_formats, width=42)
    entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
    entry.select_range(0, tk.END)
    entry.focus_set()

    preview_var = tk.StringVar()
    preview_label = ttk.Label(frame, textvariable=preview_var, foreground="#1e78d7")
    preview_label.grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, 10))

    now = datetime.now()

    def update_preview(*_args: object) -> None:
        raw = fmt_var.get().strip()
        if not raw:
            preview_var.set("Preview: (enter a format)")
            return
        try:
            rendered = converter_mod.format_datetime(now, raw)
            preview_var.set(f"Preview: {rendered}")
        except Exception as exc:
            preview_var.set(f"Invalid format: {exc}")

    fmt_var.trace_add("write", update_preview)
    update_preview()

    chosen: list[str] = []

    def on_ok(_event: object = None) -> None:
        val = fmt_var.get().strip()
        if not val:
            return
        try:
            converter_mod.format_datetime(now, val)
        except Exception:
            return
        chosen.append(val)
        root.destroy()

    def on_cancel(_event: object = None) -> None:
        root.destroy()

    btns = ttk.Frame(frame)
    btns.grid(row=3, column=0, columnspan=2, sticky="e")
    ttk.Button(btns, text="Cancel", command=on_cancel).pack(side="right", padx=(6, 0))
    ttk.Button(btns, text="Apply", command=on_ok).pack(side="right")

    root.bind("<Return>", on_ok)
    root.bind("<Escape>", on_cancel)
    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"+{x}+{y}")

    root.mainloop()
    if chosen:
        print(chosen[0])
        return 0
    return 1


def run_scratchpad() -> int:
    """Open an interactive Quick Test / Scratchpad window."""
    cfg = AppConfig.load()

    _set_windows_app_id()
    root = tk.Tk()
    _apply_window_icon(root)
    root.title("Timestamp Converter — Quick Test Scratchpad")
    root.geometry("760x540")
    root.minsize(600, 420)

    main = ttk.Frame(root, padding=10)
    main.pack(fill="both", expand=True)

    # --- Controls row 1: Mode & Output Format ---
    ctrl1 = ttk.Frame(main)
    ctrl1.pack(fill="x", pady=(0, 6))

    ttk.Label(ctrl1, text="Mode:").pack(side="left")
    mode_var = tk.StringVar(value=cfg.output_mode)
    for val, label in (
        ("replace", "Replace in Text"),
        ("isolate", "Isolate Only"),
        ("prefix", "Filename Prefix"),
    ):
        ttk.Radiobutton(ctrl1, text=label, value=val, variable=mode_var).pack(side="left", padx=(6, 4))

    def _build_format_choices(custom_formats: list[str], current_fmt: str) -> list[str]:
        choices = [p[0] for p in converter_mod.FORMAT_PRESETS]
        for fmt in custom_formats:
            if fmt not in choices:
                choices.append(fmt)
        if current_fmt and current_fmt not in choices:
            choices.append(current_fmt)
        return choices

    ttk.Label(ctrl1, text="Format:").pack(side="left", padx=(14, 4))
    fmt_var = tk.StringVar(value=cfg.output_format)
    fmt_combo = ttk.Combobox(
        ctrl1,
        textvariable=fmt_var,
        values=_build_format_choices(cfg.recent_custom_formats, cfg.output_format),
        width=22,
    )
    fmt_combo.pack(side="left", fill="x", expand=True)

    # --- Controls row 2: Options ---
    ctrl2 = ttk.Frame(main)
    ctrl2.pack(fill="x", pady=(0, 8))

    day_first_var = tk.BooleanVar(value=cfg.day_first)
    convert_tz_var = tk.BooleanVar(value=cfg.convert_tz)
    strip_ext_var = tk.BooleanVar(value=cfg.strip_ext)

    ttk.Checkbutton(ctrl2, text="Day-First (DD/MM)", variable=day_first_var).pack(side="left", padx=(0, 10))
    ttk.Checkbutton(ctrl2, text="Convert TZ to Local", variable=convert_tz_var).pack(side="left", padx=(0, 10))
    ttk.Checkbutton(ctrl2, text="Strip Extensions (Prefix mode)", variable=strip_ext_var).pack(side="left", padx=(0, 10))

    ttk.Label(ctrl2, text="Join:").pack(side="left", padx=(8, 4))
    join_label_by_val = {v: k for k, v in JOINER_LABELS}
    join_val_by_label = {k: v for k, v in JOINER_LABELS}
    join_var = tk.StringVar(value=join_label_by_val.get(cfg.joiner, JOINER_LABELS[0][0]))
    join_combo = ttk.Combobox(
        ctrl2,
        textvariable=join_var,
        values=[k for k, _ in JOINER_LABELS],
        state="readonly",
        width=18,
    )
    join_combo.pack(side="left")

    # --- Split Input / Output panes ---
    panes = ttk.PanedWindow(main, orient="vertical")
    panes.pack(fill="both", expand=True)

    in_frame = ttk.LabelFrame(panes, text="Input (paste sample filenames, logs, or clipboard text)", padding=6)
    in_text = tk.Text(in_frame, height=8, wrap="word", font=("Consolas", 10))
    in_text.pack(fill="both", expand=True)
    panes.add(in_frame, weight=1)

    out_frame = ttk.LabelFrame(panes, text="Live Preview Output", padding=6)
    out_text = tk.Text(out_frame, height=8, wrap="word", font=("Consolas", 10), state="disabled")
    out_text.pack(fill="both", expand=True)
    panes.add(out_frame, weight=1)

    # --- Status & Action Buttons ---
    status_var = tk.StringVar(value="Ready")
    bottom = ttk.Frame(main)
    bottom.pack(fill="x", pady=(8, 0))
    ttk.Label(bottom, textvariable=status_var).pack(side="left")

    def refresh_preview(*_args: object) -> None:
        raw = in_text.get("1.0", "end-1c")
        fmt = fmt_var.get().strip() or converter_mod.DEFAULT_OUTPUT_FORMAT
        joiner = join_val_by_label.get(join_var.get(), "\n")
        try:
            res = converter_mod.convert_timestamps(
                raw,
                day_first=day_first_var.get(),
                convert_tz=convert_tz_var.get(),
                output_mode=mode_var.get(),
                output_format=fmt,
                joiner=joiner,
                strip_ext=strip_ext_var.get(),
            )
            out_val = res.converted_text
            status_var.set(f"Matched/updated: {res.replacements} item(s)")
        except Exception as exc:
            out_val = f"Error: {exc}"
            status_var.set(f"Error: {exc}")

        out_text.configure(state="normal")
        out_text.delete("1.0", tk.END)
        out_text.insert("1.0", out_val)
        out_text.configure(state="disabled")

    def load_clipboard() -> None:
        clip = get_clipboard_text() or ""
        in_text.delete("1.0", tk.END)
        in_text.insert("1.0", clip)
        refresh_preview()

    def load_samples() -> None:
        in_text.delete("1.0", tk.END)
        in_text.insert("1.0", SAMPLE_TEXT)
        refresh_preview()

    def copy_output() -> None:
        out_val = out_text.get("1.0", "end-1c")
        if set_clipboard_text(out_val):
            status_var.set("Copied preview output to clipboard.")

    def reload_patterns() -> None:
        try:
            importlib.reload(converter_mod)
            refresh_preview()
            status_var.set(f"Reloaded {len(converter_mod.PATTERNS)} regex patterns.")
        except Exception as exc:
            status_var.set(f"Reload failed: {exc}")

    def save_defaults() -> None:
        latest = AppConfig.load()
        latest.output_mode = mode_var.get()
        latest.output_format = fmt_var.get().strip() or converter_mod.DEFAULT_OUTPUT_FORMAT
        latest.record_custom_format(latest.output_format)
        latest.day_first = day_first_var.get()
        latest.convert_tz = convert_tz_var.get()
        latest.strip_ext = strip_ext_var.get()
        latest.joiner = join_val_by_label.get(join_var.get(), "\n")
        latest.save()
        fmt_combo["values"] = _build_format_choices(latest.recent_custom_formats, latest.output_format)
        status_var.set("Saved settings to config.json.")

    ttk.Button(bottom, text="Copy Output", command=copy_output).pack(side="right", padx=(6, 0))
    ttk.Button(bottom, text="Save as Default", command=save_defaults).pack(side="right", padx=(6, 0))
    ttk.Button(bottom, text="Reload Patterns", command=reload_patterns).pack(side="right", padx=(6, 0))
    ttk.Button(bottom, text="Load Samples", command=load_samples).pack(side="right", padx=(6, 0))
    ttk.Button(bottom, text="Load Clipboard", command=load_clipboard).pack(side="right", padx=(6, 0))

    for var in (mode_var, fmt_var, day_first_var, convert_tz_var, strip_ext_var, join_var):
        var.trace_add("write", refresh_preview)
    in_text.bind("<KeyRelease>", refresh_preview)

    # Start with clipboard text if available, otherwise built-in samples
    initial = get_clipboard_text()
    in_text.insert("1.0", initial if (initial and initial.strip()) else SAMPLE_TEXT)
    refresh_preview()

    root.mainloop()
    return 0


def run_ignore_apps_dialog() -> int:
    """Open a multi-line wildcard editor for the app ignore list; saves to config.json on Apply."""
    cfg = AppConfig.load()
    running_apps = list_running_window_apps()

    _set_windows_app_id()
    root = tk.Tk()
    _apply_window_icon(root)
    root.title("Ignore Apps Filter — Wildcard List")
    root.geometry("540x430")
    root.minsize(440, 340)
    root.attributes("-topmost", True)

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)

    enabled_var = tk.BooleanVar(value=cfg.ignore_enabled)
    ttk.Checkbutton(
        frame,
        text="Enable App Ignore Filter",
        variable=enabled_var,
    ).pack(anchor="w", pady=(0, 8))

    ttk.Label(
        frame,
        text="Enter one wildcard filter per line (* and ?, case-insensitive — e.g. excel*, *code*, keepass*):",
    ).pack(anchor="w", pady=(0, 4))

    editor_frame = ttk.Frame(frame)
    editor_frame.pack(fill="both", expand=True)

    text_box = tk.Text(editor_frame, height=10, wrap="none", font=("Consolas", 10))
    scroll_y = ttk.Scrollbar(editor_frame, orient="vertical", command=text_box.yview)
    text_box.configure(yscrollcommand=scroll_y.set)
    text_box.pack(side="left", fill="both", expand=True)
    scroll_y.pack(side="right", fill="y")

    if cfg.ignore_apps:
        text_box.insert("1.0", "\n".join(cfg.ignore_apps))
    text_box.focus_set()

    # Quick picker for currently running windowed apps
    picker_row = ttk.Frame(frame)
    picker_row.pack(fill="x", pady=(8, 4))
    ttk.Label(picker_row, text="Add running app:").pack(side="left")
    app_pick_var = tk.StringVar(value=running_apps[0] if running_apps else "")
    app_combo = ttk.Combobox(
        picker_row,
        textvariable=app_pick_var,
        values=running_apps,
        width=28,
    )
    app_combo.pack(side="left", padx=(6, 6), fill="x", expand=True)

    match_var = tk.StringVar()
    match_label = ttk.Label(frame, textvariable=match_var, foreground="#1e78d7", wraplength=500)
    match_label.pack(anchor="w", pady=(4, 10))

    def get_current_lines() -> list[str]:
        return clean_ignore_apps(text_box.get("1.0", "end-1c"))

    def update_matches(*_args: object) -> None:
        lines = get_current_lines()
        if not lines:
            match_var.set("No wildcard filters entered.")
            return
        matched = [app for app in running_apps if is_app_ignored(app, lines)]
        state_note = "" if enabled_var.get() else " (filter currently paused)"
        if matched:
            shown = ", ".join(matched[:8])
            extra = f" +{len(matched) - 8} more" if len(matched) > 8 else ""
            match_var.set(f"Matches open apps ({len(matched)}){state_note}: {shown}{extra}")
        else:
            match_var.set(f"{len(lines)} wildcard line(s) active{state_note} — matches 0 currently open apps.")

    def add_selected_app() -> None:
        chosen_app = app_pick_var.get().strip()
        if not chosen_app:
            return
        existing = text_box.get("1.0", "end-1c")
        sep = "\n" if existing and not existing.endswith("\n") else ""
        text_box.insert(tk.END, f"{sep}{chosen_app}")
        update_matches()

    ttk.Button(picker_row, text="Add Line", command=add_selected_app).pack(side="left")

    saved: list[bool] = []

    def on_save(_event: object = None) -> str:
        latest = AppConfig.load()
        latest.ignore_enabled = enabled_var.get()
        latest.ignore_apps = get_current_lines()
        latest.save()
        saved.append(True)
        root.destroy()
        return "break"

    def on_cancel(_event: object = None) -> None:
        root.destroy()

    btns = ttk.Frame(frame)
    btns.pack(fill="x")
    ttk.Label(btns, text="Tip: Ctrl+Enter to Save", foreground="#666666").pack(side="left")
    ttk.Button(btns, text="Cancel", command=on_cancel).pack(side="right", padx=(6, 0))
    ttk.Button(btns, text="Apply", command=on_save).pack(side="right")

    enabled_var.trace_add("write", update_matches)
    text_box.bind("<KeyRelease>", update_matches)
    root.bind("<Control-Return>", on_save)
    root.bind("<Escape>", on_cancel)
    update_matches()

    root.update_idletasks()
    w, h = root.winfo_width(), root.winfo_height()
    x = (root.winfo_screenwidth() - w) // 2
    y = (root.winfo_screenheight() - h) // 2
    root.geometry(f"+{x}+{y}")

    root.mainloop()
    return 0 if saved else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scratchpad and configuration dialogs for Timestamp Converter.")
    parser.add_argument("--custom-format", metavar="CURRENT", help="Prompt for a custom output format.")
    parser.add_argument("--ignore-apps-dialog", action="store_true", help="Open the multi-line app ignore editor.")
    args = parser.parse_args(argv)

    if args.custom_format is not None:
        return run_custom_format_dialog(args.custom_format)
    if args.ignore_apps_dialog:
        return run_ignore_apps_dialog()
    return run_scratchpad()


if __name__ == "__main__":
    raise SystemExit(main())
