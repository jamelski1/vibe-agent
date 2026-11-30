"""Held-out tests for feature-roster-table. Never copied into the repository the agent sees."""
import unittest

from harborline.charters import reports
from harborline.charters.service import CharterService, demo_service


def expected_table(rows, headers):
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = [" | ".join(h.ljust(widths[i]) for i, h in enumerate(headers)), "-+-".join("-" * w for w in widths)]
    lines += [" | ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)) for row in rows]
    return "\n".join(lines)


class RosterTableTest(unittest.TestCase):
    def test_demo_roster_matches_the_sheet_format_exactly(self):
        service = demo_service()
        rows = [[item.id, item.name, item.status] for item in service.active()]
        self.assertEqual(reports.charter_roster(service), expected_table(rows, ["id", "name", "status"]))

    def test_rows_are_in_id_order_and_retired_items_are_left_out(self):
        service = CharterService()
        first = service.register("Zulu", 12.5, 1.0)
        second = service.register("Alpha", 7.25, 1.0)
        third = service.register("Mike", 9.0, 1.0)
        service.retire(third.id)
        table = reports.charter_roster(service)
        lines = table.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[2].startswith(first.id) and lines[3].startswith(second.id))
        self.assertNotIn(third.id, table)

    def test_empty_roster_is_header_and_rule(self):
        self.assertEqual(reports.charter_roster(CharterService()), "id | name | status\n---+------+-------")

    def test_columns_widen_to_the_longest_cell(self):
        service = CharterService()
        item = service.register("A rather long charter name", 12.5, 1.0)
        table = reports.charter_roster(service)
        header, rule, row = table.splitlines()
        self.assertEqual(len(header), len(rule))
        self.assertEqual(len(header), len(row))
        self.assertEqual(row, " | ".join([item.id, item.name, item.status]))
