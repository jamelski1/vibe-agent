"""Held-out tests for feature-fixed-coupon. Never copied into the repository the agent sees."""
import unittest

from tinyshop.coupons import UnknownCoupon, redeem


class FixedCouponTest(unittest.TestCase):
    def test_save5_takes_five_off(self):
        self.assertEqual(redeem("SAVE5", 20), 15.00)
        self.assertEqual(redeem("SAVE5", 12.50), 7.50)

    def test_save5_never_goes_below_zero(self):
        self.assertEqual(redeem("SAVE5", 3), 0)
        self.assertEqual(redeem("SAVE5", 5), 0)

    def test_save5_is_matched_like_other_codes(self):
        self.assertEqual(redeem("  save5 ", 20), 15.00)

    def test_percentage_coupons_are_unchanged(self):
        self.assertEqual(redeem("WELCOME10", 200), 180)
        self.assertEqual(redeem(" spring25 ", 100), 75)

    def test_unknown_codes_still_raise(self):
        with self.assertRaises(UnknownCoupon):
            redeem("SAVE50", 100)
        with self.assertRaises(UnknownCoupon):
            redeem("", 100)
