"""S13-3: YouTube upload quota guard (pure day/allowance logic + the small store)."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone

from luna_studio.quota import QuotaStore, allowance, next_reset, used_today

# 2026-12-18 10:00 UTC = 2026-12-18 02:00 in Los Angeles (PST, UTC-8)
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=timezone.utc)


class QuotaDayTest(unittest.TestCase):
    def test_counts_only_the_current_pacific_day(self):
        log = ["2026-12-18T09:00:00Z",   # 01:00 PT today
               "2026-12-18T07:59:00Z",   # 23:59 PT yesterday
               "2026-12-17T12:00:00Z",   # yesterday
               "garbage"]
        self.assertEqual(used_today(log, NOW), 1)

    def test_allowance(self):
        log = ["2026-12-18T09:00:00Z"] * 3
        self.assertEqual(allowance(log, 5, NOW), 2)
        self.assertEqual(allowance(log, 5, NOW, reserved=2), 0)
        self.assertEqual(allowance(log * 3, 5, NOW), 0)
        self.assertIsNone(allowance(log, 0, NOW))          # 0 = no limit

    def test_next_reset_is_pacific_midnight(self):
        self.assertEqual(next_reset(NOW), datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc))
        summer = datetime(2026, 7, 1, 10, 0, tzinfo=timezone.utc)           # PDT, UTC-7
        self.assertEqual(next_reset(summer), datetime(2026, 7, 2, 7, 0, tzinfo=timezone.utc))


class QuotaStoreTest(unittest.TestCase):
    def test_record_persist_and_prune(self):
        with tempfile.TemporaryDirectory() as d:
            store = QuotaStore(d)
            store.record(datetime(2026, 11, 1, tzinfo=timezone.utc))      # old: pruned
            store.record(NOW)
            again = QuotaStore(d)
            self.assertEqual(again.log(), ["2026-12-18T10:00:00Z"])
            with open(os.path.join(d, "quota.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f)["uploads"], ["2026-12-18T10:00:00Z"])

    def test_corrupt_file_is_empty_log(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "quota.json"), "w") as f:
                f.write("{not json")
            self.assertEqual(QuotaStore(d).log(), [])


if __name__ == "__main__":
    unittest.main()
