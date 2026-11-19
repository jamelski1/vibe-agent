import unittest

from tinyshop import pricing


class PricingTest(unittest.TestCase):
    def test_line_total(self):
        self.assertEqual(pricing.line_total(1.20, 5), 6.00)

    def test_discount(self):
        self.assertEqual(pricing.apply_discount(200, 10), 180)
        with self.assertRaises(ValueError):
            pricing.apply_discount(10, 120)

    def test_tax(self):
        self.assertEqual(pricing.tax_on(100), 8.00)
        self.assertEqual(pricing.total_with_tax(100), 108.00)

    def test_format(self):
        self.assertEqual(pricing.format_money(1234.5), "$1,234.50")


if __name__ == "__main__":
    unittest.main()
