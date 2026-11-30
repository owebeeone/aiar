import json
import unittest
from pathlib import Path

from aiar import records
from aiar.grouping import Group
from aiar.packing import DESCRIPTION_BUDGET, plan_archive
from aiar.sets import (
    MALFORMED,
    NONE,
    SetLine,
    encode_header_name,
    part_header,
    read_set_line,
    reserved_header_size,
    set_line,
)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "header-names.json").read_text(encoding="utf-8"))
SET_ID = "6f1c2a9e-0b7d-4e3a-9a51-2d8c4f7e1b30"
SEPARATOR = "++++++++++--------:11111111-2222-4333-8444-555555555555:"
LANGS = ("bash", "py", "nodejs", "powershell", "bare")
BASE = Path("/home/someone/work")


def header(lang, text, variant=records.HeaderVariant()):
    return records.render_header(lang, SEPARATOR, variant, text)


class SetLineTests(unittest.TestCase):
    def test_exact_forms(self):
        self.assertEqual(set_line(SET_ID, 3, 10, "bash"), f"# aiar-set: {SET_ID} part 03 of 10 #\n")
        for lang in ("py", "powershell", "bare"):
            self.assertEqual(set_line(SET_ID, 3, 10, lang), f"# aiar-set: {SET_ID} part 03 of 10\n")
        self.assertEqual(set_line(SET_ID, 3, 10, "nodejs"), f"// aiar-set: {SET_ID} part 03 of 10\n")
        self.assertEqual(set_line(SET_ID, 7, 100, "py"), f"# aiar-set: {SET_ID} part 007 of 100\n")

    def test_set_line_is_line_2(self):
        variants = [records.HeaderVariant(), records.HeaderVariant(binary_supplement=True, latin1=True)]
        for lang in LANGS:
            for variant in variants:
                data = header(lang, set_line(SET_ID, 2, 3, lang), variant)
                self.assertEqual(data.split(b"\n")[1].decode(), set_line(SET_ID, 2, 3, lang)[:-1])

    def test_round_trip_with_transport_changes(self):
        expected_lang = {"bash": "bash", "py": "py", "nodejs": "nodejs", "powershell": "powershell", "bare": "bare"}
        for lang in LANGS:
            for latin1 in (False, True):
                data = header(lang, set_line(SET_ID, 2, 3, lang), records.HeaderVariant(latin1=latin1))
                crlf = data.replace(b"\n", b"\r\n")
                for name, form in (("lf", data), ("crlf", crlf), ("bom", b"\xef\xbb\xbf" + crlf)):
                    with self.subTest(lang=lang, latin1=latin1, form=name):
                        self.assertEqual(
                            read_set_line(form[:4096]),
                            SetLine(set_id=SET_ID, number=2, total=3, lang=expected_lang[lang]),
                        )

    def test_utf16_only_when_asked(self):
        data = header("py", set_line(SET_ID, 1, 2, "py")).decode("utf-8")
        for bom, codec in ((b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")):
            encoded = bom + data.encode(codec)
            self.assertEqual(read_set_line(encoded[:4096]), NONE)
            self.assertEqual(read_set_line(encoded[:4096], decode_utf16=True).number, 1)

    def test_single_archives_have_none(self):
        for lang in LANGS:
            self.assertEqual(read_set_line(header(lang, "")), NONE, lang)
        self.assertEqual(read_set_line(b""), NONE)
        self.assertEqual(read_set_line(b"just one line"), NONE)

    def test_malformed(self):
        good = f"# aiar-set: {SET_ID} part 02 of 03"
        cases = {
            "bash without closing #": ("#!/bin/bash", good),
            "bash with extra text": ("#!/bin/bash", good + " # x"),
            "upper-case id": ("", good.replace(SET_ID, SET_ID.upper())),
            "short id": ("", f"# aiar-set: 1234 part 02 of 03"),
            "part beyond total": ("", f"# aiar-set: {SET_ID} part 04 of 03"),
            "part zero": ("", f"# aiar-set: {SET_ID} part 00 of 03"),
            "widths differ": ("", f"# aiar-set: {SET_ID} part 2 of 03"),
            "padded total": ("", f"# aiar-set: {SET_ID} part 02 of 03".replace("02 of 03", "002 of 003")),
            "one-part set": ("", f"# aiar-set: {SET_ID} part 1 of 1"),
            "Node.js form in Python": ("", "// " + good[2:]),
            "Python form in Node.js": ("#!/usr/bin/env node", good),
            "trailing space": ("", good + " "),
            "unknown line 1": ("#!/bin/zsh", good + " #"),
        }
        for name, (first, second) in cases.items():
            with self.subTest(name):
                self.assertEqual(read_set_line(f"{first}\n{second}\nrest\n".encode()), MALFORMED)

    def test_only_line_2_is_read(self):
        line = set_line(SET_ID, 1, 2, "py")
        self.assertEqual(read_set_line(f"\n\n{line}".encode()), NONE)
        # An archived part inside a single archive is a record, never line 2.
        archived = header("bash", "") + f"{SEPARATOR}t:x.py\n\n{line}".encode()
        self.assertEqual(read_set_line(archived[:4096]), NONE)


class EncodingTests(unittest.TestCase):
    def test_fixture(self):
        for hex_name, expected in FIXTURE["cases"]:
            with self.subTest(name=hex_name):
                self.assertEqual(encode_header_name(bytes.fromhex(hex_name)), expected)

    def test_surrogate_escaped_str(self):
        name = b"a\x85b".decode("utf-8", errors="surrogateescape")
        self.assertEqual(encode_header_name(name), "a%85b")

    def test_no_line_breaks_survive(self):
        for hex_name, _ in FIXTURE["cases"]:
            encoded = encode_header_name(bytes.fromhex(hex_name))
            self.assertEqual(len(encoded.splitlines() or [""]), 1, hex_name)


def make_plan(groups_sizes, limit, set_header=400):
    groups, sizes = [], {}
    for name, files in groups_sizes:
        paths = {BASE / name / rel: size for rel, size in files.items()}
        sizes.update(paths)
        groups.append(Group(root=BASE / name, name=name, files=tuple(sorted(paths))))
    single = 100 + sum(sizes.values())
    return plan_archive(groups, sizes, single, lambda width: set_header, limit)


class PartHeaderTests(unittest.TestCase):
    def test_lines_for_complete_partial_and_over_limit(self):
        plan = make_plan(
            [("a", {f"d{i}/f": 300 for i in range(4)}), ("b", {"x": 100}), ("c", {"big": 5000})],
            limit=1000,
        )
        texts = [part_header(plan, p.number, SET_ID, "bash", "release.aiar.sh.txt", BASE) for p in plan.parts]
        total = len(plan.parts)
        self.assertTrue(texts[0].startswith(f"# aiar-set: {SET_ID} part 1 of {total} #\n"))
        self.assertIn(f"# aiar part 1 of {total} of release.aiar.sh.txt, limit 1000 bytes #\n", texts[0])
        joined = "".join(texts)
        self.assertRegex(joined, r"# partial: a \(also in parts? [0-9, -]+\) #\n")
        self.assertIn("# complete: b", joined)
        self.assertIn("# over limit: c/big (5000 bytes, one file) #\n", joined)
        for text in texts:
            self.assertNotIn(str(BASE), text)
            self.assertNotIn("/home/someone", text)

    def test_names_are_encoded_and_dot_for_base(self):
        name = "evil\n$(touch pwned)"
        plan = make_plan([(name, {"x": 600}), (".", {"y": 600})], limit=1000)
        text = "".join(part_header(plan, p.number, SET_ID, "py", "out%.py", BASE) for p in plan.parts)
        self.assertIn("evil%0A$(touch pwned)", text)
        self.assertIn("of out%25.py,", text)
        self.assertIn("# complete: .\n", text)
        for line in text.splitlines():
            self.assertTrue(line.startswith("# "), line)

    def test_budget_truncates_with_count(self):
        groups = [(f"group-with-a-longish-name-{i:03d}", {"f": 1}) for i in range(200)]
        groups.append(("zz", {"f": 10 ** 6}))  # forces a set
        plan = make_plan(groups, limit=10 ** 5)
        text = part_header(plan, 1, SET_ID, "nodejs", "r.js", BASE)
        description = "".join(text.splitlines(keepends=True)[2:])
        self.assertLessEqual(len(description.encode()), DESCRIPTION_BUDGET)
        self.assertRegex(description, r"… and [0-9]+ more\n$")
        shown = description.count("group-with-a-longish-name-")
        more = int(description.rsplit(" and ", 1)[1].split()[0])
        complete, partial = plan.groups_in(1)
        self.assertEqual(shown + more, len(complete) + len(partial))

    def test_header_fits_the_reservation(self):
        plan = make_plan([(f"g{i}", {"f": 300}) for i in range(30)], limit=1000)
        for lang in LANGS:
            base = len(records.render_header(lang, SEPARATOR, records.HeaderVariant()))
            reserved = reserved_header_size(lang, base, plan.part_width, "out.aiar", 1000)
            for p in plan.parts:
                text = part_header(plan, p.number, SET_ID, lang, "out.aiar", BASE)
                size = len(records.render_header(lang, SEPARATOR, records.HeaderVariant(), text))
                self.assertLessEqual(size, reserved, (lang, p.number))


if __name__ == "__main__":
    unittest.main()
