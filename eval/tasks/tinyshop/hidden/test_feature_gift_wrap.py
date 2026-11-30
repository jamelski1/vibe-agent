"""Held-out tests for feature-gift-wrap. Never copied into the repository the agent sees."""
import unittest

from tinyshop.cart import Cart
from tinyshop.inventory import Inventory
from tinyshop.orders import checkout


def two_mugs():
    cart = Cart()
    cart.add("mug", 2)          # 17.00 before tax, 18.36 with tax
    return cart


class GiftWrapTest(unittest.TestCase):
    def test_gift_wrap_adds_the_flat_fee_after_tax(self):
        order = checkout(two_mugs(), Inventory({"mug": 5}), gift_wrap=True)
        self.assertEqual(order.total, 20.86)
        self.assertIs(order.gift_wrap, True)

    def test_default_is_no_gift_wrap_and_the_old_total(self):
        order = checkout(two_mugs(), Inventory({"mug": 5}))
        self.assertEqual(order.total, 18.36)
        self.assertIs(order.gift_wrap, False)
        self.assertNotIn("Gift wrap", order.receipt)

    def test_receipt_shows_the_fee_just_before_the_total(self):
        lines = checkout(two_mugs(), Inventory({"mug": 5}), gift_wrap=True).receipt.splitlines()
        wrap = [n for n, line in enumerate(lines) if line.startswith("Gift wrap")]
        self.assertEqual(len(wrap), 1)
        self.assertIn("$2.50", lines[wrap[0]])
        self.assertTrue(lines[wrap[0] + 1].startswith("Total"))
        self.assertIn("$20.86", lines[wrap[0] + 1])
        self.assertEqual(wrap[0] + 1, len(lines) - 1)

    def test_receipt_without_gift_wrap_is_unchanged(self):
        receipt = checkout(two_mugs(), Inventory({"mug": 5})).receipt
        self.assertEqual(receipt.splitlines()[-1], f"{'Total':<20}{'$18.36':>10}")
        self.assertEqual(len(receipt.splitlines()), 4)

    def test_stock_is_still_reserved(self):
        inv = Inventory({"mug": 5})
        checkout(two_mugs(), inv, gift_wrap=True)
        self.assertEqual(inv.available("mug"), 3)
