import json
import unittest
from pathlib import Path

from aiar.sizes import DEFAULT_MAX_SIZE, parse_size

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "sizes.json").read_text(encoding="utf-8"))


class ParseSizeTests(unittest.TestCase):
    def test_default_is_512_kib(self):
        self.assertEqual(DEFAULT_MAX_SIZE, 524288)

    def test_valid(self):
        for text, expected in FIXTURE["valid"]:
            with self.subTest(text=text):
                self.assertEqual(parse_size(text), expected)

    def test_unlimited(self):
        for text in FIXTURE["unlimited"]:
            with self.subTest(text=text):
                self.assertIsNone(parse_size(text))

    def test_invalid(self):
        for text in FIXTURE["invalid"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as cm:
                    parse_size(text)
                self.assertIn("KiB", str(cm.exception))

    def test_decimal_unit_hint(self):
        with self.assertRaises(ValueError) as cm:
            parse_size("512KB")
        self.assertIn("decimal units are not accepted", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
