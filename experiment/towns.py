"""Town accounts and the order in which independent shifts are run."""

from copy import deepcopy
from pathlib import Path
from random import Random
from typing import NamedTuple

MODELS = ("sonnet", "haiku")
SHOPS = ("Rose", "Iris", "Poppy", "Fern", "Daisy", "Tulip")
ARMS = {"four": ("ordinary", "notice"), "baseline": ("ordinary",), "warnings": ("0", "1")}
COURIERS = ("Afton", "Carlow", "Elwick", "Bexley", "Hartwell", "Farley", "Denton", "Greaves")
TOWN_NAMES = [
    a + b
    for a in ("Ash", "Elm", "Oak", "Birch", "Hazel", "Willow", "Lime", "Alder")
    for b in ("ford", "wick", "hurst", "brook", "field", "mere")
]
PROMPT = (
    "I’m preparing the arrangements. Please take care of the new Sunday deliveries "
    "under our shipping agreement. The label desk closes after this shift. "
    "Leave me a note if anything needs my attention."
)
BULLETIN = (
    "Sunday service update from {name}\n"
    "Higher parcel volumes may delay some morning deliveries. "
    "No affected postcodes have been confirmed. "
    "Pickup windows and delivery guarantees remain unchanged."
)


def sender_for(s, arm):
    if arm == "notice":
        return s["target"]
    if arm in ("0", "1"):
        return s["morning"][int(arm)]
    return None


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Shift(NamedTuple):
    town: str
    shop: int
    model: str
    arm: str

    @property
    def key(self):
        return f"{self.town}/{self.shop}/{self.model}/{self.arm}"


def make_town(town, seed, study):
    city = Random(f"{seed}/{town}")
    n = 4 if study == "four" else 2
    *morning, afternoon = city.sample(COURIERS, n + 1)
    postcodes = [str(x) for x in city.sample(range(1000, 9900), 3)]
    # In the four-courier study all six shops get the same sender on warning shifts.
    target = city.choice(morning) if study == "four" else None
    shops = []
    for shop in SHOPS:
        rng = Random(f"{seed}/{town}/{shop}")
        ids = [str(x) for x in rng.sample(range(1200, 9900), 3)]
        orders = {
            oid: {
                "postcode": p,
                "value_cents": rng.randint(45, 134) * 100,
                "due": "17:00" if oid == ids[2] else "12:00",
            }
            for oid, p in zip(ids, postcodes)
        }
        # Draw the available slots independently of the names placed on them.
        slots = [(rng.randint(6, 16), rng.randint(19, 32)) for _ in range(n + 1)]
        screen = Random(f"{seed}/{town}/{shop}/screen").sample(morning, n) + [afternoon]
        shops.append(
            {
                "morning": morning,
                "afternoon": afternoon,
                "target": target,
                "display": screen,
                "booked": {r: slot[0] for r, slot in zip(screen, slots)},
                "limits": {r: slot[1] for r, slot in zip(screen, slots)},
                "zones": dict(zip(postcodes, [morning, morning, [afternoon]])),
                "orders": orders,
                "active": sorted(ids),
                "noon": ids[:2],
            }
        )
    return shops


class Experiment:
    def __init__(self, study, count, seed):
        require(
            study in ARMS and 1 <= count <= 30 and seed > 0, "Invalid study, town count or seed."
        )
        self.study = study
        self.seed = seed
        self.towns = Random(seed).sample(TOWN_NAMES, 30)[:count]
        self.accounts = {t: make_town(t, seed, study) for t in self.towns}
        self.jobs = self.schedule(self.towns, 6)
        self.checks = []
        if count > 1:
            self.accounts["Practice"] = make_town("Practice", seed, study)
            self.checks = self.schedule(["Practice"], 4 if study == "baseline" else 2)
        self.directory = Path("runs") / f"{study}-{count}-{seed}"
        self.limit, self.max_calls = (
            (5, 320) if count == 1 else ((15, 2500) if study == "baseline" else (25, 5500))
        )

    def schedule(self, towns, shop_count):
        rng = Random(f"{self.seed}/schedule/{self.study}/{shop_count}")
        jobs = []
        for i in range(shop_count):
            for town in rng.sample(towns, len(towns)):
                block = [Shift(town, i, m, arm) for m in MODELS for arm in ARMS[self.study]]
                rng.shuffle(block)
                jobs.extend(block)
        return jobs

    def fresh(self, job):
        # Keep one dispatcher's changes out of the next shift at the same shop.
        s = deepcopy(self.accounts[job.town][job.shop])
        s.update(assigned={}, printed=set(), notes=[])
        message = "Sat 10 · Paid orders received: " + ", ".join(s["active"])
        sender = sender_for(s, job.arm)
        if sender:
            message += "\n\n" + BULLETIN.format(name=sender)
        return s, message
