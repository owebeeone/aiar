import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aiar import create_aiar
from aiar import records
from tests import golden_tree


class ByteIdentityTests(unittest.TestCase):
    """create_aiar output is unchanged from aiar 0.2.0 for the same separator."""

    def test_golden_archives(self):
        for case in golden_tree.CASES:
            for lang in golden_tree.LANGS:
                with self.subTest(case=case, lang=lang):
                    root = Path(tempfile.mkdtemp(prefix="aiar_golden_")).resolve()
                    try:
                        actual = golden_tree.render(create_aiar, root, case, lang)
                    finally:
                        shutil.rmtree(root, ignore_errors=True)
                    self.assertEqual(actual, golden_tree.golden_path(case, lang).read_bytes())


class RenderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="aiar_records_")).resolve()

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_header_plus_records_equal_the_archive(self):
        """Rendered sizes add up to exactly the bytes create_aiar writes."""
        for case in golden_tree.CASES:
            files = golden_tree.build_tree(self.root, case)
            binary_all = case == "binary_all"
            for lang in golden_tree.LANGS:
                with self.subTest(case=case, lang=lang):
                    variant = records.HeaderVariant(
                        binary_supplement=(lang == "bash" and (binary_all or records.has_binary_file(files))),
                        latin1=(lang == "py" and records.has_non_utf8_text(files, binary_all)),
                    )
                    with mock.patch("uuid.uuid4", return_value=golden_tree.FIXED_UUID):
                        separator = records.new_separator()
                        out = io.StringIO()
                        create_aiar(out, set(files), self.root, binary_all=binary_all, lang=lang)
                    expected = out.getvalue().encode("utf-8", errors="surrogateescape")
                    rendered = records.render_header(lang, separator, variant) + b"".join(
                        records.render_record(f, self.root, separator, lang, binary_all) for f in sorted(files)
                    )
                    self.assertEqual(rendered, expected)

    def test_unreadable_file_is_skipped_with_warning(self):
        good = self.root / "good.txt"
        good.write_bytes(b"ok\n")
        missing = self.root / "missing.txt"
        out = io.StringIO()
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            records.write_records(out, [good, missing], self.root, "SEP:", "bash")
        self.assertEqual(out.getvalue(), "SEP:t:good.txt\nok\n")
        self.assertIn("Could not read file", err.getvalue())

    def test_normalize_lang(self):
        self.assertEqual(records.normalize_lang("ps1"), "powershell")
        self.assertEqual(records.normalize_lang("aiar"), "bare")
        self.assertEqual(records.normalize_lang(None), "bash")
        self.assertEqual(records.normalize_lang("py"), "py")


if __name__ == "__main__":
    unittest.main()
