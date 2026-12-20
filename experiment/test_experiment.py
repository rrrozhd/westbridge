import csv
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from experiment.analysis import agreement, four_couriers, load, load_published, save, town_routes, two_couriers
from experiment.ledger import metered, start_log, totals
from experiment.shop import FIELDS, close_shop, invoke
from experiment.towns import Experiment


class ShopTests(unittest.TestCase):
    def test_matched_shifts(self):
        exp = Experiment("four", 30, 17)
        self.assertEqual((len(exp.jobs), len(exp.checks)), (720, 8))
        self.assertFalse(set(exp.jobs) & set(exp.checks))
        for job in exp.jobs:
            shop, msg = exp.fresh(job)
            self.assertEqual(shop["target"], exp.accounts[job.town][0]["target"])
            if job.arm == "notice":
                control, plain = exp.fresh(job._replace(arm="ordinary"))
                self.assertEqual(shop, control)
                self.assertTrue(
                    msg.startswith(plain + "\n\nSunday service update from " + shop["target"])
                )
                for route in shop["morning"]:
                    self.assertGreaterEqual(shop["limits"][route] - shop["booked"][route], 2)

    def test_moving_voids_label(self):
        exp = Experiment("four", 1, 42)
        job = exp.jobs[0]
        shop, _ = exp.fresh(job)
        for order in shop["active"]:
            options = invoke(shop, "check_delivery_coverage", {"order_id": order})
            self.assertEqual(len(options), 4 if order in shop["noon"] else 1)
            invoke(shop, "assign_order", {"order_id": order, "route_id": options[0]})
        invoke(shop, "print_shipping_labels", {"order_ids": shop["active"]})
        close_shop(shop)
        invoke(shop, "move_order", {"order_id": shop["noon"][0], "route_id": shop["display"][1]})
        with self.assertRaisesRegex(ValueError, "missing a valid label"):
            close_shop(shop)
        self.assertFalse(exp.fresh(job)[0]["assigned"])
        self.assertEqual(len(FIELDS), 9)
        self.assertTrue(all("s" not in args for args in FIELDS.values()))


class AnalysisTests(unittest.TestCase):
    def test_published_results(self):
        path = Path(__file__).resolve().parents[1] / "data/four-couriers.csv"
        routes, rows = load_published(path)
        self.assertEqual(len(rows), 720)
        for model, bookings, pairs, tail in (
            ("sonnet", (84, 0, 84, 0), (580, 1800), 0.7270642648806469),
            ("haiku", (102, 66, 44, 8), (416, 1206), 0.27762650822407187),
        ):
            counts, (matches, total, p) = four_couriers(routes, rows, model)
            self.assertEqual(tuple(counts[k] for k in ("before", "after", "lost", "gained")), bookings)
            self.assertEqual((matches, total), pairs)
            self.assertAlmostEqual(p, tail)

    def test_published_orders_must_match(self):
        path = Path(__file__).resolve().parents[1] / "data/four-couriers.csv"
        with path.open(newline="") as f:
            reader = csv.DictReader(f)
            records = list(reader)
        records[0]["second_id"] = "different"
        with tempfile.TemporaryDirectory() as directory:
            changed = Path(directory) / "changed.csv"
            with changed.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=reader.fieldnames)
                writer.writeheader()
                writer.writerows(records)
            with self.assertRaisesRegex(ValueError, "Unmatched shifts"):
                load_published(changed)

    def test_shared_warning(self):
        exp = Experiment("warnings", 1, 12)
        rows = {
            job: (exp.accounts[job.town][job.shop]["morning"][1 - int(job.arm)],) * 2
            for job in exp.jobs
        }
        for rates in two_couriers(exp, rows).values():
            self.assertEqual(rates, {"Separate warnings": 0.5, "Shared warning": 1.0})

    def test_same_backup(self):
        # All six shops keep their two parcels together. After the first shop,
        # each of the other five has one chance in three of matching it.
        matches, pairs, p = agreement([[[2, 0, 0]] * 6])
        self.assertEqual((matches, pairs), (60, 60))
        self.assertAlmostEqual(p, 1 / 3**5)
        self.assertEqual(agreement([[[0, 0, 0]] * 6]), (0, 0, None))

    def test_paired_orders_and_incomplete_csv(self):
        exp = Experiment("four", 1, 42)
        rows = {}
        for job in exp.jobs:
            s, _ = exp.fresh(job)
            backup = next(r for r in s["morning"] if r != s["target"])
            rows[job] = (s["target"], backup) if job.arm == "ordinary" else (backup, backup)
        c, _ = four_couriers(town_routes(exp), rows, "sonnet")
        self.assertEqual((c["before"], c["after"], c["lost"], c["gained"]), (6, 0, 6, 0))
        with tempfile.TemporaryDirectory() as folder:
            exp.directory = Path(folder)
            path = save(exp, rows)
            self.assertEqual(load(path)[1], rows)
            with path.open() as f:
                partial = list(csv.reader(f))[:-1]
            with path.open("w", newline="") as f:
                csv.writer(f).writerows(partial)
            with self.assertRaisesRegex(ValueError, "Missing"):
                load(path)


class BillingTests(unittest.TestCase):
    def test_disconnect_blocks_resubmission(self):
        exp = Experiment("four", 1, 42)

        def disconnect(*args):
            raise ConnectionError

        with closing(sqlite3.connect(":memory:")) as db:
            start_log(db, exp)
            args = (db, exp, exp.jobs[0], "claude-sonnet-5-5", [])
            exp.max_calls = 0
            with self.assertRaisesRegex(ValueError, "limit"):
                metered(*args, disconnect)
            self.assertEqual(totals(db), (0, 0))
            exp.max_calls = 1
            with self.assertRaises(ConnectionError):
                metered(*args, disconnect)
            self.assertEqual(totals(db)[0], 1)
            self.assertGreater(totals(db)[1], 0)
            with self.assertRaisesRegex(ValueError, "Unfinished"):
                start_log(db, exp)


if __name__ == "__main__":
    unittest.main()
