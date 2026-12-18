"""S13-2: batch schedule — start time + every N days → incremental publishAt (pure)."""
import unittest
from datetime import datetime, timezone

from luna_studio.schedule import schedule_times

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


class ScheduleTimesTest(unittest.TestCase):
    def test_every_n_days_in_utc(self):
        self.assertEqual(schedule_times("2026-12-20T12:00:00Z", 2, 3, now=NOW),
                         ["2026-12-20T12:00:00Z", "2026-12-22T12:00:00Z", "2026-12-24T12:00:00Z"])

    def test_offset_input_converted(self):
        self.assertEqual(schedule_times("2026-12-20T20:00:00+08:00", 1, 2, now=NOW),
                         ["2026-12-20T12:00:00Z", "2026-12-21T12:00:00Z"])

    def test_start_must_be_in_the_future(self):
        with self.assertRaises(ValueError):
            schedule_times("2026-12-18T09:00:00Z", 1, 1, now=NOW)

    def test_interval_and_count_validated(self):
        for days in (0, -1, 61, "x"):
            with self.assertRaises(ValueError, msg=days):
                schedule_times("2026-12-20T12:00:00Z", days, 1, now=NOW)
        self.assertEqual(schedule_times("2026-12-20T12:00:00Z", 1, 0, now=NOW), [])

    def test_bad_start(self):
        for bad in ("", "tomorrow", None):
            with self.assertRaises(ValueError):
                schedule_times(bad, 1, 1, now=NOW)


if __name__ == "__main__":
    unittest.main()
