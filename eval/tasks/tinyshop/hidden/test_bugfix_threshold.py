"""Held-out tests for bugfix-threshold. Never copied into the repository the agent sees."""
import unittest
from types import SimpleNamespace

from tinyshop import analytics, reports


def orders(*totals):
    return [SimpleNamespace(total=t) for t in totals]


class ThresholdTest(unittest.TestCase):
    def test_finance_report_includes_orders_exactly_at_the_minimum(self):
        self.assertEqual(reports.summarise(orders(50, 100, 150), 100), {"total": 250, "count": 2})

    def test_finance_report_still_excludes_orders_below_the_minimum(self):
        self.assertEqual(reports.summarise(orders(99.99, 100.01), 100), {"total": 100.01, "count": 1})

    def test_dashboard_includes_purchases_exactly_at_the_threshold(self):
        self.assertEqual(analytics.big_spenders(orders(50, 100, 150), 100), {"total": 250, "count": 2})

    def test_precise_dashboard_includes_purchases_exactly_at_the_threshold(self):
        self.assertEqual(analytics.big_spenders_precise(orders(20.125, 5), 20.125), {"total": 20.125, "count": 1})

    def test_everything_at_the_threshold_counts(self):
        self.assertEqual(reports.summarise(orders(10, 10, 10), 10)["count"], 3)
        self.assertEqual(analytics.big_spenders(orders(10, 10, 10), 10)["count"], 3)
