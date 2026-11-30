"""Held-out tests for bugfix-long-stay-boundary. Never copied into the repository the agent sees."""
import unittest

from harborline.berths import alerts, rules
from harborline.berths.service import BerthService
from harborline.core import clock, money
from harborline.models.berths import Berth, STATUS_FREE


def make(status=STATUS_FREE):
    return Berth(id="BR-0001-A", name="Boundary berth", length_m=12.5, depth_m=2.0, status=status)


def undiscounted(berth, days):
    return money.add(money.multiply(rules.berth_base_charge(berth), days), rules.berth_surcharge(berth, days),
                     rules.berth_handling_fee(berth))


class LongStayBoundaryTest(unittest.TestCase):
    def test_exactly_the_threshold_is_discounted(self):
        days = rules.BERTH_LONG_STAY_DAYS
        expected = money.apply_percent(undiscounted(make(), days), -rules.BERTH_LONG_STAY_DISCOUNT)
        self.assertAlmostEqual(rules.quote_berth(make(), days), expected, places=6)
        self.assertLess(rules.quote_berth(make(), days), undiscounted(make(), days))

    def test_one_day_short_is_not_discounted(self):
        days = rules.BERTH_LONG_STAY_DAYS - 1
        self.assertAlmostEqual(rules.quote_berth(make(), days), undiscounted(make(), days), places=6)

    def test_one_day_over_is_still_discounted(self):
        days = rules.BERTH_LONG_STAY_DAYS + 1
        expected = money.apply_percent(undiscounted(make(), days), -rules.BERTH_LONG_STAY_DISCOUNT)
        self.assertAlmostEqual(rules.quote_berth(make(), days), expected, places=6)

    def test_overdue_at_exactly_the_threshold(self):
        service = BerthService()
        busy = service.register("Occupied berth", 12.5, 2.0)
        service.begin(busy.id)
        service.register("Free berth", 9.0, 1.5)
        today = clock.add_days("2026-03-01", rules.BERTH_LONG_STAY_DAYS)
        self.assertEqual([b.id for b in alerts.overdue_berths(service, "2026-03-01", today)], [busy.id])
        self.assertEqual(len(alerts.berth_alert_lines(service, "2026-03-01", today)), 1)

    def test_not_overdue_one_day_before_the_threshold(self):
        service = BerthService()
        busy = service.register("Occupied berth", 12.5, 2.0)
        service.begin(busy.id)
        today = clock.add_days("2026-03-01", rules.BERTH_LONG_STAY_DAYS - 1)
        self.assertEqual(alerts.overdue_berths(service, "2026-03-01", today), [])
