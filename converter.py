"""Regex-based timestamp detector, formatter, and filename-rename helper.

Finds timestamps anywhere in a string and converts them to the configured output
format (default ``yyyy.MM.dd-HH.mm``). Seconds and sub-seconds are consumed and
truncated to match the target output pattern. Two-digit years are expanded
by prepending ``TWO_DIGIT_YEAR_PREFIX`` (default ``"20"``, e.g. ``24`` -> ``2024``).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

# Century prefix prepended to 2-digit years (e.g. "20" -> 2024, "19" -> 1924).
TWO_DIGIT_YEAR_PREFIX = "20"

DEFAULT_OUTPUT_FORMAT = "yyyy.MM.dd-HH.mm"
TARGET_FORMAT = "%Y.%m.%d-%H.%M"

FORMAT_PRESETS: list[tuple[str, str]] = [
    ("yyyy.MM.dd-HH.mm", "yyyy.MM.dd-HH.mm  (default)"),
    ("yyyy.MM.dd-HH.mm.ss", "yyyy.MM.dd-HH.mm.ss  (with seconds)"),
    ("yyyy-MM-dd HH:mm", "yyyy-MM-dd HH:mm  (ISO space)"),
    ("yyyy-MM-dd_HH-mm", "yyyy-MM-dd_HH-mm  (filename-safe ISO)"),
    ("yyyy.MM.dd", "yyyy.MM.dd  (date only)"),
    ("yyyyMMdd_HHmm", "yyyyMMdd_HHmm  (compact)"),
]

_TOKEN_TO_STRFTIME: list[tuple[str, str]] = [
    ("yyyy", "%Y"),
    ("YYYY", "%Y"),
    ("yy", "%y"),
    ("YY", "%y"),
    ("MMM", "%b"),
    ("MM", "%m"),
    ("dd", "%d"),
    ("DD", "%d"),
    ("HH", "%H"),
    ("hh", "%I"),
    ("mm", "%M"),
    ("ss", "%S"),
    ("SS", "%S"),
    ("tt", "%p"),
]
_TOKEN_RE = re.compile("|".join(re.escape(tok) for tok, _ in _TOKEN_TO_STRFTIME))
_TOKEN_MAP = dict(_TOKEN_TO_STRFTIME)

_EXT_RE = re.compile(r"(\.(?:[A-Za-z][A-Za-z0-9]{0,7}|7z))$")
_WIN_PATH_PREFIX_RE = re.compile(r"^((?:[A-Za-z]:[\\/]|\\\\[^\\/]+[\\/])(?:.*[\\/])?)")


def format_to_strftime(fmt: str) -> str:
    """Convert a friendly format like ``yyyy.MM.dd-HH.mm`` into a Python strftime format."""
    if not fmt:
        return TARGET_FORMAT
    if "%" in fmt:
        return fmt
    return _TOKEN_RE.sub(lambda m: _TOKEN_MAP[m.group(0)], fmt)


def format_datetime(dt: datetime, output_format: str = DEFAULT_OUTPUT_FORMAT) -> str:
    """Format *dt* using either friendly tokens or strftime directives."""
    return dt.strftime(format_to_strftime(output_format))


MONTH_MAP: dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

_MONTH_NAMES = (
    r"Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|"
    r"Nov(?:ember)?|Dec(?:ember)?"
)
_WEEKDAYS = (
    r"(?:Mon(?:day)?|Tue(?:s(?:day)?)?|Wed(?:nesday)?|Thu(?:r(?:s(?:day)?)?)?|"
    r"Fri(?:day)?|Sat(?:urday)?|Sun(?:day)?)"
)
_YEAR_4_OR_2 = r"(?:(?:19|20)\d{2}|'?\d{2})"
_YEAR_4_OR_2_PLAIN = r"(?:(?:19|20)\d{2}|\d{2})"

# Time fragments: consume optional seconds + fractional seconds and prevent
# partial backtracking that would leave ":SS" dangling.
_TIME_COLON = (
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2})"
    r"(?::(?P<second>\d{2})(?:[.,]\d{1,9})?)?(?!:\d)"
)
_TIME_FLEX = (
    r"(?P<hour>\d{1,2})(?P<tsep>[:._-])(?P<minute>\d{2})"
    r"(?:(?P=tsep)(?P<second>\d{2})(?:[.,]\d{1,9})?)?(?!(?P=tsep)\d)"
)
_TIME_HMS_UNITS = (
    r"(?P<hour>\d{1,2})[hH](?P<minute>\d{2})"
    r"(?:[mM](?:(?P<second>\d{2})[sS]?)?)?(?![mMsS]\d)"
)
_AMPM = r"(?:\s*(?P<ampm>[AaPp]\.[Mm]\.(?!\w)|[AaPp][Mm]\b))?"
_TZ = r"(?:\s*(?P<tz>Z|[+-]\d{2}:?\d{2}|UTC|GMT)\b|(?P<tz_z>Z)(?!\w))?"


# ---------------------------------------------------------------------------
# Timestamp regex patterns (ordered from most specific to most general).
# You can add or tweak patterns here, then click "Reload Regex Patterns".
# ---------------------------------------------------------------------------
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # 1. Dot-dash target format WITH seconds (4- or 2-digit year):
    #    "2026.11.27-20.23.45", "26.11.27-20.23.45.123"
    (
        "target_with_seconds",
        re.compile(
            rf"(?<!\d)(?P<year>{_YEAR_4_OR_2_PLAIN})\.(?P<month>0[1-9]|1[0-2])\.(?P<day>0[1-9]|[12]\d|3[01])"
            r"-(?P<hour>[01]\d|2[0-3])\.(?P<minute>[0-5]\d)\.(?P<second>[0-5]\d)(?:[.,]\d{1,9})?(?!\d)"
        ),
    ),
    # 2. Dot-dash target format without seconds (4- or 2-digit year):
    #    "2026.11.27-20.23", "26.11.27-20.23"
    (
        "target_hm",
        re.compile(
            rf"(?<!\d)(?P<year>{_YEAR_4_OR_2_PLAIN})\.(?P<month>0[1-9]|1[0-2])\.(?P<day>0[1-9]|[12]\d|3[01])"
            r"-(?P<hour>[01]\d|2[0-3])\.(?P<minute>[0-5]\d)(?!\.\d|\d)"
        ),
    ),
    # 3. Apache / Nginx Common & Combined Log Format (4- or 2-digit year):
    #    "27/Nov/2026:20:23:26 -0800", "27/Nov/26:20:23:26 +0000"
    (
        "apache_clf",
        re.compile(
            rf"(?<!\d)(?P<day>\d{{1,2}})/(?P<month_name>{_MONTH_NAMES})/(?P<year>{_YEAR_4_OR_2_PLAIN})"
            rf":(?P<hour>\d{{2}}):(?P<minute>\d{{2}})(?::(?P<second>\d{{2}})(?:[.,]\d{{1,9}})?)?(?!:\d)"
            rf"{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 4. EXIF colon-separated date (4- or 2-digit year):
    #    "2024:09:23 14:30:45", "24:09:23 14:30:45", "2024:09:23 14:30"
    (
        "exif_ymd",
        re.compile(
            rf"(?<!\d)(?<!:)(?P<year>{_YEAR_4_OR_2_PLAIN}):(?P<month>0[1-9]|1[0-2]):(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[T\s_]+{_TIME_COLON}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 5. CJK date-time (4- or 2-digit year, colon or 時/分/秒):
    #    "2024年09月23日 14:30:45", "24年9月23日 14時30分59秒"
    (
        "cjk_ymd",
        re.compile(
            rf"(?<!\d)(?P<year>{_YEAR_4_OR_2_PLAIN})年(?P<month>\d{{1,2}})月(?P<day>\d{{1,2}})日"
            r"(?:[T\s_]*)"
            r"(?P<hour>\d{1,2})(?:[:時时])(?P<minute>\d{1,2})"
            r"(?:(?::(?P<second>\d{1,2})|分(?:(?P<second_cjk>\d{1,2})秒?)?)|分)?(?!\d)"
        ),
    ),
    # 6. Explicit h/m/s unit timestamps (separated or compact date, 4- or 2-digit year):
    #    "2024-09-23 14h30m45s", "24-09-23_14h30m45", "20240923_14h30m45s", "240923-14h30"
    (
        "ymd_hms_units",
        re.compile(
            rf"(?<!\d)(?:(?P<year>{_YEAR_4_OR_2_PLAIN})(?P<sep>[-/._])(?P<month>0[1-9]|1[0-2])(?P=sep)(?P<day>0[1-9]|[12]\d|3[01])"
            rf"|(?P<c_year>{_YEAR_4_OR_2_PLAIN})(?P<c_month>0[1-9]|1[0-2])(?P<c_day>0[1-9]|[12]\d|3[01]))"
            rf"[T\s_-]+{_TIME_HMS_UNITS}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 7. 4-digit ISO 8601 / SQL / Log / Recorder:
    #    "2026-11-27T20:23:26Z", "2022-12-24 21-40-20_transcription", "Screen Shot 2022-12-24 at 9.40.20 PM.png"
    (
        "ymd",
        re.compile(
            rf"(?<!\d)(?P<year>(?:19|20)\d{{2}})(?P<sep>[-/._])(?P<month>\d{{1,2}})(?P=sep)(?P<day>\d{{1,2}})"
            rf"(?:[T\s_-]+|,\s*|\s+at\s+)"
            rf"{_TIME_FLEX}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 8. Separated YYYY-MM-DD or YY-MM-DD / YY_MM_DD with compact HHMMSS / HHMM:
    #    "Screenshot 2022-12-24 214020.png", "22-12-24_214020.mp4", "2026-11-27T202326.123Z"
    (
        "ymd_compact_time",
        re.compile(
            rf"(?<!\d)(?P<year>{_YEAR_4_OR_2_PLAIN})(?P<sep>[-._])(?P<month>0[1-9]|1[0-2])(?P=sep)(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[T\s_-](?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)(?:(?P<second>[0-5]\d)(?:[.,]\d{{1,9}})?)?{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 9. Space-separated YYYY MM DD HH MM [SS] and 2-digit YY MM DD HH MM [SS]:
    #    "dictation140 2022 08 26 16 53 54", "dictation140 22 08 26 16 53 54"
    (
        "ymd_spaced",
        re.compile(
            rf"(?<!\d)(?P<year>{_YEAR_4_OR_2_PLAIN})\s+(?P<month>0[1-9]|1[0-2])\s+(?P<day>0[1-9]|[12]\d|3[01])"
            r"\s+(?P<hour>[01]\d|2[0-3])\s+(?P<minute>[0-5]\d)(?:\s+(?P<second>[0-5]\d))?(?!\s+\d|\d)"
        ),
    ),
    # 10. Month-name first (4- or 2-digit year, optional seconds):
    #     "Nov 27, 2026 8:23:45 PM", "Nov 27, '26 8:23:45 PM", "Nov-27-26 20:23:45", "Nov27_26_20-23-45"
    (
        "mdy_named",
        re.compile(
            rf"(?:\b{_WEEKDAYS},?\s+)?"
            rf"\b(?P<month_name>{_MONTH_NAMES})\.?[\s_-]*(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+|[\s_-]+)(?P<year>{_YEAR_4_OR_2})"
            rf"(?:,?\s+(?:at\s+)?|\s*@\s*|[T_-]+)"
            rf"{_TIME_FLEX}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 11. Day then Month-name (RFC 2822 / EU prose / compact DTG, 4- or 2-digit year):
    #     "Fri, 27 Nov 2026 20:23:26 -0800", "27 Nov 26 20:23:59", "27-Nov-26 20:23:45", "27Nov26 20:23:45"
    (
        "dmy_named",
        re.compile(
            rf"(?:\b{_WEEKDAYS},?\s+)?"
            rf"(?<!\d)(?P<day>\d{{1,2}})(?:st|nd|rd|th)?[\s_-]*(?P<month_name>{_MONTH_NAMES})\.?[\s,_-]*(?P<year>{_YEAR_4_OR_2})"
            rf"(?:,?\s+(?:at\s+)?|\s*@\s*|[T_-]+)"
            rf"(?:{_TIME_FLEX}|(?P<c_hour>[01]\d|2[0-3])(?P<c_minute>[0-5]\d)(?P<c_second>[0-5]\d)?)"
            rf"{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 12. Unix ctime style (4- or 2-digit year):
    #     "Fri Nov 27 20:23:26 2026", "Fri Nov 27 20:23:26 26"
    (
        "ctime",
        re.compile(
            rf"(?:\b{_WEEKDAYS}\s+)?"
            rf"\b(?P<month_name>{_MONTH_NAMES})\s+(?P<day>\d{{1,2}})\s+"
            rf"{_TIME_COLON}\s+(?P<year>{_YEAR_4_OR_2_PLAIN})(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 13. Numeric 3-part dates (4-digit year MDY/DMY, plus 2-digit year MDY/DMY/YMD):
    #     "11/27/2026 8:23:45 PM", "11/27/26 8:23:45 PM", "27.11.26 20:23:45",
    #     "22-12-24 21-40-20_transcription", "22_08_26_16_53_54"
    (
        "numeric_3part",
        re.compile(
            rf"(?<!\d)(?P<part1>\d{{1,2}})(?P<sep>[-/._])(?P<part2>\d{{1,2}})(?P=sep)(?P<part3>(?:19|20)\d{{2}}|\d{{2}})"
            rf"(?:,?\s+(?:at\s+)?|[T\s_-]+)"
            rf"{_TIME_FLEX}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 14. Time-first followed by month-name date:
    #     "8:23:45 PM on Nov 27, 2026", "20:23:59, 27 Nov 26"
    (
        "time_first_named",
        re.compile(
            rf"(?<!\d){_TIME_COLON}{_AMPM}"
            rf"(?:,?\s+(?:on\s+)?)"
            rf"(?:(?P<m_month>{_MONTH_NAMES})\.?\s+(?P<m_day>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<m_year>{_YEAR_4_OR_2})"
            rf"|(?P<d_day>\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?P<d_month>{_MONTH_NAMES})\.?[\s,-]+(?P<d_year>{_YEAR_4_OR_2}))(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 15. Time-first followed by numeric date (e.g. Windows Notepad F5):
    #     "8:23 PM 11/27/2026", "8:23:45 PM 11/27/26", "20:23:45 2026-11-27", "20:23:45 27.11.26"
    (
        "time_first_numeric",
        re.compile(
            rf"(?<!\d){_TIME_COLON}{_AMPM}"
            rf"(?:,?\s+(?:on\s+)?)"
            rf"(?P<part1>(?:19|20)\d{{2}}|\d{{1,2}})(?P<sep>[-/.])(?P<part2>\d{{1,2}})(?P=sep)(?P<part3>(?:19|20)\d{{2}}|\d{{1,2}})(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 16. Compact 8-digit YYYYMMDD with separated time:
    #     "WIN_20210429_19_12_23_Pro", "20210429-19-12-23", "20210429 19:12:23"
    (
        "compact_ymd_sep_time",
        re.compile(
            rf"(?<!\d)(?P<year>(?:19|20)\d{{2}})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[_T\s-]{_TIME_FLEX}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 17. Compact 8-digit YYYYMMDD + compact time (with optional seconds, ms, AM/PM, TZ):
    #     "IMG_20261127_202326.jpg", "PXL_20210429_191223456.jpg", "20261127T202326.123Z"
    (
        "compact_ymd",
        re.compile(
            rf"(?<!\d)(?P<year>(?:19|20)\d{{2}})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[_T\s-](?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)"
            rf"(?:(?P<second>[0-5]\d)(?:[.,]?\d{{3}}|(?:\.\d{{1,9}}))?)?{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 18. Pure 14-digit YYYYMMDDHHMMSS & 12-digit YYYYMMDDHHMM:
    #     "backup_20221224214020.sql", "report_202212242140.pdf"
    (
        "compact_14_or_12_yyyy",
        re.compile(
            r"(?<!\d)(?P<year>(?:19|20)\d{2})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            r"(?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)(?P<second>[0-5]\d)?(?!\d)"
        ),
    ),
    # 19. Compact 6-digit YYMMDD with separated time:
    #     "WIN_210429_19_12_23_Pro", "240923-14-30-55", "240923_14_30"
    (
        "compact_yymmdd_sep_time",
        re.compile(
            rf"(?<!\d)(?P<year>\d{{2}})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[_T\s-]{_TIME_FLEX}{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 20. Compact 6-digit YYMMDD + compact time (with optional seconds, ms, AM/PM, TZ):
    #     "240923_1430.mp3", "240923_143055.mp3", "240923_143055123.jpg", "240923T143055Z"
    (
        "compact_yymmdd",
        re.compile(
            rf"(?<!\d)(?P<year>\d{{2}})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            rf"[_T\s-](?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)"
            rf"(?:(?P<second>[0-5]\d)(?:[.,]?\d{{3}}|(?:\.\d{{1,9}}))?)?{_AMPM}{_TZ}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    # 21. Pure 12-digit YYMMDDHHMMSS (2-digit year + compact time with seconds):
    #     "rec_240923143055.wav"
    (
        "compact_12_yy",
        re.compile(
            r"(?<!\d)(?P<year>\d{2})(?P<month>0[1-9]|1[0-2])(?P<day>0[1-9]|[12]\d|3[01])"
            r"(?P<hour>[01]\d|2[0-3])(?P<minute>[0-5]\d)(?P<second>[0-5]\d)(?!\d)"
        ),
    ),
]


class MatchResult(NamedTuple):
    converted_text: str
    replacements: int


def _parse_tz(tz_str: str | None) -> timezone | None:
    if not tz_str:
        return None
    upper = tz_str.upper()
    if upper in ("Z", "UTC", "GMT"):
        return timezone.utc
    cleaned = upper.replace(":", "")
    if len(cleaned) == 5 and cleaned[0] in "+-":
        sign = 1 if cleaned[0] == "+" else -1
        hours = int(cleaned[1:3])
        minutes = int(cleaned[3:5])
        if hours <= 23 and minutes <= 59:
            return timezone(timedelta(minutes=sign * (hours * 60 + minutes)))
    return None


def _normalize_hour(hour: int, ampm: str | None) -> int | None:
    if ampm:
        marker = ampm.replace(".", "").lower()
        if not (1 <= hour <= 12):
            return None
        if marker == "am":
            return 0 if hour == 12 else hour
        if marker == "pm":
            return 12 if hour == 12 else hour + 12
        return None
    if not (0 <= hour <= 23):
        return None
    return hour


def _expand_year(year_str: str) -> int:
    """Expand 2-digit years using ``TWO_DIGIT_YEAR_PREFIX`` (e.g. '24' -> 2024)."""
    cleaned = year_str.lstrip("'")
    if len(cleaned) == 2:
        prefix = str(TWO_DIGIT_YEAR_PREFIX).strip()
        if len(prefix) == 4 and prefix.isdigit():
            return int(prefix) + int(cleaned)
        return int(f"{prefix}{cleaned}")
    return int(cleaned)


def _resolve_three_numeric_parts(
    p1_str: str,
    p2_str: str,
    p3_str: str,
    sep: str,
    *,
    day_first: bool = False,
) -> tuple[int, int, int] | None:
    """Resolve ``(year, month, day)`` from 3 numeric date components."""
    p1, p2, p3 = int(p1_str), int(p2_str), int(p3_str)

    # 1. Explicit 4-digit year in first position (YYYY-MM-DD)
    if len(p1_str) == 4:
        if len(p3_str) == 4:
            return None
        return p1, p2, p3

    # 2. Explicit 4-digit year in third position (MM/DD/YYYY or DD/MM/YYYY)
    if len(p3_str) == 4:
        if p1 > 12 and p2 <= 12:
            return p3, p2, p1
        if p2 > 12 and p1 <= 12:
            return p3, p1, p2
        if day_first or sep == ".":
            return p3, p2, p1
        return p3, p1, p2

    # 3. All components are 1-2 digits (2-digit year -> expand with TWO_DIGIT_YEAR_PREFIX):
    if sep == "_":
        # Underscore filename dates use big-endian YY_MM_DD
        if len(p1_str) == 2:
            return _expand_year(p1_str), p2, p3
        return None

    # Unambiguous MM/DD/YY where middle number > 12 (e.g. 11/27/26, 11-27-26)
    if p2 > 12 and p1 <= 12 and len(p3_str) == 2:
        return _expand_year(p3_str), p1, p2

    # Unambiguous YY-MM-DD where first number > 31 (e.g. 99-11-27)
    if p1 > 31 and len(p1_str) == 2:
        return _expand_year(p1_str), p2, p3

    # Unambiguous MDY/DMY where third number > 31 (e.g. 11/27/99, 05/06/99)
    if p3 > 31 and len(p3_str) == 2:
        year = _expand_year(p3_str)
        if p1 > 12 and p2 <= 12:
            return year, p2, p1
        if day_first or sep == ".":
            return year, p2, p1
        return year, p1, p2

    # Dash-separated 2-digit padded YY-MM-DD (e.g. 22-12-24 21-40-20)
    if (
        sep == "-"
        and len(p1_str) == 2
        and len(p2_str) == 2
        and len(p3_str) == 2
        and 1 <= p2 <= 12
        and 1 <= p3 <= 31
    ):
        if day_first and p1 <= 31 and p2 <= 12 and p1 > 12:
            # Even with day_first, 22-12-24 in dash-timestamps is ISO short YY-MM-DD unless p2 > 12
            pass
        return _expand_year(p1_str), p2, p3

    # Slash, dot, or non-padded dash (MM/DD/YY or DD/MM/YY)
    if len(p3_str) != 2:
        return None
    year = _expand_year(p3_str)
    if p1 > 12 and p2 <= 12:
        return year, p2, p1
    if day_first or sep == ".":
        return year, p2, p1
    return year, p1, p2


def _build_datetime(
    kind: str,
    match: re.Match[str],
    *,
    day_first: bool = False,
    convert_tz: bool = False,
) -> datetime | None:
    groups = match.groupdict()

    if kind in ("numeric_3part", "time_first_numeric"):
        resolved = _resolve_three_numeric_parts(
            groups["part1"],
            groups["part2"],
            groups["part3"],
            groups["sep"],
            day_first=day_first,
        )
        if resolved is None:
            return None
        year, month, day = resolved
    elif kind == "time_first_named":
        if groups.get("m_month"):
            month = MONTH_MAP.get(groups["m_month"].lower())
            if month is None:
                return None
            day = int(groups["m_day"])
            year = _expand_year(groups["m_year"])
        else:
            month = MONTH_MAP.get((groups.get("d_month") or "").lower())
            if month is None:
                return None
            day = int(groups["d_day"])
            year = _expand_year(groups["d_year"])
    elif kind == "ymd_hms_units":
        y_raw = groups.get("year") or groups.get("c_year") or ""
        m_raw = groups.get("month") or groups.get("c_month") or ""
        d_raw = groups.get("day") or groups.get("c_day") or ""
        year = _expand_year(y_raw)
        month = int(m_raw)
        day = int(d_raw)
    elif "month_name" in groups:
        month = MONTH_MAP.get(groups["month_name"].lower())
        if month is None:
            return None
        day = int(groups["day"])
        year = _expand_year(groups["year"])
    else:
        year = _expand_year(groups["year"])
        month = int(groups["month"])
        day = int(groups["day"])

    hour_raw = groups.get("hour") if groups.get("hour") is not None else groups.get("c_hour")
    min_raw = groups.get("minute") if groups.get("minute") is not None else groups.get("c_minute")
    sec_raw = (
        groups.get("second")
        or groups.get("c_second")
        or groups.get("second_cjk")
    )
    if hour_raw is None or min_raw is None:
        return None

    hour = _normalize_hour(int(hour_raw), groups.get("ampm"))
    minute = int(min_raw)
    second = int(sec_raw) if sec_raw else 0

    if hour is None or not (0 <= minute <= 59) or not (0 <= second <= 59):
        return None

    try:
        dt = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None

    if convert_tz:
        tz = _parse_tz(groups.get("tz") or groups.get("tz_z"))
        if tz is not None:
            dt = dt.replace(tzinfo=tz).astimezone()

    return dt


def _find_timestamp_spans(
    text: str,
    *,
    day_first: bool = False,
    convert_tz: bool = False,
    output_format: str = DEFAULT_OUTPUT_FORMAT,
) -> list[tuple[int, int, str, str]]:
    """Return sorted non-overlapping ``(start, end, original, formatted)`` tuples."""
    strftime_fmt = format_to_strftime(output_format)
    claimed: list[tuple[int, int, str, str]] = []

    def overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e, _, _ in claimed)

    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if overlaps(start, end):
                continue

            dt = _build_datetime(kind, match, day_first=day_first, convert_tz=convert_tz)
            if dt is None:
                continue

            # strftime truncates seconds/sub-seconds when the target pattern omits %S
            formatted = dt.strftime(strftime_fmt)
            claimed.append((start, end, match.group(0), formatted))

    claimed.sort(key=lambda item: item[0])
    return claimed


def _prefix_filename_line(
    line: str,
    *,
    day_first: bool = False,
    convert_tz: bool = False,
    output_format: str = DEFAULT_OUTPUT_FORMAT,
    strip_ext: bool = False,
) -> tuple[str, int]:
    """Move the first timestamp in a filename line to the front and tidy separators."""
    if not line.strip():
        return line, 0

    lead_ws = line[: len(line) - len(line.lstrip(" \t"))]
    trail_ws = line[len(line.rstrip(" \t")) :]
    core = line.strip(" \t")

    dir_prefix = ""
    path_match = _WIN_PATH_PREFIX_RE.match(core)
    if path_match:
        dir_prefix = path_match.group(1)
        core = core[len(dir_prefix) :]

    ext = ""
    ext_match = _EXT_RE.search(core)
    if ext_match and ext_match.start() > 0:
        ext = ext_match.group(1)
        stem = core[: ext_match.start()]
    else:
        stem = core

    spans = _find_timestamp_spans(
        stem,
        day_first=day_first,
        convert_tz=convert_tz,
        output_format=output_format,
    )
    if not spans:
        return line, 0

    start, end, _orig, formatted = spans[0]
    before = stem[:start]
    after = stem[end:]

    before_clean = before.strip(" _-")
    after_clean = after.strip(" _-")
    if before_clean and after_clean:
        if before.endswith("_") or after.startswith("_"):
            connector = "_"
        elif before.endswith("-") and after.startswith("-"):
            connector = "-"
        else:
            connector = " "
        remaining = f"{before_clean}{connector}{after_clean}"
    else:
        remaining = before_clean or after_clean

    remaining = re.sub(r"\s{2,}", " ", remaining).strip(" _-")
    new_stem = f"{formatted} {remaining}" if remaining else formatted
    final_ext = "" if strip_ext else ext
    new_line = f"{lead_ws}{dir_prefix}{new_stem}{final_ext}{trail_ws}"
    changed = 1 if new_line != line else 0
    return new_line, changed


def convert_timestamps(
    text: str,
    *,
    day_first: bool = False,
    convert_tz: bool = False,
    isolate: bool = False,
    output_mode: str | None = None,
    output_format: str = DEFAULT_OUTPUT_FORMAT,
    joiner: str = "\n",
    strip_ext: bool = False,
) -> MatchResult:
    """Find timestamps in *text* and reformat them.

    *output_mode* controls behavior:
    - ``"replace"`` (default): replace timestamps in place inside *text*.
    - ``"isolate"``: return only the formatted timestamp(s), joined by *joiner*.
    - ``"prefix"``: file-rename helper — move each line's timestamp to the front of
      the filename, tidying leftover separators and optionally stripping extensions.

    For backwards compatibility, ``isolate=True`` selects ``output_mode="isolate"``
    when *output_mode* is not explicitly provided.
    """
    if not text:
        return MatchResult(text, 0)

    mode = output_mode if output_mode is not None else ("isolate" if isolate else "replace")

    if mode == "prefix":
        lines = text.splitlines(keepends=True)
        out_lines: list[str] = []
        total_changes = 0
        for raw_line in lines:
            eol = ""
            if raw_line.endswith("\r\n"):
                body, eol = raw_line[:-2], "\r\n"
            elif raw_line.endswith("\n"):
                body, eol = raw_line[:-1], "\n"
            elif raw_line.endswith("\r"):
                body, eol = raw_line[:-1], "\r"
            else:
                body = raw_line
            new_body, changed = _prefix_filename_line(
                body,
                day_first=day_first,
                convert_tz=convert_tz,
                output_format=output_format,
                strip_ext=strip_ext,
            )
            out_lines.append(new_body + eol)
            total_changes += changed
        result_text = "".join(out_lines)
        if total_changes == 0 or result_text == text:
            return MatchResult(text, 0)
        return MatchResult(result_text, total_changes)

    spans = _find_timestamp_spans(
        text,
        day_first=day_first,
        convert_tz=convert_tz,
        output_format=output_format,
    )

    if mode == "isolate":
        if not spans:
            return MatchResult(text, 0)
        isolated = joiner.join(formatted for _, _, _, formatted in spans)
        if isolated == text:
            return MatchResult(text, 0)
        return MatchResult(isolated, len(spans))

    replacements = sum(1 for _, _, orig, formatted in spans if formatted != orig)
    if replacements == 0:
        return MatchResult(text, 0)

    parts: list[str] = []
    cursor = 0
    for start, end, _orig, formatted in spans:
        parts.append(text[cursor:start])
        parts.append(formatted)
        cursor = end
    parts.append(text[cursor:])

    return MatchResult("".join(parts), replacements)
