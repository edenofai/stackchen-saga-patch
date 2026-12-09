import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from stackchan.device import Device


class DeviceTimezoneTest(unittest.IsolatedAsyncioTestCase):
    async def test_local_date_changes_at_the_robots_midnight(self):
        device = Device(None, {"version": 3, "timezone": "CST-8"}, "http://bridge/vision")
        with patch("stackchan.device.datetime") as clock:
            clock.now.return_value = datetime(2026, 12, 9, 15, 59, tzinfo=timezone.utc)
            self.assertEqual(device.local_now().isoformat(), "2026-12-09T23:59:00+08:00")
            clock.now.return_value = datetime(2026, 12, 9, 16, tzinfo=timezone.utc)
            self.assertEqual(device.local_now().isoformat(), "2026-12-10T00:00:00+08:00")

    async def test_invalid_or_missing_timezone_falls_back_to_the_bridge(self):
        now = datetime(2026, 12, 9, 16, tzinfo=timezone.utc)
        with patch("stackchan.device.datetime") as clock:
            clock.now.return_value = now
            invalid = [{"timezone": value} for value in
                       (None, True, 480, "", "CST", "Asia/Shanghai", "EST5EDT", "IST-5:60", "BIT12:01", "LINT-14:01")]
            for field in [{}, *invalid]:
                with self.subTest(field=field):
                    device = Device(None, {"version": 3, **field}, "http://bridge/vision")
                    self.assertIsNone(device.timezone)
                    self.assertEqual(device.local_now().isoformat(), now.astimezone().isoformat())

            for tz, expected in [("BIT12", "-12:00"), ("GMT0", "+00:00"), ("IST-5:30", "+05:30"), ("LINT-14", "+14:00")]:
                with self.subTest(tz=tz):
                    device = Device(None, {"version": 3, "timezone": tz}, "http://bridge/vision")
                    self.assertIsNotNone(device.timezone)
                    self.assertTrue(device.local_now().isoformat().endswith(expected))
