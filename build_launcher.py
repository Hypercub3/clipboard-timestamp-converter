"""Generate app.ico and compile ClipboardTimestampConverter.exe launcher.

Uses only the Python standard library and Windows' built-in .NET C# compiler
(csc.exe) so the project remains zero-dependency.
"""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ICON_PATH = APP_DIR / "app.ico"
EXE_PATH = APP_DIR / "ClipboardTimestampConverter.exe"

# Primary blue clock color matching TrayApp's active ("auto") icon in tray_win.py
APP_ICON_BG_RGB = (30, 120, 215)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

LAUNCHER_CS_SOURCE = r"""using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;

[assembly: AssemblyTitle("Clipboard Timestamp Converter")]
[assembly: AssemblyDescription("Windows taskbar utility that watches the clipboard and reformats timestamps.")]
[assembly: AssemblyProduct("Clipboard Timestamp Converter")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

internal static class Program
{
    private const uint MB_OK = 0x00000000;
    private const uint MB_ICONERROR = 0x00000010;

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            string exePath = Assembly.GetExecutingAssembly().Location;
            string appDir = Path.GetDirectoryName(exePath) ?? AppDomain.CurrentDomain.BaseDirectory;
            string watcherScript = Path.Combine(appDir, "watcher.py");

            if (!File.Exists(watcherScript))
            {
                ShowError("Could not find watcher.py in:\n" + appDir);
                return 1;
            }

            bool needsConsole = WantsConsole(args);
            string runner = FindPythonRunner(appDir, needsConsole);
            if (runner == null)
            {
                ShowError(
                    "Could not find Python (pythonw.exe, python.exe, or pyw.exe).\n\n" +
                    "Please install Python 3.10 or newer and ensure it is available on PATH."
                );
                return 1;
            }

            var argList = new List<string>(args.Length + 1);
            argList.Add(watcherScript);
            argList.AddRange(args);

            var psi = new ProcessStartInfo
            {
                FileName = runner,
                Arguments = BuildCommandLine(argList),
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = !needsConsole,
            };

            using (Process proc = Process.Start(psi))
            {
                if (proc == null)
                {
                    ShowError("Failed to start " + Path.GetFileName(runner) + ".");
                    return 1;
                }
            }
            return 0;
        }
        catch (Exception ex)
        {
            ShowError("Failed to launch Clipboard Timestamp Converter:\n\n" + ex.Message);
            return 1;
        }
    }

    private static bool WantsConsole(string[] args)
    {
        foreach (string arg in args)
        {
            if (string.Equals(arg, "--console", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(arg, "--test", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(arg, "--help", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(arg, "-h", StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }
        return false;
    }

    private static string FindPythonRunner(string appDir, bool consoleMode)
    {
        string[] preferredNames = consoleMode
            ? new[] { "python.exe", "py.exe" }
            : new[] { "pythonw.exe", "pyw.exe", "python.exe" };

        // 1. Check project-local virtual environments first
        string[] venvFolders = { ".venv", "venv" };
        foreach (string venv in venvFolders)
        {
            foreach (string name in preferredNames)
            {
                string candidate = Path.Combine(appDir, venv, "Scripts", name);
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
        }

        // 2. Search PATH in preference order
        string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
        string[] pathDirs = pathEnv.Split(new[] { ';' }, StringSplitOptions.RemoveEmptyEntries);
        foreach (string name in preferredNames)
        {
            foreach (string rawDir in pathDirs)
            {
                string dir = rawDir.Trim().Trim('"');
                if (dir.Length == 0)
                {
                    continue;
                }
                try
                {
                    string candidate = Path.Combine(dir, name);
                    if (File.Exists(candidate))
                    {
                        return candidate;
                    }
                }
                catch
                {
                    // Ignore malformed PATH entries
                }
            }
        }

        // 3. Check standard Windows Python installation directories
        var searchRoots = new List<string>();
        string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (!string.IsNullOrEmpty(localAppData))
        {
            searchRoots.Add(Path.Combine(localAppData, "Programs", "Python"));
        }
        string programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
        if (!string.IsNullOrEmpty(programFiles))
        {
            searchRoots.Add(programFiles);
        }

        foreach (string root in searchRoots)
        {
            if (!Directory.Exists(root))
            {
                continue;
            }
            string[] dirs;
            try
            {
                dirs = Directory.GetDirectories(root, "Python3*");
            }
            catch
            {
                continue;
            }
            Array.Sort(dirs, StringComparer.OrdinalIgnoreCase);
            Array.Reverse(dirs); // Prefer newest Python 3.x version
            foreach (string dir in dirs)
            {
                foreach (string name in preferredNames)
                {
                    string candidate = Path.Combine(dir, name);
                    if (File.Exists(candidate))
                    {
                        return candidate;
                    }
                }
            }
        }

        return null;
    }

    private static string BuildCommandLine(IEnumerable<string> args)
    {
        var sb = new StringBuilder();
        bool first = true;
        foreach (string arg in args)
        {
            if (!first)
            {
                sb.Append(' ');
            }
            first = false;
            sb.Append(QuoteArg(arg));
        }
        return sb.ToString();
    }

    private static string QuoteArg(string arg)
    {
        if (string.IsNullOrEmpty(arg))
        {
            return "\"\"";
        }
        bool needsQuotes = false;
        foreach (char c in arg)
        {
            if (char.IsWhiteSpace(c) || c == '"')
            {
                needsQuotes = true;
                break;
            }
        }
        if (!needsQuotes)
        {
            return arg;
        }

        var sb = new StringBuilder();
        sb.Append('"');
        int backslashes = 0;
        foreach (char c in arg)
        {
            if (c == '\\')
            {
                backslashes++;
            }
            else if (c == '"')
            {
                sb.Append('\\', backslashes * 2 + 1);
                sb.Append('"');
                backslashes = 0;
            }
            else
            {
                if (backslashes > 0)
                {
                    sb.Append('\\', backslashes);
                    backslashes = 0;
                }
                sb.Append(c);
            }
        }
        if (backslashes > 0)
        {
            sb.Append('\\', backslashes * 2);
        }
        sb.Append('"');
        return sb.ToString();
    }

    private static void ShowError(string message)
    {
        MessageBoxW(IntPtr.Zero, message, "Clipboard Timestamp Converter", MB_OK | MB_ICONERROR);
    }
}
"""


def _dist_to_segment(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / length_sq))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def render_clock_rgba(size: int, bg_rgb: tuple[int, int, int] = APP_ICON_BG_RGB) -> bytes:
    """Render a crisp anti-aliased RGBA clock image of *size* x *size* pixels."""
    pixels = bytearray(size * size * 4)
    cx = cy = (size - 1) / 2.0
    outer_r = size * 0.45
    ring_inner = size * 0.34
    ring_outer = size * 0.41
    hand_r = max(0.85, size * 0.038)
    hub_r = max(1.0, size * 0.052)
    r0, g0, b0 = bg_rgb

    for y in range(size):
        for x in range(size):
            dist = math.hypot(x - cx, y - cy)
            idx = (y * size + x) * 4

            alpha = max(0.0, min(1.0, outer_r + 0.6 - dist))
            if alpha <= 0.0:
                continue

            r, g, b = float(r0), float(g0), float(b0)

            # White clock ring
            if ring_inner - 0.7 <= dist <= ring_outer + 0.7:
                ring_cov = min(
                    max(0.0, min(1.0, dist - (ring_inner - 0.6))),
                    max(0.0, min(1.0, (ring_outer + 0.6) - dist)),
                )
                r = r * (1.0 - ring_cov) + 255.0 * ring_cov
                g = g * (1.0 - ring_cov) + 255.0 * ring_cov
                b = b * (1.0 - ring_cov) + 255.0 * ring_cov

            # White clock hands + center hub
            d_hand1 = _dist_to_segment(x, y, cx, cy, cx, cy - size * 0.24)
            d_hand2 = _dist_to_segment(x, y, cx, cy, cx + size * 0.19, cy + size * 0.08)
            hand_d = min(d_hand1, d_hand2)
            hand_cov = max(0.0, min(1.0, hand_r + 0.55 - hand_d))
            hub_cov = max(0.0, min(1.0, hub_r + 0.55 - dist))
            fg_cov = max(hand_cov, hub_cov)
            if fg_cov > 0.0:
                r = r * (1.0 - fg_cov) + 255.0 * fg_cov
                g = g * (1.0 - fg_cov) + 255.0 * fg_cov
                b = b * (1.0 - fg_cov) + 255.0 * fg_cov

            pixels[idx] = int(round(r))
            pixels[idx + 1] = int(round(g))
            pixels[idx + 2] = int(round(b))
            pixels[idx + 3] = int(round(alpha * 255))

    return bytes(pixels)


def _encode_png(size: int, rgba: bytes) -> bytes:
    """Encode an RGBA image as a valid PNG file using only zlib."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = size * 4
    for y in range(size):
        raw_rows.append(0)  # filter type 0 (None)
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _encode_dib_ico_frame(size: int, rgba: bytes) -> bytes:
    """Encode a 32-bit BGRA DIB + 1-bpp AND mask for classic ICO compatibility."""
    xor_data = bytearray(size * size * 4)
    mask_stride = ((size + 31) // 32) * 4
    and_mask = bytearray(mask_stride * size)

    for y in range(size):
        src_y = size - 1 - y  # DIB rows are stored bottom-up
        for x in range(size):
            src_idx = (src_y * size + x) * 4
            dst_idx = (y * size + x) * 4
            r, g, b, a = rgba[src_idx], rgba[src_idx + 1], rgba[src_idx + 2], rgba[src_idx + 3]
            xor_data[dst_idx] = b
            xor_data[dst_idx + 1] = g
            xor_data[dst_idx + 2] = r
            xor_data[dst_idx + 3] = a
            if a == 0:
                and_mask[y * mask_stride + (x // 8)] |= 0x80 >> (x % 8)

    header = struct.pack(
        "<IIIHHIIIIII",
        40,              # biSize
        size,            # biWidth
        size * 2,        # biHeight (XOR + AND)
        1,               # biPlanes
        32,              # biBitCount
        0,               # biCompression (BI_RGB)
        len(xor_data) + len(and_mask),
        0,
        0,
        0,
        0,
    )
    return header + bytes(xor_data) + bytes(and_mask)


def build_ico(output_path: Path = ICON_PATH, sizes: tuple[int, ...] = ICO_SIZES) -> Path:
    """Write a multi-resolution Windows .ico file to *output_path*."""
    frames: list[tuple[int, bytes]] = []
    for size in sizes:
        rgba = render_clock_rgba(size)
        if size >= 256:
            payload = _encode_png(size, rgba)
        else:
            payload = _encode_dib_ico_frame(size, rgba)
        frames.append((size, payload))

    header = struct.pack("<HHH", 0, 1, len(frames))
    dir_entries = bytearray()
    offset = 6 + 16 * len(frames)
    for size, payload in frames:
        dim = 0 if size >= 256 else size
        dir_entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset))
        offset += len(payload)

    ico_bytes = header + bytes(dir_entries) + b"".join(payload for _s, payload in frames)
    output_path.write_bytes(ico_bytes)
    return output_path


def find_csc() -> Path | None:
    """Locate the Windows .NET Framework C# compiler (csc.exe)."""
    candidates = [
        Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
        Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
    ]
    for path in candidates:
        if path.exists():
            return path
    found = shutil.which("csc.exe")
    return Path(found) if found else None


def build_launcher_exe(
    exe_path: Path = EXE_PATH,
    icon_path: Path = ICON_PATH,
) -> Path:
    """Compile ClipboardTimestampConverter.exe with the embedded app icon."""
    csc = find_csc()
    if csc is None:
        raise RuntimeError("Could not locate Windows .NET Framework csc.exe.")
    if not icon_path.exists():
        build_ico(icon_path)

    with tempfile.TemporaryDirectory() as tmp:
        cs_file = Path(tmp) / "Launcher.cs"
        cs_file.write_text(LAUNCHER_CS_SOURCE, encoding="utf-8")
        cmd = [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/optimize+",
            "/platform:anycpu",
            f"/win32icon:{icon_path}",
            f"/out:{exe_path}",
            str(cs_file),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            details = (result.stdout + "\n" + result.stderr).strip()
            raise RuntimeError(f"csc.exe failed ({result.returncode}):\n{details}")

    return exe_path


def main() -> int:
    ico = build_ico(ICON_PATH)
    print(f"Generated icon: {ico} ({ico.stat().st_size:,} bytes)")
    exe = build_launcher_exe(EXE_PATH, ico)
    print(f"Compiled launcher: {exe} ({exe.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
