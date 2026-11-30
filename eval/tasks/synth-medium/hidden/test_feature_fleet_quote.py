"""Held-out tests for feature-fleet-quote. Never copied into the repository the agent sees."""
import unittest

from harborline.berths import rules
from harborline.core import money
from harborline.core.validation import Invalid
from harborline.models.berths import Berth, STATUS_FREE, STATUS_OCCUPIED, STATUS_RETIRED


def make(n, status=STATUS_FREE, length_m=12.5, depth_m=2.0):
    return Berth(id=f"BR-000{n}-A", name=f"Berth {n}", length_m=length_m, depth_m=depth_m, status=status)


class FleetQuoteTest(unittest.TestCase):
    def test_two_berths_add_up_without_discount(self):
        berths = [make(1), make(2, length_m=8.0)]
        expected = money.add(rules.quote_berth(berths[0], 4), rules.quote_berth(berths[1], 4))
        self.assertAlmostEqual(rules.fleet_quote_berths(berths, 4), expected, places=6)

    def test_three_berths_get_the_fleet_discount(self):
        berths = [make(1), make(2, length_m=8.0), make(3, status=STATUS_OCCUPIED, depth_m=30.0)]
        plain = money.add(*(rules.quote_berth(b, 4) for b in berths))
        self.assertAlmostEqual(rules.fleet_quote_berths(berths, 4), money.apply_percent(plain, -5.0), places=6)
        self.assertEqual(rules.BERTH_FLEET_DISCOUNT, 5.0)

    def test_ineligible_berths_are_skipped_and_do_not_count_towards_the_discount(self):
        berths = [make(1), make(2), make(3, status=STATUS_RETIRED)]
        expected = money.add(rules.quote_berth(berths[0], 2), rules.quote_berth(berths[1], 2))
        self.assertAlmostEqual(rules.fleet_quote_berths(berths, 2), expected, places=6)

    def test_empty_or_nothing_chargeable_is_zero(self):
        self.assertEqual(rules.fleet_quote_berths([], 3), 0.0)
        self.assertEqual(rules.fleet_quote_berths([make(1, status=STATUS_RETIRED)], 3), 0.0)

    def test_rejects_non_positive_days(self):
        with self.assertRaises(Invalid):
            rules.fleet_quote_berths([make(1)], 0)

    def test_result_is_rounded_money(self):
        total = rules.fleet_quote_berths([make(1, length_m=7.77), make(2, length_m=3.33), make(3, length_m=1.11)], 5)
        self.assertEqual(total, money.round_money(total))
