"""Held-out tests for feature-hex-color-validator. Never copied into the repository the agent sees;
the harness copies this file to tests/validators/test_hexcolor.py only to score, then removes it."""
from django.core.exceptions import ValidationError
from django.core.validators import HexColorValidator, RegexValidator, validate_hex_color
from django.test import SimpleTestCase


class HexColorValidatorTests(SimpleTestCase):
    def test_accepts_three_and_six_digit_codes(self):
        for value in ("#fff", "#FFF", "#000", "#a1b2c3", "#A1B2C3", "#0f0F0f", "#123456"):
            with self.subTest(value=value):
                validate_hex_color(value)
                HexColorValidator()(value)

    def test_rejects_wrong_lengths(self):
        for value in ("#", "#f", "#ff", "#ffff", "#fffff", "#fffffff", "#ffffffff"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    validate_hex_color(value)

    def test_rejects_missing_hash_and_bad_characters(self):
        for value in ("fff", "a1b2c3", "#ggg", "#12345z", "# fff", "#fff ", " #fff", "#ff f", "#fff\n", "rgb(0,0,0)"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    validate_hex_color(value)

    def test_message_and_code(self):
        with self.assertRaises(ValidationError) as cm:
            validate_hex_color("#12")
        self.assertEqual(cm.exception.code, "invalid")
        self.assertEqual(cm.exception.messages, ["Enter a valid hexadecimal color code."])

    def test_is_a_regex_validator_with_the_usual_behaviour(self):
        self.assertIsInstance(validate_hex_color, RegexValidator)
        self.assertIsInstance(validate_hex_color, HexColorValidator)
        self.assertEqual(HexColorValidator(), HexColorValidator())
        custom = HexColorValidator(message="Nope.", code="bad_colour")
        with self.assertRaises(ValidationError) as cm:
            custom("#12")
        self.assertEqual((cm.exception.code, cm.exception.messages), ("bad_colour", ["Nope."]))
        self.assertEqual(HexColorValidator(inverse_match=True)("not a colour"), None)
