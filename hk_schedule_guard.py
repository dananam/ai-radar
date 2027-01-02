#!/usr/bin/env python3
"""HKT weekday & Hong Kong public holiday guard for AI Radar scheduled runs.

Uses the official Hong Kong Government 1823 public holiday JSON feed
(https://www.1823.gov.hk/common/ical/en.json) with a verified 2026-2027
GovHK gazetted general holiday fallback if 1823 is temporarily unreachable.
Zero external dependencies (Python 3.10+ stdlib only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

HK_TZ = ZoneInfo("Asia/Hong_Kong")
HK_HOLIDAYS_1823_URL = "https://www.1823.gov.hk/common/ical/en.json"

# Official GovHK gazetted General Holidays (fallback if 1823 API is unreachable)
FALLBACK_HK_HOLIDAYS: dict[str, str] = {
    # 2026 (https://www.gov.hk/en/about/abouthk/holiday/2026.htm)
    "2026-01-01": "The first day of January",
    "2026-02-17": "Lunar New Year's Day",
    "2026-02-18": "The second day of Lunar New Year",
    "2026-02-19": "The third day of Lunar New Year",
    "2026-04-03": "Good Friday",
    "2026-04-04": "The day following Good Friday",
    "2026-04-06": "The day following Ching Ming Festival",
    "2026-04-07": "The day following Easter Monday",
    "2026-05-01": "Labour Day",
    "2026-05-25": "The day following the Birthday of the Buddha",
    "2026-06-19": "Tuen Ng Festival",
    "2026-07-01": "Hong Kong Special Administrative Region Establishment Day",
    "2026-09-26": "The day following the Chinese Mid-Autumn Festival",
    "2026-10-01": "National Day",
    "2026-10-19": "The day following Chung Yeung Festival",
    "2026-12-25": "Christmas Day",
    "2026-12-26": "The first weekday after Christmas Day",
    # 2027 (https://www.gov.hk/en/about/abouthk/holiday/2027.htm)
    "2027-01-01": "The first day of January",
    "2027-02-06": "Lunar New Year's Day",
    "2027-02-08": "The third day of Lunar New Year",
    "2027-02-09": "The fourth day of Lunar New Year",
    "2027-03-26": "Good Friday",
    "2027-03-27": "The day following Good Friday",
    "2027-03-29": "Easter Monday",
    "2027-04-05": "Ching Ming Festival",
    "2027-05-01": "Labour Day",
    "2027-05-13": "The Birthday of the Buddha",
    "2027-06-09": "Tuen Ng Festival",
    "2027-07-01": "Hong Kong Special Administrative Region Establishment Day",
    "2027-09-16": "The day following the Chinese Mid-Autumn Festival",
    "2027-10-01": "National Day",
    "2027-10-08": "Chung Yeung Festival",
    "2027-12-25": "Christmas Day",
    "2027-12-27": "The first weekday after Christmas Day",
}

WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def _parse_yyyymmdd(value: str) -> dt.date | None:
    digits = "".join(ch for ch in str(value) if ch.isdigit())
    if len(digits) < 8:
        return None
    try:
        return dt.date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def parse_1823_holidays(raw_text: str) -> tuple[dict[str, str], set[int]]:
    """Parse 1823 jCal-style JSON into ({'YYYY-MM-DD': summary}, covered_years)."""
    cleaned = raw_text.lstrip("\ufeff").strip()
    payload = json.loads(cleaned)
    calendars = payload.get("vcalendar")
    if not isinstance(calendars, list) or not calendars:
        raise ValueError("Invalid 1823 JSON: missing vcalendar list")

    holidays: dict[str, str] = {}
    years: set[int] = set()
    for cal in calendars:
        events = cal.get("vevent") if isinstance(cal, dict) else None
        if not isinstance(events, list):
            continue
        for ev in events:
            if not isinstance(ev, dict):
                continue
            dtstart_raw = ev.get("dtstart")
            start_val = dtstart_raw[0] if isinstance(dtstart_raw, list) and dtstart_raw else dtstart_raw
            start_date = _parse_yyyymmdd(start_val) if start_val else None
            if not start_date:
                continue

            summary = str(ev.get("summary") or "Hong Kong Public Holiday").strip()
            dtend_raw = ev.get("dtend")
            end_val = dtend_raw[0] if isinstance(dtend_raw, list) and dtend_raw else dtend_raw
            end_date = _parse_yyyymmdd(end_val) if end_val else None

            # In iCalendar DATE events, DTEND is exclusive (usually DTSTART + 1 day).
            if end_date and end_date > start_date:
                cur = start_date
                while cur < end_date:
                    holidays[cur.isoformat()] = summary
                    years.add(cur.year)
                    cur += dt.timedelta(days=1)
            else:
                holidays[start_date.isoformat()] = summary
                years.add(start_date.year)

    if not holidays:
        raise ValueError("Invalid 1823 JSON: no vevent holiday dates found")
    return holidays, years


def fetch_1823_holidays(timeout: int = 10, url: str = HK_HOLIDAYS_1823_URL) -> tuple[dict[str, str], set[int]]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "AIRadarScheduleGuard/1.0 (+https://github.com/dananam/ai-radar)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8-sig")
    return parse_1823_holidays(raw)


def load_hk_holidays(target_year: int, *, offline: bool = False, timeout: int = 10) -> tuple[dict[str, str], str]:
    """Return (holidays_map, source_label) with live 1823 primary and GovHK fallback."""
    if not offline:
        try:
            live_holidays, years = fetch_1823_holidays(timeout=timeout)
            if target_year in years:
                return live_holidays, "1823_live"
            # Live feed succeeded but does not cover target_year yet; merge fallback if available.
            merged = dict(FALLBACK_HK_HOLIDAYS)
            merged.update(live_holidays)
            return merged, "1823_live_plus_fallback"
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            print(
                f"Warning: failed to load live 1823 HK holidays ({exc}); using GovHK fallback table.",
                file=sys.stderr,
            )
    return dict(FALLBACK_HK_HOLIDAYS), "govhk_fallback"


def evaluate_schedule_guard(
    target_date: dt.date | None = None,
    *,
    offline: bool = False,
    timeout: int = 10,
) -> dict[str, Any]:
    """Evaluate whether a scheduled run should execute on target_date (HKT)."""
    hkt_date = target_date or dt.datetime.now(HK_TZ).date()
    iso_date = hkt_date.isoformat()
    weekday_name = WEEKDAY_NAMES[hkt_date.weekday()]

    if hkt_date.weekday() >= 5:
        return {
            "should_run": False,
            "reason": "weekend",
            "hkt_date": iso_date,
            "weekday": weekday_name,
            "holiday_name": "",
            "holiday_source": "calendar_weekday",
        }

    holidays, source = load_hk_holidays(hkt_date.year, offline=offline, timeout=timeout)
    holiday_name = holidays.get(iso_date, "")
    if holiday_name:
        return {
            "should_run": False,
            "reason": "hk_public_holiday",
            "hkt_date": iso_date,
            "weekday": weekday_name,
            "holiday_name": holiday_name,
            "holiday_source": source,
        }

    return {
        "should_run": True,
        "reason": "working_day",
        "hkt_date": iso_date,
        "weekday": weekday_name,
        "holiday_name": "",
        "holiday_source": source,
    }


def _sanitize_github_output_value(value: Any) -> str:
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def write_github_output(output_path: str, result: dict[str, Any]) -> None:
    path = Path(output_path)
    lines = [
        f"should_run={'true' if result['should_run'] else 'false'}",
        f"reason={_sanitize_github_output_value(result['reason'])}",
        f"hkt_date={_sanitize_github_output_value(result['hkt_date'])}",
        f"weekday={_sanitize_github_output_value(result['weekday'])}",
        f"holiday_name={_sanitize_github_output_value(result['holiday_name'])}",
        f"holiday_source={_sanitize_github_output_value(result['holiday_source'])}",
    ]
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check whether today (HKT) is a working day (Mon-Fri, non-HK public holiday)."
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Optional HKT date to evaluate in YYYY-MM-DD format (defaults to today in Asia/Hong_Kong).",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip fetching 1823 API and use the bundled GovHK fallback holiday table.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        help="HTTP timeout in seconds when fetching 1823 JSON (default: 10).",
    )
    parser.add_argument(
        "--github-output",
        type=str,
        default=os.environ.get("GITHUB_OUTPUT"),
        help="Path to $GITHUB_OUTPUT file (defaults to GITHUB_OUTPUT env var if set).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON output.",
    )
    parser.add_argument(
        "--exit-nonzero-on-skip",
        action="store_true",
        help="Exit with code 2 when should_run is false (default exits 0 for Actions step gating).",
    )
    args = parser.parse_args()

    target_date = dt.date.fromisoformat(args.date) if args.date else None
    result = evaluate_schedule_guard(target_date, offline=args.offline, timeout=args.timeout)

    if args.github_output:
        write_github_output(args.github_output, result)

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        if result["should_run"]:
            print(
                f"RUN: {result['hkt_date']} ({result['weekday']}, HKT) is a Hong Kong working day "
                f"[source={result['holiday_source']}]."
            )
        elif result["reason"] == "weekend":
            print(f"SKIP: {result['hkt_date']} ({result['weekday']}, HKT) is a weekend.")
        else:
            print(
                f"SKIP: {result['hkt_date']} ({result['weekday']}, HKT) is a Hong Kong public holiday: "
                f"{result['holiday_name']} [source={result['holiday_source']}]."
            )

    if args.exit_nonzero_on_skip and not result["should_run"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
