"""Held-out tests for bugfix-surcharge-floor. Never copied into the repository the agent sees."""
import unittest

from harborline.core import money
from harborline.models.slipway import Haulout, STATUS_ON_HARD
from harborline.slipway import reports, rules
from harborline.slipway.service import demo_service

LONG = rules.SLIPWAY_LONG_STAY_DAYS


def busy(tonnes_lifted=12.5):
    return Haulout(id="HO-0001-A", name="Busy haul-out", tonnes_lifted=tonnes_lifted, cradle_width_m=2.0, status=STATUS_ON_HARD)


def plain_total(item, days):
    """Two parts only: the metered charge and the handling fee, as a short stay should cost."""
    return money.add(money.multiply(rules.haulout_base_charge(item), days), rules.haulout_handling_fee(item))


class SurchargeFloorTest(unittest.TestCase):
    def test_no_surcharge_below_the_threshold(self):
        for days in (1, 2, LONG - 1, LONG):
            with self.subTest(days=days):
                self.assertEqual(rules.haulout_surcharge(busy(), days), 0.0)

    def test_surcharge_grows_from_the_first_extra_day(self):
        one = rules.haulout_surcharge(busy(), LONG + 1)
        two = rules.haulout_surcharge(busy(), LONG + 2)
        self.assertAlmostEqual(one, money.multiply(rules.haulout_base_charge(busy()), 1 * rules.SLIPWAY_SURCHARGE_FACTOR), places=6)
        self.assertAlmostEqual(two, money.multiply(rules.haulout_base_charge(busy()), 2 * rules.SLIPWAY_SURCHARGE_FACTOR), places=6)

    def test_short_stay_quote_has_only_metered_charge_and_handling(self):
        self.assertAlmostEqual(rules.quote_haulout(busy(), 2), plain_total(busy(), 2), places=6)
        self.assertAlmostEqual(rules.quote_haulout(busy(), 3), plain_total(busy(), 3), places=6)

    def test_demo_sheet_grand_total_is_the_sum_of_plain_totals(self):
        service = demo_service()
        expected = money.add(*(plain_total(item, 2) for item in service.active()))
        self.assertAlmostEqual(reports.haulout_grand_total(service, 2), expected, places=6)
        rows = reports.haulout_summary(service, 2)
        busy_item = service.active()[0]
        self.assertAlmostEqual(rows[busy_item.id]["charge"], plain_total(busy_item, 2), places=6)
