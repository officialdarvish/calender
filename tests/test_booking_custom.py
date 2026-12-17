"""Public package checkout accepts custom quantities in five-lesson increments."""

import tempfile
import unittest
from pathlib import Path

from masi import packages
from masi.lifecycle import LifecycleSchedule


class BookingCustomQuantityTests(unittest.TestCase):
    def test_existing_custom_tariffs_apply_only_in_steps_of_five(self):
        with tempfile.TemporaryDirectory() as directory:
            schedule = LifecycleSchedule(Path(directory) / "schedule.sqlite3")
            with schedule.write() as db:
                prices = {duration: dict.fromkeys(group) for duration, group in packages.prices(db).items()}
                prices["25"]["custom"] = "9.99"
                packages.set_prices(db, prices)
                for count in (5, 10, 95, 100):
                    with self.subTest(count=count):
                        packages.quote(db, 25, count, "custom")
                for count in (0, 4, 6, 9, 96, 101):
                    with self.subTest(count=count), self.assertRaisesRegex(ValueError, "invalid package"):
                        packages.quote(db, 25, count, "custom")
