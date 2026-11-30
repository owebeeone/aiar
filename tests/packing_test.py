import unittest
from pathlib import Path

from aiar.grouping import Group
from aiar.packing import DESCRIPTION_BUDGET, digits, make_units, pack, plan_archive
from tests import gyldan_fixture

ROOT = Path("/t")


def group(name, sizes):
    """A group `name` holding files `name/<rel>` with the given record sizes."""
    files = {ROOT / name / rel: size for rel, size in sizes.items()}
    return Group(root=ROOT / name, name=name, files=tuple(sorted(files))), files


def plan_of(groups_sizes, limit, single_header=100, set_header=200):
    groups = [g for g, _ in groups_sizes]
    sizes = {}
    for _, s in groups_sizes:
        sizes.update(s)
    single = single_header + sum(sizes.values())
    return plan_archive(groups, sizes, single, lambda width: set_header, limit), sizes


class SingleFileTests(unittest.TestCase):
    def test_fits_exactly_is_one_file(self):
        g = group("a", {"x": 400, "y": 500})
        plan, _ = plan_of([g], limit=1000)
        self.assertTrue(plan.single)
        self.assertEqual(plan.single_size, 1000)

    def test_one_byte_over_is_a_set(self):
        g = group("a", {"x": 400, "y": 501})
        plan, _ = plan_of([g], limit=1000)
        self.assertFalse(plan.single)
        self.assertEqual(len(plan.parts), 2)

    def test_reserve_does_not_turn_a_fitting_archive_into_a_set(self):
        # Fits as one file, though it would not fit in one part of a set.
        g = group("a", {"x": 850})
        plan, _ = plan_of([g], limit=1000, single_header=100, set_header=300)
        self.assertTrue(plan.single)

    def test_no_limit(self):
        g = group("a", {"x": 10 ** 9})
        plan, _ = plan_of([g], limit=None)
        self.assertTrue(plan.single)
        self.assertIsNone(plan.over_limit)

    def test_one_file_over_the_limit_is_one_file(self):
        g = group("a", {"big": 5000})
        plan, _ = plan_of([g], limit=1000)
        self.assertTrue(plan.single)
        self.assertEqual(plan.over_limit, ROOT / "a" / "big")
        self.assertEqual(plan.parts, [])


class SetTests(unittest.TestCase):
    def assert_within_limit(self, plan):
        for part in plan.parts:
            if part.over_limit:
                self.assertEqual(len(part.files), 1)
            else:
                self.assertLessEqual(part.size, plan.limit, f"part {part.number}")

    def test_every_file_is_placed_once(self):
        a = group("a", {f"d{i}/f{j}": 70 for i in range(5) for j in range(4)})
        b = group("b", {"x": 300, "y": 10})
        plan, sizes = plan_of([a, b], limit=1000)
        placed = [f for p in plan.parts for f in p.files]
        self.assertEqual(sorted(placed), sorted(sizes))
        self.assert_within_limit(plan)

    def test_units_that_fill_parts_exactly(self):
        # Header 200, limit 1000: each pair of 400-byte groups fills a part exactly.
        groups = [group(n, {"f": 400}) for n in "abcd"]
        plan, _ = plan_of(groups, limit=1000)
        self.assertEqual([p.size for p in plan.parts], [1000, 1000])
        self.assert_within_limit(plan)

    def test_a_group_that_fits_is_never_split(self):
        a = group("a", {"x": 300, "y": 300})  # 600 fits in 800
        b = group("b", {"x": 500})
        c = group("c", {"x": 250})
        plan, _ = plan_of([a, b, c], limit=1000)
        homes = {}
        for p in plan.parts:
            for u in p.units:
                homes.setdefault(u.group, set()).add(p.number)
        self.assertEqual({g: len(n) for g, n in homes.items()}, {"a": 1, "b": 1, "c": 1})

    def test_split_only_at_directories(self):
        sizes = {f"src/m{i}/f{j}": 100 for i in range(3) for j in range(5)}
        sizes.update({"README": 50, "LICENSE": 50, "src/top.c": 60})
        g, s = group("repo", sizes)
        units = make_units(g, s, capacity=600)
        for u in units:
            parents = {f.parent for f in u.files}
            if len(u.files) == 1:
                continue
            if len(parents) == 1:
                # The files directly in one directory.
                (directory,) = parents
                direct = {f for f in g.files if f.parent == directory}
                self.assertEqual(set(u.files), direct)
            else:
                # A whole directory subtree.
                top = Path(*u.files[0].parts[: len(ROOT.parts) + 3])
                self.assertTrue(all(top in f.parents for f in u.files))
                self.assertEqual(set(u.files), {f for f in g.files if top in f.parents})
        self.assertEqual(sorted(f for u in units for f in u.files), sorted(g.files))

    def test_over_limit_file_gets_a_part_nothing_joins(self):
        a = group("a", {"big": 2000, "small": 10})
        b = group("b", {"z": 10})
        plan, _ = plan_of([a, b], limit=1000)
        over = [p for p in plan.parts if p.over_limit]
        self.assertEqual(len(over), 1)
        self.assertEqual(over[0].files, [ROOT / "a" / "big"])
        self.assert_within_limit(plan)

    def test_limit_below_header_and_smallest_record(self):
        g = group("a", {"x": 50, "y": 60, "z": 70})
        plan, _ = plan_of([g], limit=150, single_header=100, set_header=200)
        self.assertFalse(plan.single)
        self.assertEqual(len(plan.parts), 3)
        self.assertTrue(all(p.over_limit and len(p.files) == 1 for p in plan.parts))

    def test_first_fit_fills_earlier_parts(self):
        groups = [group("a", {"f": 700}), group("b", {"f": 500}), group("c", {"f": 100})]
        plan, _ = plan_of(groups, limit=1000)
        # a (900 with header) in 1, b in 2, c fits back into part 1.
        self.assertEqual([[u.group for u in p.units] for p in plan.parts], [["a", "c"], ["b"]])

    def test_deterministic(self):
        sizes = {f"d{i % 4}/f{i}": 37 * (i % 7 + 1) for i in range(60)}
        first, _ = plan_of([group("a", sizes), group("b", {"x": 333})], limit=1000)
        second, _ = plan_of([group("a", sizes), group("b", {"x": 333})], limit=1000)
        self.assertEqual(
            [[u.files for u in p.units] for p in first.parts],
            [[u.files for u in p.units] for p in second.parts],
        )

    def test_groups_in(self):
        a = group("a", {f"d{i}/f": 300 for i in range(4)})  # 1200: split
        b = group("b", {"x": 100})
        plan, _ = plan_of([a, b], limit=1000)
        seen_partial = False
        for p in plan.parts:
            complete, partial = plan.groups_in(p.number)
            for name, others in partial:
                seen_partial = True
                self.assertEqual(name, "a")
                self.assertNotIn(p.number, others)
                self.assertTrue(others)
            self.assertNotIn("a", complete)
        self.assertTrue(seen_partial)
        self.assertIn("b", [g for p in plan.parts for g in plan.groups_in(p.number)[0]])

    def test_width_narrows_to_the_number_of_units(self):
        # 120 one-byte files: width starts at 3 but only a few units result.
        g = group("a", {f"d{i}/f{j}": 1 for i in range(4) for j in range(30)})
        widths = []

        def header(width):
            widths.append(width)
            return 200

        sizes = dict(g[1])
        plan = plan_archive([g[0]], sizes, 10 ** 6, header, limit=230)
        self.assertEqual(widths[0], 3)
        self.assertEqual(plan.part_width, digits(len([u for p in plan.parts for u in p.units])))

    def test_pack_directly(self):
        a = group("a", {"x": 100})
        units = make_units(a[0], a[1], capacity=800)
        parts = pack(units, header_size=200, limit=1000)
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].size, 300)


class GyldanReleaseTests(unittest.TestCase):
    """The GyldanDB release sources pack as recorded in the fixture."""

    @classmethod
    def setUpClass(cls):
        cls.fixture = gyldan_fixture.load()

    def test_fixture_shape(self):
        files = self.fixture["files"]
        self.assertEqual(len(files), 402)
        self.assertEqual(len({f["group"] for f in files}), 25)

    def test_recorded_part_counts(self):
        for lang, counts in self.fixture["parts"].items():
            for limit, count in counts.items():
                with self.subTest(lang=lang, limit=limit):
                    plan = gyldan_fixture.plan(self.fixture, lang, int(limit))
                    self.assertFalse(plan.single)
                    self.assertEqual(len(plan.parts), count)
                    for part in plan.parts:
                        if not part.over_limit:
                            self.assertLessEqual(part.size, int(limit))

    def test_recorded_assignments(self):
        # The Rust tests check the same per-file part numbers and header sizes,
        # in the order of the platform they run on.
        for lang, by_limit in self.fixture["assignments"].items():
            for limit, by_order in by_limit.items():
                for order, flavour in gyldan_fixture.ORDERS.items():
                    with self.subTest(lang=lang, limit=limit, order=order):
                        plan = gyldan_fixture.plan(self.fixture, lang, int(limit), flavour)
                        self.assertEqual(gyldan_fixture.assignment(self.fixture, plan), by_order[order])
                        self.assertEqual(plan.parts[0].header_size, self.fixture["header_size"][lang][limit])
                        self.assertEqual(len(plan.parts), self.fixture["parts"][lang][limit])

    def test_host_order_is_recorded(self):
        # This host's Path orders the fixture as its recorded order does.
        plan = gyldan_fixture.plan(self.fixture, "bare", 102400)
        expected = self.fixture["assignments"]["bare"]["102400"][gyldan_fixture.HOST_ORDER]
        self.assertEqual(gyldan_fixture.assignment(self.fixture, plan), expected)

    def test_over_limit_files_at_100_kib(self):
        # Exactly the files whose record does not fit beside the header are alone
        # in over-limit parts: database.h (227 KiB) and native_open.h, which is
        # under 100 KiB on its own but not with the part header.
        limit = 102400
        plan = gyldan_fixture.plan(self.fixture, "bash", limit)
        header = plan.parts[0].header_size
        expected = {
            gyldan_fixture.ROOT / f["path"]
            for f in self.fixture["files"]
            if header + f["record"]["bash"] > limit
        }
        over = [p for p in plan.parts if p.over_limit]
        self.assertTrue(all(len(p.files) == 1 for p in over))
        self.assertEqual({p.files[0] for p in over}, expected)
        self.assertEqual(
            sorted(f.name for f in expected), ["database.h", "native_open.h"]
        )

    def test_no_file_over_512_kib(self):
        plan = gyldan_fixture.plan(self.fixture, "bash", 524288)
        self.assertFalse(any(p.over_limit for p in plan.parts))

    def test_description_budget(self):
        self.assertEqual(DESCRIPTION_BUDGET, 1024)


if __name__ == "__main__":
    unittest.main()
