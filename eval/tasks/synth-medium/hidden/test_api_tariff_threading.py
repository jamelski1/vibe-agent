"""Held-out tests for api-tariff-threading. Never copied into the repository the agent sees."""
import unittest

from harborline.core import clock, money
from harborline.models.cargo import CargoLot, STATUS_MANIFESTED
from harborline.cargo import alerts, reports, rules
from harborline.cargo.service import CargoLotService

TARIFF = 1.5


def make(status=STATUS_MANIFESTED, tonnes=12.5, pallets=2.0):
    return CargoLot(id="CL-0001-A", name="Tariff cargo lot", tonnes=tonnes, pallets=pallets, status=status)


def expected(item, days, tariff):
    metered = money.multiply(money.multiply(rules.cargo_base_charge(item), days), tariff)
    total = money.add(metered, rules.cargo_surcharge(item, days), rules.cargo_handling_fee(item))
    if days >= rules.CARGO_LONG_STAY_DAYS:
        total = money.apply_percent(total, -rules.CARGO_LONG_STAY_DISCOUNT)
    return total


class TariffThreadingTest(unittest.TestCase):
    def setUp(self):
        self.service = CargoLotService()
        self.first = self.service.register("First cargo lot", 12.5, 2.0)
        self.service.begin(self.first.id)
        self.second = self.service.register("Second cargo lot", 7.25, 2.0)

    def test_rules_quote_takes_the_tariff(self):
        self.assertAlmostEqual(rules.quote_cargo(make(), 3, tariff=TARIFF), expected(make(), 3, TARIFF), places=6)
        self.assertAlmostEqual(rules.quote_cargo(make(), 3, TARIFF), expected(make(), 3, TARIFF), places=6)
        self.assertAlmostEqual(rules.quote_cargo(make(), 3), expected(make(), 3, 1.0), places=6)
        self.assertGreater(rules.quote_cargo(make(), 3, tariff=2.0), rules.quote_cargo(make(), 3))

    def test_service_charge_for_threads_the_tariff(self):
        item = self.service.find(self.first.id)
        self.assertAlmostEqual(self.service.charge_for(self.first.id, 2, tariff=TARIFF), expected(item, 2, TARIFF), places=6)
        self.assertAlmostEqual(self.service.charge_for(self.first.id, 2), expected(item, 2, 1.0), places=6)

    def test_service_charge_for_period_threads_the_tariff(self):
        item = self.service.find(self.second.id)
        end = clock.add_days("2026-03-01", 3)
        self.assertAlmostEqual(self.service.charge_for_period(self.second.id, "2026-03-01", end, tariff=TARIFF),
                               expected(item, 3, TARIFF), places=6)

    def test_reports_summary_and_grand_total_thread_the_tariff(self):
        rows = reports.cargo_summary(self.service, 2, tariff=TARIFF)
        for item in self.service.active():
            self.assertAlmostEqual(rows[item.id]["charge"], expected(item, 2, TARIFF), places=6)
        self.assertAlmostEqual(reports.cargo_grand_total(self.service, 2, tariff=TARIFF),
                               money.add(*(expected(i, 2, TARIFF) for i in self.service.active())), places=6)
        self.assertAlmostEqual(reports.cargo_grand_total(self.service, 2), money.add(*(expected(i, 2, 1.0) for i in self.service.active())), places=6)

    def test_reports_sheet_total_line_uses_the_tariff(self):
        sheet = reports.render_cargo_sheet(self.service, 2, tariff=TARIFF)
        total = money.format_money(money.add(*(expected(i, 2, TARIFF) for i in self.service.active())))
        self.assertIn(total, sheet.splitlines()[-1])
        self.assertNotEqual(sheet, reports.render_cargo_sheet(self.service, 2))

    def test_alert_lines_use_the_tariff(self):
        days = rules.CARGO_LONG_STAY_DAYS + 2
        today = clock.add_days("2026-03-01", days)
        lines = alerts.cargo_alert_lines(self.service, "2026-03-01", today, tariff=TARIFF)
        self.assertEqual(len(lines), 1)
        owed = money.format_money(self.service.charge_for(self.first.id, days, tariff=TARIFF))
        self.assertIn(owed, lines[0])
        self.assertNotEqual(lines, alerts.cargo_alert_lines(self.service, "2026-03-01", today))
