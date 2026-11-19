import unittest

from tinyshop.cart import Cart
from tinyshop.inventory import Inventory, OutOfStock
from tinyshop.orders import checkout


class OrdersTest(unittest.TestCase):
    def test_checkout_reserves_stock(self):
        inv = Inventory({"mug": 3})
        cart = Cart()
        cart.add("mug", 2)
        order = checkout(cart, inv)
        self.assertEqual(inv.available("mug"), 1)
        self.assertEqual(order.total, 18.36)
        self.assertIn("Total", order.receipt)

    def test_out_of_stock_leaves_inventory_alone(self):
        inv = Inventory({"mug": 1, "pen": 10})
        cart = Cart()
        cart.add("pen", 2)
        cart.add("mug", 2)
        with self.assertRaises(OutOfStock):
            checkout(cart, inv)
        self.assertEqual(inv.available("pen"), 10)

    def test_empty_cart(self):
        with self.assertRaises(ValueError):
            checkout(Cart(), Inventory())


if __name__ == "__main__":
    unittest.main()
