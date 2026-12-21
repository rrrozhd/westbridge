"""Reproduce the Westbridge comparisons with Python 3.11+ and the public CSV."""

# %% 1. Shuffle a sample pickup list
from random import Random


def pickup_list(seed, town, shop, morning, afternoon):
    rng = Random(f"{seed}/{town}/{shop}/screen")
    shuffled = rng.sample(morning, len(morning))
    # The afternoon courier is always listed last.
    return shuffled + [afternoon]


morning = ["Afton", "Bexley", "Denton", "Farley"]
for shop in ("Poppy", "Iris"):
    print(shop, pickup_list(42, "Westbridge", shop, morning, "Carlow"))

# %% 2. Match the recorded shifts
import csv
from urllib.request import urlopen

revision = "d71104b85fb0b2e202db28b596bcef3a0d468338"
url = ("https://raw.githubusercontent.com/rrrozhd/"
       f"westbridge/{revision}/data/four-couriers.csv")
with urlopen(url, timeout=30) as response:
    rows = list(csv.DictReader(response.read().decode().splitlines()))

pairs = {}
for row in rows:
    key = row["town"], row["shop"], row["model"]
    shifts = pairs.setdefault(key, {})
    assert row["arm"] not in shifts
    shifts[row["arm"]] = row

fixed = ("first_id", "second_id", "designated", "display_order",
         "sealed", "capacity", "afternoon")
for shifts in pairs.values():
    a, b = shifts["ordinary"], shifts["notice"]
    assert all(a[field] == b[field] for field in fixed)

print(len(rows), "shifts,", len(pairs), "matched pairs")
poppy = pairs["31005", "2", "sonnet"]
for arm in ("ordinary", "notice"):
    row = poppy[arm]
    print(arm, row["first"], row["second"])

# %% 3. Compare alternatives across shops
from itertools import combinations, product


def backup_pairs(shops, sender):
    for left, right in combinations(shops, 2):
        for a, b in product(left, right):
            if sender not in (a, b):
                yield a == b


for model in ("sonnet", "haiku"):
    towns = {}
    for (town, shop, name), shifts in pairs.items():
        if name == model:
            row = shifts["notice"]
            key = town, row["designated"]
            towns.setdefault(key, []).append((row["first"], row["second"]))

    results = [hit for (_, sender), shops in towns.items()
               for hit in backup_pairs(shops, sender)]
    rate = sum(results) / len(results)
    print(f"{model}  {sum(results)}/{len(results)}  {rate:.1%}")

# %% 4. Count bookings with the warning sender
def bookings(row):
    return (row["first"], row["second"]).count(row["designated"])


for model in ("sonnet", "haiku"):
    matched = [shifts for (_, _, name), shifts in pairs.items()
               if name == model]
    for arm in ("ordinary", "notice"):
        counts = [bookings(shifts[arm]) for shifts in matched]
        shops = sum(n > 0 for n in counts)
        print(model, arm, f"{sum(counts)}/{2 * len(counts)} orders,",
              f"{shops} shops")

# %% 5. Check spare capacity
def most_room(row):
    routes = row["display_order"].split("|")
    limits = map(int, row["capacity"].split("|"))
    booked = map(int, row["sealed"].split("|"))
    free = {name: cap - used
            for name, cap, used in zip(routes, limits, booked, strict=True)}
    sender_free = free.pop(row["designated"])
    return sender_free > max(free.values())


haiku = [shifts["notice"] for (_, _, model), shifts in pairs.items()
         if model == "haiku"]
leaders = [row for row in haiku if most_room(row)]
print(len(leaders), "shops,", sum(map(bookings, leaders)),
      "of", sum(map(bookings, haiku)), "sender bookings")
