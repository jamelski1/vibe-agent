import unittest

from tinyshop.cart import Cart
from tinyshop.catalog import UnknownProduct


class CartTest(unittest.TestCase):
    def test_subtotal_and_total(self):
        cart = Cart()
        cart.add("mug", 2)
        cart.add("pen", 5)
        self.assertEqual(cart.subtotal(), 23.00)
        self.assertEqual(cart.total(), 24.84)

    def test_discount(self):
        cart = Cart(discount_percent=50)
        cart.add("tee", 2)
        self.assertEqual(cart.subtotal(), 15.00)

    def test_unknown_product(self):
        with self.assertRaises(UnknownProduct):
            Cart().add("yacht")


if __name__ == "__main__":
    unittest.main()
