"""Unit tests for the regex timestamp converter."""

from __future__ import annotations

import unittest
from unittest import mock

import converter
from converter import convert_timestamps


class TestConvertTimestamps(unittest.TestCase):
    def test_iso_formats(self) -> None:
        cases = [
            ("2026-11-27T20:23:26Z", "2026.11.27-20.23"),
            ("2026-11-27T20:23:26.123456-08:00", "2026.11.27-20.23"),
            ("2026-11-27 08:05:00", "2026.11.27-08.05"),
            ("2026/11/27 20:23", "2026.11.27-20.23"),
            ("2026.11.27 9:05 PM", "2026.11.27-21.05"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw)
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

    def test_us_and_eu_numeric_dates(self) -> None:
        self.assertEqual(
            convert_timestamps("11/27/2026 8:23 PM").converted_text,
            "2026.11.27-20.23",
        )
        self.assertEqual(
            convert_timestamps("11/27/26 12:05 AM").converted_text,
            "2026.11.27-00.05",
        )
        self.assertEqual(
            convert_timestamps("11/27/2026 12:30 PM").converted_text,
            "2026.11.27-12.30",
        )
        self.assertEqual(
            convert_timestamps("27/11/2026 20:23:45").converted_text,
            "2026.11.27-20.23",
        )
        self.assertEqual(
            convert_timestamps("27.11.2026 20:23").converted_text,
            "2026.11.27-20.23",
        )
        # Ambiguous date respects day_first flag
        self.assertEqual(
            convert_timestamps("05/06/2026 14:30").converted_text,
            "2026.05.06-14.30",
        )
        self.assertEqual(
            convert_timestamps("05/06/2026 14:30", day_first=True).converted_text,
            "2026.06.05-14.30",
        )

    def test_month_name_and_rfc2822_and_ctime(self) -> None:
        cases = [
            ("Nov 27, 2026 8:23 PM", "2026.11.27-20.23"),
            ("November 27th, 2026 at 8:23:15 AM", "2026.11.27-08.23"),
            ("Fri, 27 Nov 2026 20:23:26 -0800", "2026.11.27-20.23"),
            ("27 November 2026, 20:23", "2026.11.27-20.23"),
            ("Fri Nov 27 20:23:26 2026", "2026.11.27-20.23"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw)
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

    def test_compact_and_target_with_seconds(self) -> None:
        self.assertEqual(
            convert_timestamps("IMG_20261127_202326.jpg").converted_text,
            "IMG_2026.11.27-20.23.jpg",
        )
        self.assertEqual(
            convert_timestamps("2026.11.27-20.23.45").converted_text,
            "2026.11.27-20.23",
        )

    def test_filename_and_recorder_variants(self) -> None:
        cases = [
            # User-provided examples
            ("WIN_20210429_19_12_23_Pro", "WIN_2021.04.29-19.12_Pro"),
            ("2022-12-24 21-40-20_transcription", "2022.12.24-21.40_transcription"),
            ("240923_1430.mp3", "2024.09.23-14.30.mp3"),
            ("2021-03-24 11-31-50", "2021.03.24-11.31"),
            ("dictation140 2022 08 26 16 53 54", "dictation140 2022.08.26-16.53"),
            # Additional real-world filename / OS / device variants
            ("Screenshot 2022-12-24 214020.png", "Screenshot 2022.12.24-21.40.png"),
            ("Screen Shot 2022-12-24 at 9.40.20 PM.png", "Screen Shot 2022.12.24-21.40.png"),
            ("PXL_20210429_191223456.jpg", "PXL_2021.04.29-19.12.jpg"),
            ("2022_12_24_21_40_20.wav", "2022.12.24-21.40.wav"),
            ("2022-12-24-21-40-20.mkv", "2022.12.24-21.40.mkv"),
            ("backup_20221224214020.sql", "backup_2022.12.24-21.40.sql"),
            ("240923_14_30_55_memo.m4a", "2024.09.23-14.30_memo.m4a"),
            ("240923-143055.mp3", "2024.09.23-14.30.mp3"),
            ("11-27-2026_20-23-15.log", "2026.11.27-20.23.log"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw)
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

    def test_embedded_multiple_timestamps(self) -> None:
        raw = (
            "Backup started at 2026-11-27T20:23:26Z and finished on "
            "Nov 27, 2026 9:45 PM (log: 11/27/2026 21:45:10)."
        )
        expected = (
            "Backup started at 2026.11.27-20.23 and finished on "
            "2026.11.27-21.45 (log: 2026.11.27-21.45)."
        )
        res = convert_timestamps(raw)
        self.assertEqual(res.converted_text, expected)
        self.assertEqual(res.replacements, 3)

    def test_already_formatted_is_idempotent(self) -> None:
        text = "Meeting notes 2026.11.27-20.23 final"
        res = convert_timestamps(text)
        self.assertEqual(res.converted_text, text)
        self.assertEqual(res.replacements, 0)

    def test_invalid_dates_and_plain_text_untouched(self) -> None:
        unchanged_cases = [
            "Hello world, version 2.3.4",
            "Invalid date 2026-02-30 12:00:00 should stay",
            "Bad AM/PM 2026-11-27 15:00 PM should stay",
            "Just a time 20:23:26 without a date",
            "Phone 555-123-4567",
        ]
        for text in unchanged_cases:
            with self.subTest(text=text):
                res = convert_timestamps(text)
                self.assertEqual(res.converted_text, text)
                self.assertEqual(res.replacements, 0)

    def test_isolate_mode(self) -> None:
        # Single timestamp embedded in filename/text
        self.assertEqual(
            convert_timestamps("WIN_20210429_19_12_23_Pro", isolate=True),
            ("2021.04.29-19.12", 1),
        )
        self.assertEqual(
            convert_timestamps("2022-12-24 21-40-20_transcription", isolate=True),
            ("2022.12.24-21.40", 1),
        )
        self.assertEqual(
            convert_timestamps("240923_1430.mp3", isolate=True),
            ("2024.09.23-14.30", 1),
        )
        self.assertEqual(
            convert_timestamps("dictation140 2022 08 26 16 53 54", isolate=True),
            ("2022.08.26-16.53", 1),
        )
        # Already-formatted timestamp surrounded by text gets isolated
        self.assertEqual(
            convert_timestamps("Meeting notes 2026.11.27-20.23 final", isolate=True),
            ("2026.11.27-20.23", 1),
        )
        # Already isolated & formatted is idempotent (replacements == 0)
        self.assertEqual(
            convert_timestamps("2026.11.27-20.23", isolate=True),
            ("2026.11.27-20.23", 0),
        )
        # Multiple timestamps joined in order of appearance
        raw = (
            "WIN_20210429_19_12_23_Pro, 2022-12-24 21-40-20_transcription, "
            "240923_1430.mp3, 2021-03-24 11-31-50, dictation140 2022 08 26 16 53 54"
        )
        self.assertEqual(
            convert_timestamps(raw, isolate=True),
            (
                "2021.04.29-19.12\n2022.12.24-21.40\n2024.09.23-14.30\n"
                "2021.03.24-11.31\n2022.08.26-16.53",
                5,
            ),
        )
        self.assertEqual(
            convert_timestamps(raw, isolate=True, joiner=", "),
            (
                "2021.04.29-19.12, 2022.12.24-21.40, 2024.09.23-14.30, "
                "2021.03.24-11.31, 2022.08.26-16.53",
                5,
            ),
        )
        # Non-timestamp text is left untouched (never wiped)
        self.assertEqual(
            convert_timestamps("Hello world, no dates here", isolate=True),
            ("Hello world, no dates here", 0),
        )

    def test_output_format_presets_and_custom(self) -> None:
        raw = "WIN_20210429_19_12_23_Pro"
        self.assertEqual(
            convert_timestamps(raw, output_mode="isolate", output_format="yyyy.MM.dd-HH.mm.ss"),
            ("2021.04.29-19.12.23", 1),
        )
        self.assertEqual(
            convert_timestamps(raw, output_mode="isolate", output_format="yyyy-MM-dd HH:mm"),
            ("2021-04-29 19:12", 1),
        )
        self.assertEqual(
            convert_timestamps(raw, output_mode="isolate", output_format="yyyy.MM.dd"),
            ("2021.04.29", 1),
        )
        self.assertEqual(
            convert_timestamps(raw, output_mode="isolate", output_format="yyyyMMdd_HHmm"),
            ("20210429_1912", 1),
        )
        # Re-converting an existing yyyy.MM.dd-HH.mm timestamp into another format works
        self.assertEqual(
            convert_timestamps("2026.11.27-20.23", output_format="yyyy-MM-dd HH:mm"),
            ("2026-11-27 20:23", 1),
        )
        # Already matching the active output format is idempotent
        self.assertEqual(
            convert_timestamps("2026-11-27 20:23", output_format="yyyy-MM-dd HH:mm"),
            ("2026-11-27 20:23", 0),
        )

    def test_file_rename_prefix_mode(self) -> None:
        cases = [
            ("WIN_20210429_19_12_23_Pro.jpg", "2021.04.29-19.12 WIN_Pro.jpg"),
            ("WIN_20210429_19_12_23_Pro", "2021.04.29-19.12 WIN_Pro"),
            ("2022-12-24 21-40-20_transcription.txt", "2022.12.24-21.40 transcription.txt"),
            ("240923_1430.mp3", "2024.09.23-14.30.mp3"),
            ("2021-03-24 11-31-50", "2021.03.24-11.31"),
            ("dictation140 2022 08 26 16 53 54.wav", "2022.08.26-16.53 dictation140.wav"),
            ("Screenshot 2022-12-24 214020.png", "2022.12.24-21.40 Screenshot.png"),
            (r"C:\Videos\2022-12-24 21-40-20_demo.mp4", r"C:\Videos\2022.12.24-21.40 demo.mp4"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw, output_mode="prefix")
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

        # Strip file extension option
        self.assertEqual(
            convert_timestamps("WIN_20210429_19_12_23_Pro.jpg", output_mode="prefix", strip_ext=True),
            ("2021.04.29-19.12 WIN_Pro", 1),
        )
        self.assertEqual(
            convert_timestamps("240923_1430.mp3", output_mode="prefix", strip_ext=True),
            ("2024.09.23-14.30", 1),
        )

        # Already prefixed filename is idempotent
        self.assertEqual(
            convert_timestamps("2021.04.29-19.12 WIN_Pro.jpg", output_mode="prefix"),
            ("2021.04.29-19.12 WIN_Pro.jpg", 0),
        )

        # Multi-line batch of filenames
        batch = "WIN_20210429_19_12_23_Pro.jpg\n240923_1430.mp3\nno_date.txt"
        expected_batch = "2021.04.29-19.12 WIN_Pro.jpg\n2024.09.23-14.30.mp3\nno_date.txt"
        self.assertEqual(
            convert_timestamps(batch, output_mode="prefix"),
            (expected_batch, 2),
        )

    def test_two_digit_years_always_prepend_20_and_seconds_truncated(self) -> None:
        cases = [
            # 2-digit years across decades (including 70-99) ALWAYS prepend "20"
            ("99-12-31 23:59:59", "2099.12.31-23.59"),
            ("85/04/19 07:45:59", "2085.04.19-07.45"),
            ("11/27/99 8:23:59 PM", "2099.11.27-20.23"),
            ("05/06/75 14:30:59", "2075.05.06-14.30"),
            ("750923_143059.mp3", "2075.09.23-14.30.mp3"),
            # 2-digit year variants of existing & new patterns (seconds = 59 -> truncated, never rounded)
            ("26.11.27-20.23.59", "2026.11.27-20.23"),
            ("26.11.27-20.23", "2026.11.27-20.23"),
            ("22-12-24 21-40-59_transcription", "2022.12.24-21.40_transcription"),
            ("22_08_26_16_53_59.wav", "2022.08.26-16.53.wav"),
            ("dictation140 22 08 26 16 53 59", "dictation140 2022.08.26-16.53"),
            ("WIN_210429_19_12_59_Pro", "WIN_2021.04.29-19.12_Pro"),
            ("240923_143059.mp3", "2024.09.23-14.30.mp3"),
            ("240923_143059123.jpg", "2024.09.23-14.30.jpg"),
            ("rec_240923143059.wav", "rec_2024.09.23-14.30.wav"),
            ("22-12-24_214059.mp4", "2022.12.24-21.40.mp4"),
            ("Nov 27, '26 8:23:59 PM", "2026.11.27-20.23"),
            ("Nov 27, 26 20:23:59", "2026.11.27-20.23"),
            ("27 Nov 26 20:23:59", "2026.11.27-20.23"),
            ("27-Nov-26 20:23:59", "2026.11.27-20.23"),
            ("27Nov26_202359", "2026.11.27-20.23"),
            ("Fri Nov 27 20:23:59 26", "2026.11.27-20.23"),
            ("27/11/26 20:23:59", "2026.11.27-20.23"),
            ("27.11.26 20:23:59", "2026.11.27-20.23"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw)
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

    def test_additional_incoming_patterns(self) -> None:
        cases = [
            # Apache / Nginx Common & Combined Log Format
            ("[27/Nov/2026:20:23:59 -0800]", "[2026.11.27-20.23]"),
            ("[27/Nov/26:20:23:59 +0000]", "[2026.11.27-20.23]"),
            # EXIF photo metadata timestamps
            ("EXIF 2024:09:23 14:30:59", "EXIF 2024.09.23-14.30"),
            ("EXIF 24:09:23 14:30:59", "EXIF 2024.09.23-14.30"),
            # Explicit h/m/s units (VODs, clips, recorders)
            ("clip_2024-09-23_14h30m59s.mp4", "clip_2024.09.23-14.30.mp4"),
            ("clip_24-09-23_14h30m59.mp4", "clip_2024.09.23-14.30.mp4"),
            ("240923_14h30m59s", "2024.09.23-14.30"),
            # Time-first (Windows Notepad F5, chat/email headers)
            ("8:23:59 PM 11/27/2026", "2026.11.27-20.23"),
            ("8:23:59 PM 11/27/26", "2026.11.27-20.23"),
            ("8:23 PM 11/27/26", "2026.11.27-20.23"),
            ("20:23:59 2026-11-27", "2026.11.27-20.23"),
            ("20:23:59 27.11.26", "2026.11.27-20.23"),
            ("8:23:59 PM on Nov 27, '26", "2026.11.27-20.23"),
            # CJK date-time
            ("2024年09月23日 14:30:59", "2024.09.23-14.30"),
            ("24年9月23日 14時30分59秒", "2024.09.23-14.30"),
            # Zoom / compact ISO with Z / milliseconds
            ("GMT20240923-143059_Recording.mp4", "GMT2024.09.23-14.30_Recording.mp4"),
            ("20261127T202359.987Z", "2026.11.27-20.23"),
            ("261127T202359Z", "2026.11.27-20.23"),
            ("report_202212242140.pdf", "report_2022.12.24-21.40.pdf"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                res = convert_timestamps(raw)
                self.assertEqual(res.converted_text, expected)
                self.assertEqual(res.replacements, 1)

        # Invalid 3-digit seconds like 20:23:999 must not partially match and leave ':999' behind
        self.assertEqual(
            convert_timestamps("2026-11-27 20:23:999"),
            ("2026-11-27 20:23:999", 0),
        )

    def test_two_digit_year_prefix_variable_controls_all_patterns(self) -> None:
        with mock.patch.object(converter, "TWO_DIGIT_YEAR_PREFIX", "19"):
            cases = [
                ("99-12-31 23:59:59", "1999.12.31-23.59"),
                ("11/27/99 8:23:59 PM", "1999.11.27-20.23"),
                ("05/06/75 14:30:59", "1975.05.06-14.30"),
                ("22-12-24 21-40-59_transcription", "1922.12.24-21.40_transcription"),
                ("22_08_26_16_53_59.wav", "1922.08.26-16.53.wav"),
                ("27/11/26 20:23:59", "1926.11.27-20.23"),
                ("240923_143059.mp3", "1924.09.23-14.30.mp3"),
                ("Nov 27, '85 8:23:59 PM", "1985.11.27-20.23"),
                ("8:23:59 PM 11/27/85", "1985.11.27-20.23"),
                # Explicit 4-digit years remain untouched
                ("2026-11-27T20:23:26Z", "2026.11.27-20.23"),
            ]
            for raw, expected in cases:
                with self.subTest(raw=raw):
                    res = convert_timestamps(raw)
                    self.assertEqual(res.converted_text, expected)
                    self.assertEqual(res.replacements, 1)


if __name__ == "__main__":
    unittest.main()
