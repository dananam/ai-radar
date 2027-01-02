import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import hk_schedule_guard as guard


SAMPLE_1823_JSON = "\ufeff" + json.dumps(
    {
        "vcalendar": [
            {
                "vevent": [
                    {
                        "dtstart": ["20270101", {"value": "DATE"}],
                        "dtend": ["20270102", {"value": "DATE"}],
                        "summary": "The first day of January",
                    },
                    {
                        "dtstart": ["20270208", {"value": "DATE"}],
                        "dtend": ["20270210", {"value": "DATE"}],
                        "summary": "Lunar New Year Holiday",
                    },
                    {
                        "dtstart": ["20280101", {"value": "DATE"}],
                        "dtend": ["20280102", {"value": "DATE"}],
                        "summary": "The first day of January",
                    },
                ]
            }
        ]
    }
)


class TestHkScheduleGuard(unittest.TestCase):
    def test_parse_1823_bom_and_date_range(self):
        holidays, years = guard.parse_1823_holidays(SAMPLE_1823_JSON)
        self.assertEqual(holidays["2027-01-01"], "The first day of January")
        self.assertEqual(holidays["2027-02-08"], "Lunar New Year Holiday")
        self.assertEqual(holidays["2027-02-09"], "Lunar New Year Holiday")
        self.assertNotIn("2027-02-10", holidays)
        self.assertIn(2027, years)
        self.assertIn(2028, years)

    def test_weekend_skips_without_network(self):
        # 2027-01-02 is Saturday; 2027-01-03 is Sunday
        for day_str, expected_wd in [("2027-01-02", "Saturday"), ("2027-01-03", "Sunday")]:
            with mock.patch.object(guard, "fetch_1823_holidays", side_effect=AssertionError("should not fetch")):
                res = guard.evaluate_schedule_guard(dt.date.fromisoformat(day_str))
            self.assertFalse(res["should_run"])
            self.assertEqual(res["reason"], "weekend")
            self.assertEqual(res["weekday"], expected_wd)

    def test_hk_public_holiday_weekday_skips(self):
        # 2027-01-01 (Friday) is New Year's Day
        res = guard.evaluate_schedule_guard(dt.date(2027, 1, 1), offline=True)
        self.assertFalse(res["should_run"])
        self.assertEqual(res["reason"], "hk_public_holiday")
        self.assertEqual(res["holiday_name"], "The first day of January")

        # 2027-02-09 (Tuesday) is the 4th day of Lunar New Year (substitute for Sunday 2nd day)
        res_lny = guard.evaluate_schedule_guard(dt.date(2027, 2, 9), offline=True)
        self.assertFalse(res_lny["should_run"])
        self.assertEqual(res_lny["reason"], "hk_public_holiday")

    def test_working_day_runs(self):
        # 2027-01-04 is Monday, not a HK public holiday
        res = guard.evaluate_schedule_guard(dt.date(2027, 1, 4), offline=True)
        self.assertTrue(res["should_run"])
        self.assertEqual(res["reason"], "working_day")
        self.assertEqual(res["weekday"], "Monday")

    def test_live_1823_used_when_available(self):
        live_map, live_years = guard.parse_1823_holidays(SAMPLE_1823_JSON)
        with mock.patch.object(guard, "fetch_1823_holidays", return_value=(live_map, live_years)):
            res = guard.evaluate_schedule_guard(dt.date(2027, 2, 8))
        self.assertFalse(res["should_run"])
        self.assertEqual(res["holiday_source"], "1823_live")
        self.assertEqual(res["holiday_name"], "Lunar New Year Holiday")

    def test_network_error_falls_back_to_govhk_table(self):
        with mock.patch.object(guard, "fetch_1823_holidays", side_effect=OSError("offline")):
            res = guard.evaluate_schedule_guard(dt.date(2027, 10, 1))
        self.assertFalse(res["should_run"])
        self.assertEqual(res["reason"], "hk_public_holiday")
        self.assertEqual(res["holiday_source"], "govhk_fallback")
        self.assertEqual(res["holiday_name"], "National Day")

    def test_github_output_writer(self):
        res = guard.evaluate_schedule_guard(dt.date(2027, 1, 1), offline=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "gh_output.txt"
            guard.write_github_output(str(out_file), res)
            content = out_file.read_text(encoding="utf-8")
        self.assertIn("should_run=false\n", content)
        self.assertIn("reason=hk_public_holiday\n", content)
        self.assertIn("hkt_date=2027-01-01\n", content)


if __name__ == "__main__":
    unittest.main()
