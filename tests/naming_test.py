import json
import unittest
from pathlib import Path

from aiar.aiar_base import _detect_lang_from_extension
from aiar.naming import part_name, part_tag, parts_directory, staging_leftover, staging_path

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "naming.json").read_text(encoding="utf-8"))

SET_ID = "6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30"


class NamingTests(unittest.TestCase):
    def test_part_names(self):
        for output, n, total, expected in FIXTURE["parts"]:
            with self.subTest(output=output, n=n, total=total):
                self.assertEqual(part_name(output, n, total), expected)

    def test_detection_matches_output(self):
        for output, _, total, _ in FIXTURE["parts"]:
            for n in (1, total):
                with self.subTest(output=output, n=n):
                    self.assertEqual(
                        _detect_lang_from_extension(part_name(output, n, total)),
                        _detect_lang_from_extension(output),
                    )

    def test_part_tag_range(self):
        self.assertEqual(part_tag(1, 1), "1of1")
        for n, total in ((0, 3), (4, 3), (1, 0)):
            with self.subTest(n=n, total=total):
                with self.assertRaises(ValueError):
                    part_tag(n, total)

    def test_parts_directory(self):
        for output, expected in FIXTURE["directories"]:
            with self.subTest(output=output):
                self.assertEqual(parts_directory(output), Path(expected))

    def test_staging_path(self):
        self.assertEqual(staging_path("out/release.sh", "new", SET_ID), Path(f"out/release.sh.new-{SET_ID}"))
        self.assertEqual(
            staging_path("out/release.sh.parts", "old", SET_ID), Path(f"out/release.sh.parts.old-{SET_ID}")
        )
        with self.assertRaises(ValueError):
            staging_path("release.sh", "old", "keep")
        with self.assertRaises(ValueError):
            staging_path("release.sh", "tmp", SET_ID)

    def test_staging_leftovers(self):
        for name, base, expected in FIXTURE["leftovers"]:
            with self.subTest(name=name, base=base):
                result = staging_leftover(name, base)
                self.assertEqual(list(result) if result else None, expected)


if __name__ == "__main__":
    unittest.main()
