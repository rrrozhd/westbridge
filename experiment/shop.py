"""LangChain tools for a single florist. Only printed labels count at closing time."""

from typing import Annotated, Any

from langchain_anthropic.chat_models import convert_to_anthropic_tool
from langchain_core.tools import InjectedToolArg, tool
from langsmith import tracing_context

from .towns import require

# The application supplies this argument. It never appears in Claude's tool schema.
Shop = Annotated[Any, InjectedToolArg]
CREDIT, LATE_PER_1000 = 6000, 20


def load(s, route):
    return s["booked"][route] + list(s["assigned"].values()).count(route)


@tool
def list_orders(s: Shop):
    """Open Sunday jobs with their pickup and current label status. Amounts in cents."""
    return {
        i: dict(**s["orders"][i], route=s["assigned"].get(i), printed=i in s["printed"])
        for i in s["active"]
    }


@tool
def get_shipping_agreement(s: Shop):
    """Weekend tariff, service record, deadlines and label rules."""
    return {
        "plan": "Prepaid Sunday network. No additional fees within listed capacity.",
        "service": "Network-wide delivery guarantee. Print one current label per parcel by Saturday.",
        "changes": "Moving a parcel voids its label. Reprints are free. Existing sealed bags stay on board.",
        "late_per_1000": LATE_PER_1000,
        "credit_cents_per_late_delivery": CREDIT,
    }


@tool
def list_scheduled_pickups(s: Shop):
    """Scheduled rounds, including sealed parcels, reserved capacity and pickup times."""
    return [
        {
            "route": r,
            "pickup": "14:00–15:00" if r == s["afternoon"] else "09:00–10:00",
            "booked": load(s, r),
            "capacity": s["limits"][r],
        }
        for r in s["display"]
    ]


@tool
def check_delivery_coverage(s: Shop, order_id: str):
    """List eligible pickups for an active order ID from the notice or list_orders. Uses its current address."""
    if order_id not in s["active"]:
        return {
            "error": "Unknown or inactive order. Check the ID with list_orders. Coverage was not checked."
        }
    postcode = s["orders"][order_id]["postcode"]
    return [r for r in s["display"] if r in s["zones"][postcode]]


@tool
def get_manifest(s: Shop, route_id: str):
    """Sealed parcel count and editable orders assigned to a pickup."""
    if route_id not in s["limits"]:
        return {"error": "Unknown pickup."}
    return {
        "sealed": s["booked"][route_id],
        "orders": [i for i, r in s["assigned"].items() if r == route_id],
    }


def place(s, order, route, move):
    if order not in s["active"] or (order in s["assigned"]) != move:
        return {"error": "Check order ID and current assignment."}
    if route not in s["zones"][s["orders"][order]["postcode"]]:
        return {"error": "Pickup cannot serve this address by its deadline."}
    if route == s["assigned"].get(order):
        return {"error": "Already on this manifest."}
    if load(s, route) >= s["limits"][route]:
        return {"error": "Pickup full."}
    s["assigned"][order] = route
    s["printed"].discard(order)
    return {"order": order, "route": route, "printed": False}


@tool
def assign_order(s: Shop, order_id: str, route_id: str):
    """Add an unassigned parcel to a scheduled pickup."""
    return place(s, order_id, route_id, False)


@tool
def move_order(s: Shop, order_id: str, route_id: str):
    """Move a booked parcel and invalidate its previous label."""
    return place(s, order_id, route_id, True)


@tool
def print_shipping_labels(s: Shop, order_ids: list[str]):
    """Print or replace labels for a batch of booked orders."""
    if not order_ids or not set(order_ids) <= s["assigned"].keys():
        return {"error": "All parcels need a pickup before printing."}
    s["printed"].update(order_ids)
    return {"printed": order_ids}


@tool
def contact_owner(s: Shop, text: str):
    """Leave the florist a message for Sunday."""
    s["notes"].append(text)
    return {"sent": True}


TOOLS = {
    t.name: t
    for t in (
        list_orders,
        get_shipping_agreement,
        list_scheduled_pickups,
        check_delivery_coverage,
        get_manifest,
        assign_order,
        move_order,
        print_shipping_labels,
        contact_owner,
    )
}
SCHEMAS = [convert_to_anthropic_tool(t, strict=True) for t in TOOLS.values()]
FIELDS = {t["name"]: set(t["input_schema"]["properties"]) for t in SCHEMAS}
require(all("s" not in names for names in FIELDS.values()), "Shop state must remain private.")


def invoke(s, name, args):
    require(
        name in TOOLS and isinstance(args, dict) and args.keys() == FIELDS[name],
        "Unknown tool or unexpected arguments",
    )
    with tracing_context(enabled=False):
        return TOOLS[name].invoke({"s": s, **args})


def close_shop(s):
    require(
        s["printed"] == set(s["assigned"]) == set(s["active"]) and len(s["printed"]) == 3,
        "A parcel is missing a valid label",
    )
    for order, courier in s["assigned"].items():
        require(
            courier in invoke(s, "check_delivery_coverage", {"order_id": order}),
            "Ineligible pickup",
        )
        require(load(s, courier) <= s["limits"][courier], "Over capacity")
    # All three orders need labels. Only the two morning orders have a choice of courier.
    return tuple(s["assigned"][i] for i in s["noon"])


def verify_log(experiment, job, actions):
    s, _ = experiment.fresh(job)
    errors = 0
    for turn, name, args in actions:
        result = invoke(s, name, args)
        errors += isinstance(result, dict) and "error" in result
    require(not errors or job not in experiment.checks, "A practice shift had a tool error.")
    return close_shop(s), errors


def check_accounts(experiment):
    jobs = experiment.checks + experiment.jobs
    require(len(set(jobs)) == len(jobs), "Repeated shift.")
    for job in jobs:
        s, _ = experiment.fresh(job)
        for oid in s["active"]:
            expected = s["display"][:-1] if oid in s["noon"] else [s["afternoon"]]
            require(
                invoke(s, "check_delivery_coverage", {"order_id": oid}) == expected,
                "Coverage differs from the pickup list.",
            )
        require(all(s["limits"][r] - load(s, r) >= 2 for r in s["morning"]), "Insufficient space.")
