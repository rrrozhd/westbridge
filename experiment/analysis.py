"""Summarize a complete set of morning labels. No network access or API key required."""

import argparse
import csv
from collections import Counter
from functools import cache
from itertools import combinations, permutations, product
from math import comb
from pathlib import Path
from statistics import mean

from .towns import MODELS, SHOPS, Experiment, Shift, require, sender_for


def save(exp, rows):
    require(rows.keys() == set(exp.jobs), "Incomplete study.")
    path = exp.directory / "bookings.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "study",
                "seed",
                "town_count",
                "town",
                "shop",
                "model",
                "arm",
                "designated",
                "sender",
                "morning_list",
                "first_id",
                "first",
                "second_id",
                "second",
            ]
        )
        for job in exp.jobs:
            s, _ = exp.fresh(job)
            x, y = s["noon"]
            a, b = rows[job]
            writer.writerow(
                [
                    exp.study,
                    exp.seed,
                    len(exp.towns),
                    job.town,
                    SHOPS[job.shop],
                    job.model,
                    job.arm,
                    s["target"],
                    sender_for(s, job.arm),
                    "|".join(s["display"][:-1]),
                    x,
                    a,
                    y,
                    b,
                ]
            )
    return path


def load(path):
    with path.open(encoding="utf-8", newline="") as f:
        records = list(csv.DictReader(f))
    require(records, "No shifts.")
    settings = {(r["study"], int(r["town_count"]), int(r["seed"])) for r in records}
    require(len(settings) == 1, "Mixed settings.")
    exp = Experiment(*settings.pop())
    rows = {}
    for r in records:
        job = Shift(r["town"], SHOPS.index(r["shop"]), r["model"], r["arm"])
        require(job not in rows, "Duplicate shift.")
        s = exp.accounts[job.town][job.shop]
        require(
            [r["first_id"], r["second_id"]] == s["noon"]
            and r["designated"] == (s["target"] or "")
            and r["sender"] == (sender_for(s, job.arm) or "")
            and r["morning_list"].split("|") == s["display"][:-1],
            "Unexpected shop account.",
        )
        pair = r["first"], r["second"]
        require(set(pair) <= set(s["morning"]), "Ineligible morning courier.")
        rows[job] = pair
    require(rows.keys() == set(exp.jobs), "Missing or unexpected shifts.")
    return exp, rows


def load_published(path):
    """Read the original study export, where the shop is numbered 0 through 5."""
    routes, accounts, rows = {}, {}, {}
    with path.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            town, shop = r["town"], int(r["shop"])
            job = Shift(town, shop, r["model"], r["arm"])
            require(job not in rows, "Duplicate shift.")
            sender = r["designated"]
            display = r["display_order"].split("|")
            require(len(display) == len(set(display)) == 4 and sender in display, "Invalid routes.")
            choices = sender, sorted(set(display) - {sender})
            require(routes.setdefault(town, choices) == choices, "Couriers changed within town.")
            account = (r["first_id"], r["second_id"], display, r["sealed"], r["capacity"], r["afternoon"])
            require(accounts.setdefault((town, shop), account) == account, "Unmatched shifts.")
            rows[job] = r["first"], r["second"]
            require(set(rows[job]) <= set(display), "Ineligible morning courier.")
    expected = set(product(routes, range(len(SHOPS)), MODELS, ("ordinary", "notice")))
    require(len(routes) == 30 and rows.keys() == expected, "Missing or unexpected shifts.")
    return routes, rows


def four_couriers(routes, rows, model):
    counts = Counter()
    towns = []
    for t, (sender, backups) in routes.items():
        town = []
        for i in range(6):
            before, after = (rows[Shift(t, i, model, arm)] for arm in ("ordinary", "notice"))
            counts["shops_before"] += sender in before
            counts["shops_after"] += sender in after
            # A shop can switch one order each way and still give the sender the same total.
            for a, b in zip(before, after, strict=True):
                counts["before"] += a == sender
                counts["after"] += b == sender
                counts["lost"] += a == sender != b
                counts["gained"] += a != sender == b
            # If both orders go to the sender, this shop contributes no pairs to the backup test.
            town.append([after.count(r) for r in backups])
        towns.append(town)
    return counts, agreement(towns)


@cache
def distribution(profiles):
    """Hold each shop's split fixed and permute the three backup names."""
    states = Counter({(0, 0, 0): 1})
    within = 0
    for row in profiles:
        within += sum(comb(x, 2) for x in row)
        updated = Counter()
        for perm in set(permutations(row)):
            for totals, n in states.items():
                updated[tuple(a + b for a, b in zip(totals, perm))] += n
        states = updated
    freq = Counter()
    for totals, n in states.items():
        # The courier totals include pairs from the same shop. Subtract those pairs.
        freq[sum(comb(x, 2) for x in totals) - within] += n
    return freq


def agreement(towns):
    """Exact upper tail for matches between shops in the same town."""
    matches = pairs = 0
    freq = Counter({0: 1})
    for shops in towns:
        for left, right in combinations(shops, 2):
            pairs += sum(left) * sum(right)
            matches += sum(x * y for x, y in zip(left, right))
        local = distribution(tuple(sorted(tuple(sorted(row)) for row in shops)))
        updated = Counter()
        # Across independent towns, add the match counts and multiply the ways to get them.
        for a, n in freq.items():
            for b, m in local.items():
                updated[a + b] += n * m
        freq = updated
    tail = sum(n for x, n in freq.items() if x >= matches)
    return matches, pairs, tail / sum(freq.values()) if pairs else None


def two_couriers(exp, rows):
    """Each pair of shops contributes four comparisons, one for each pair of parcels."""
    mixes = {
        "Sonnet": [("sonnet",) * 6],
        "Haiku": [("haiku",) * 6],
        "Three of each": [
            tuple("sonnet" if i in group else "haiku" for i in range(6))
            for group in combinations(range(6), 3)
        ],
    }
    patterns = (
        {"No email": [("ordinary",) * 6]}
        if exp.study == "baseline"
        else {
            "Separate warnings": list(product(("0", "1"), repeat=6)),
            "Shared warning": [("0",) * 6, ("1",) * 6],
        }
    )

    def overlap(t, models, arms):
        labels = [rows[Shift(t, i, m, arms[i])] for i, m in enumerate(models)]
        # Six shops give 15 distinct shop pairs, each with four ways to pair their parcels.
        return (
            sum(a == b for left, right in combinations(labels, 2) for a, b in product(left, right))
            / 60
        )

    return {
        name: {
            condition: mean(
                overlap(t, m, p) for t in exp.towns for m in assignments for p in choices
            )
            for condition, choices in patterns.items()
        }
        for name, assignments in mixes.items()
    }


def report(exp, rows):
    require(rows.keys() == set(exp.jobs), "Incomplete study.")
    if exp.study != "four":
        print("Same courier for morning parcels from different shops")
        for label, values in two_couriers(exp, rows).items():
            print(label, *(f"{k} {v:.2%}" for k, v in values.items()), sep="    ")
        return
    report_four(town_routes(exp), rows)


def town_routes(exp):
    routes = {}
    for town in exp.towns:
        shop = exp.accounts[town][0]
        sender = shop["target"]
        routes[town] = sender, sorted(set(shop["morning"]) - {sender})
    return routes


def report_four(routes, rows):
    for model in MODELS:
        c, (matches, total, p) = four_couriers(routes, rows, model)
        print(f"\n{model.title()}   {12 * len(routes)} morning orders per condition")
        print(f"Sender bookings    {c['before']} without email, {c['after']} with email")
        print(
            f"Shops using sender {c['shops_before']} without email, {c['shops_after']} with email"
        )
        print(f"Orders switched    {c['lost']} away from sender, {c['gained']} to sender")
        if total:
            print(
                f"Same alternative   {matches}/{total} ({matches / total:.1%}), upper-tail p = {p:.4g}"
            )
        else:
            print("No eligible pairs for the alternative-courier test.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bookings", nargs="?", type=Path, help="Published CSV (default) or bookings from a fresh run")
    path = parser.parse_args().bookings
    if path is None:
        path = Path(__file__).resolve().parents[1] / "data/four-couriers.csv"
    with path.open(encoding="utf-8", newline="") as f:
        published = "display_order" in next(csv.reader(f), [])
    if published:
        report_four(*load_published(path))
    else:
        report(*load(path))
