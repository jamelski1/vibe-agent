"""Held-out tests for bugfix-last-unit. Never copied into the repository the agent sees."""
import unittest

from tinyshop.cart import Cart
from tinyshop.inventory import Inventory, OutOfStock
from tinyshop.orders import checkout


class LastUnitTest(unittest.TestCase):
    def test_can_reserve_exactly_what_is_in_stock(self):
        inv = Inventory({"mug": 3})
        inv.reserve("mug", 3)
        self.assertEqual(inv.available("mug"), 0)

    def test_can_reserve_the_single_last_unit(self):
        inv = Inventory({"pen": 1})
        inv.reserve("pen", 1)
        self.assertEqual(inv.available("pen"), 0)

    def test_checkout_of_all_remaining_stock_succeeds(self):
        inv = Inventory({"mug": 3})
        cart = Cart()
        cart.add("mug", 3)
        order = checkout(cart, inv)
        self.assertEqual(order.items, {"mug": 3})
        self.assertEqual(inv.available("mug"), 0)

    def test_asking_for_more_than_stock_still_fails_and_takes_nothing(self):
        inv = Inventory({"mug": 3})
        with self.assertRaises(OutOfStock):
            inv.reserve("mug", 4)
        self.assertEqual(inv.available("mug"), 3)

    def test_failed_checkout_leaves_every_line_untouched(self):
        inv = Inventory({"mug": 1, "pen": 10})
        cart = Cart()
        cart.add("pen", 10)
        cart.add("mug", 2)
        with self.assertRaises(OutOfStock):
            checkout(cart, inv)
        self.assertEqual((inv.available("pen"), inv.available("mug")), (10, 1))
