# Clipboard Timestamp Converter

A zero-dependency Windows taskbar (system tray) utility that watches your clipboard, detects timestamps using regular expressions, and reformats them to `yyyy.MM.dd-HH.mm` (or any preset/custom format).

Built entirely with Python's standard library (`ctypes` Win32 APIs and `tkinter`)—no external packages required.

## Requirements & Quick Start

- **OS:** Windows
- **Python:** 3.10+ (standard library only, including `tkinter` for the Scratchpad and Custom Format dialogs)

Launch the taskbar icon in any of these ways:
- Double-click **`ClipboardTimestampConverter.exe`** (native Windows launcher with embedded app icon; launches silently via `pythonw.exe` and forwards CLI arguments)
- Double-click **`run.bat`** (starts silently via `pythonw.exe`; passing CLI arguments to `run.bat` runs in the console instead)
- Double-click **`run_background.vbs`**
- Run `pythonw watcher.py`

A single-instance mutex prevents duplicate tray icons if launched more than once, and the icon automatically recovers if Windows Explorer restarts.

## Taskbar Icon & Context Menu

A clock icon appears in the Windows taskbar notification area:

- **Blue clock**: Automatic Copy mode active
- **Amber clock**: Manual Copy mode active (watching, no timestamp pending)
- **Green clock with gold badge**: Manual Copy mode — a converted timestamp is ready (**left-click** the icon or press your global hotkey, default **`Ctrl+Shift+T`**, to copy it straight to the clipboard)
- **Gray clock**: Monitoring paused

Left-clicking the icon copies a pending manual conversion if one is ready; otherwise, left-clicking or right-clicking opens the context menu.

### Context Menu
- **Copy Converted: `<preview>`** *(shown in Manual mode when a conversion is ready)* — Copies the converted result to the clipboard.
- **Convert Current Clipboard Now (`Ctrl+Shift+T`)** — Immediately converts whatever is currently on the clipboard.
- **Undo Last Conversion** — Restores the pre-conversion clipboard text.
- **Automatic Copy to Clipboard** / **Manual Copy (Click Icon / Hotkey to Copy)** / **Pause Monitoring**
- **Output Mode**:
  - **Replace Timestamps in Text** — Replaces timestamps in place inside copied text.
  - **Isolate Timestamps Only** — Extracts only the formatted timestamp(s).
  - **Prefix Filename with Timestamp** — File-rename helper that moves each line's timestamp to the front of the filename, preserves Windows/UNC directory paths, and tidies leftover separators (e.g. `WIN_20210429_19_12_23_Pro.jpg` → `2021.04.29-19.12 WIN_Pro.jpg`), with optional **Strip File Extensions (Prefix Mode)**.
- **Output Format ▸** — Choose from built-in presets (`yyyy.MM.dd-HH.mm`, `yyyy.MM.dd-HH.mm.ss`, `yyyy-MM-dd HH:mm`, `yyyy-MM-dd_HH-mm`, `yyyy.MM.dd`, `yyyyMMdd_HHmm`), any of your **last 5 custom formats**, or **Custom Format...** with a live preview and recent-format dropdown.
- **Multi-Timestamp Separator ▸** — Choose `\n`, `, `, space, or `\t` when isolating multiple timestamps.
- **Date & Time Options ▸** — Toggle **Day-First Ambiguous Dates (`DD/MM`)** and **Convert Timezone Offsets to Local Time**.
- **Ignore Apps Filter ▸** — Skip automatic conversions when text is copied from excluded applications:
  - **Enable App Ignore Filter** — Master toggle to pause/resume filtering without clearing your list.
  - **Ignore Last App: `<exe>`** — One-click toggle to ignore (or un-ignore) whichever app you most recently copied from.
  - **Active Wildcards** — Click any active wildcard rule in the submenu to remove it immediately.
  - **Edit Ignore Wildcards...** — Opens a multi-line editor (one `*` / `?` wildcard pattern per line, case-insensitive, matching with or without `.exe`, e.g. `excel*`, `*code*`, `keepass*`) with a running-app picker and live match preview.
  - **Clear Ignore List** — Clears all wildcard patterns.
  - *(Explicit **Convert Current Clipboard Now** and **Global Hotkey** actions bypass the ignore filter so you can always force-convert on demand.)*
- **Copy Current Time** — Copies the current local date/time in your active output format.
- **Quick Test / Scratchpad...** — Opens an interactive live-preview window to test filenames/logs, load clipboard or built-in samples, hot-reload patterns, copy output, or **Save as Default** (which syncs settings back to the running tray app on close).
- **Recent Conversions ▸** — Click any of the last 10 conversions to copy it back to the clipboard, or **Clear History**.
- **Global Hotkey ▸** — Choose `Ctrl+Shift+T`, `Ctrl+Alt+T`, `Ctrl+Shift+D`, or `Disabled`. In Manual mode with a pending conversion, the hotkey copies the pending result; otherwise it converts the current clipboard immediately.
- **Show Notifications** — Toggle Windows tray balloon notifications.
- **Launch on Windows Startup** — Adds or removes `ClipboardTimestampConverter.vbs` in `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`.
- **Edit Regex Patterns (`converter.py`)** & **Reload Regex Patterns** — Edit patterns and hot-reload them without restarting the tray icon.
- **Open App Folder** / **Quit**

All menu settings (including your 5 most recent custom formats) are saved automatically to `config.json`.

## Custom Output Format Tokens

In **Custom Format...**, the Scratchpad, or `--format`, you can use either friendly tokens or any Python `strftime` string containing `%` (e.g. `%Y-%m-%d %H:%M`):

| Token | Meaning | Example |
|---|---|---|
| `yyyy` / `YYYY` | 4-digit year | `2026` |
| `yy` / `YY` | 2-digit year | `26` |
| `MMM` | Abbreviated month name | `Nov` |
| `MM` | 2-digit month (`01`–`12`) | `11` |
| `dd` / `DD` | 2-digit day (`01`–`31`) | `27` |
| `HH` | 24-hour clock (`00`–`23`) | `20` |
| `hh` | 12-hour clock (`01`–`12`) | `08` |
| `mm` | Minute (`00`–`59`) | `23` |
| `ss` / `SS` | Second (`00`–`59`) | `59` |
| `tt` | AM/PM marker | `PM` |

## Supported Input Formats

All 21 regex patterns in `converter.py` accept optional seconds and fractional seconds (which are **truncated**—never rounded up—to match your output format) as well as **2-digit years** (always expanded by prepending `20`, e.g. `24` → `2024`, `99` → `2099`).

| Format | Example Input | Output (default) |
|---|---|---|
| ISO 8601 / SQL / Logs (4- & 2-digit yr) | `2026-11-27T20:23:59Z`, `22-12-24 21:40:59` | `2026.11.27-20.23`, `2022.12.24-21.40` |
| Dash / Underscore / Dot Time | `2022-12-24 21-40-20_transcription`, `22_08_26_16_53_59.wav` | `2022.12.24-21.40_transcription`, `2022.08.26-16.53.wav` |
| Space-Separated (4- & 2-digit yr) | `dictation140 2022 08 26 16 53 54`, `dictation140 22 08 26 16 53 59` | `dictation140 2022.08.26-16.53` |
| Windows Camera / Mixed Compact | `WIN_20210429_19_12_23_Pro`, `WIN_210429_19_12_59_Pro`, `22-12-24_214059.mp4` | `WIN_2021.04.29-19.12_Pro`, `2022.12.24-21.40.mp4` |
| Compact 8-, 12- & 14-digit | `IMG_20261127_202359.jpg`, `backup_20221224214059.sql`, `rec_240923143059.wav` | `IMG_2026.11.27-20.23.jpg`, `backup_2022.12.24-21.40.sql`, `rec_2024.09.23-14.30.wav` |
| Compact 6-digit (`YYMMDD`) | `240923_1430.mp3`, `240923_143059.mp3`, `261127T202359Z` | `2024.09.23-14.30.mp3`, `2026.11.27-20.23` |
| Time-First (Notepad `F5` / Chat) | `8:23:59 PM 11/27/26`, `20:23:59 2026-11-27`, `8:23:59 PM on Nov 27, '26` | `2026.11.27-20.23` |
| Apache / Nginx Web Logs | `[27/Nov/2026:20:23:59 -0800]`, `[27/Nov/26:20:23:59 +0000]` | `[2026.11.27-20.23]` |
| EXIF Photo Metadata | `2024:09:23 14:30:59`, `24:09:23 14:30:59` | `2024.09.23-14.30` |
| Explicit `h`/`m`/`s` Units | `clip_2024-09-23_14h30m59s.mp4`, `240923_14h30m59s` | `clip_2024.09.23-14.30.mp4`, `2024.09.23-14.30` |
| CJK Date-Time | `2024年09月23日 14:30:59`, `24年9月23日 14時30分59秒` | `2024.09.23-14.30` |
| macOS Screenshot | `Screen Shot 2022-12-24 at 9.40.20 PM.png` | `Screen Shot 2022.12.24-21.40.png` |
| US / EU Numeric (4- & 2-digit yr) | `11/27/26 8:23:59 PM`, `27.11.26 20:23:59`, `27/11/26 20:23:59` | `2026.11.27-20.23` |
| Month Names / DTG (4- & 2-digit yr) | `Nov 27, '26 8:23:59 PM`, `27-Nov-26 20:23:59`, `27Nov26_202359` | `2026.11.27-20.23` |
| RFC 2822 & Unix `ctime` | `Fri, 27 Nov 2026 20:23:26 -0800`, `Fri Nov 27 20:23:59 26` | `2026.11.27-20.23` |
| Target with 2-digit yr / Seconds | `2026.11.27-20.23.59`, `26.11.27-20.23.59`, `26.11.27-20.23` | `2026.11.27-20.23` |

## CLI Options

```powershell
python watcher.py                         # Launch taskbar icon (default; same as --tray)
python watcher.py --auto                  # Start in Automatic Copy mode
python watcher.py --manual                # Start in Manual Copy mode
python watcher.py -i                      # Start in Isolate Timestamps Only mode (--isolate)
python watcher.py --prefix --strip-ext    # Start in Filename Prefix mode, stripping extensions
python watcher.py --format "yyyy-MM-dd HH:mm"
python watcher.py --join ", "             # Separator for --isolate mode (supports \n, \r, \t)
python watcher.py --day-first             # Interpret ambiguous numeric dates as DD/MM
python watcher.py --convert-tz            # Convert timezone offsets (Z, +02:00, etc.) to local time
python watcher.py --ignore-app "excel*" --ignore-app "*code*"
python watcher.py --interval 0.25         # Clipboard polling interval in seconds (min 0.05, default 0.15)
python watcher.py --console               # Run in console window (no taskbar icon)
python watcher.py --console --quiet       # Run in console window without log output
python watcher.py --once                  # Convert current clipboard once and exit
python watcher.py --test "WIN_20210429_19_12_23_Pro.jpg" --prefix
python scratchpad_ui.py                   # Open Quick Test / Scratchpad directly
python scratchpad_ui.py --ignore-apps-dialog  # Open App Ignore Wildcard List editor directly
```

## Project Structure

| File | Purpose |
|---|---|
| `watcher.py` | Main entry point, CLI argument parser, and `ClipboardWatcher` polling loop |
| `converter.py` | Timestamp regex patterns (`PATTERNS`), format-token conversion, and filename-prefix logic |
| `tray_win.py` | Native Win32 system tray icon, dynamic clock icon rendering, context menu, and global hotkey handler |
| `clipboard_win.py` | Win32 `ctypes` Unicode clipboard read/write and sequence-number helpers |
| `config.py` | `config.json` persistence (`AppConfig`) and Windows Startup script management |
| `scratchpad_ui.py` | Tkinter Quick Test / Scratchpad window and Custom Format dialog |
| `ClipboardTimestampConverter.exe` | Native Windows `.exe` launcher with embedded clock icon |
| `app.ico` | Multi-resolution Windows app icon (16×16 through 256×256) used by the `.exe` launcher and UI windows |
| `build_launcher.py` | Zero-dependency script to regenerate `app.ico` and recompile `ClipboardTimestampConverter.exe` |
| `run.bat` / `run_background.vbs` | Windows script launchers for silent taskbar startup |
| `test_converter.py` / `test_app.py` | Unit tests for regex conversion, config persistence, watcher modes, and tray helpers |

## Running Tests

```powershell
python -m unittest discover -v
```
