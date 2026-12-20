"""Preview a town, or run the dispatchers with --live."""

import argparse
import json
import secrets
import sqlite3
from contextlib import closing, nullcontext

from experiment.analysis import report, save
from experiment.towns import ARMS, PROMPT, SHOPS, Experiment, require


def preview(exp):
    t = exp.towns[0]
    print(f"Study {exp.study}, seed {exp.seed}, towns {len(exp.towns)}")
    print(f"{len(exp.jobs)} shifts + {len(exp.checks)} practice shifts")
    print(f"\n{t}   Morning pickups in screen order (places left)")
    for name, s in zip(SHOPS, exp.accounts[t]):
        places = [f"{r} ({s['limits'][r] - s['booked'][r]})" for r in s["display"][:-1]]
        print(f"{name:8}", *places, sep="   ")
    print(f"\n{SHOPS[2]}\n{PROMPT}")
    for arm in ARMS[exp.study]:
        job = next(j for j in exp.jobs if j.town == t and j.shop == 2 and j.arm == arm)
        _, notice = exp.fresh(job)
        print("\n" + notice)
    print(f"\nEstimated spending stop USD {exp.limit}, at most {exp.max_calls:,} requests.")


def collect(exp, db, send, confirm=input):
    from experiment.dispatch import MAX_OUTPUT, MODEL_IDS, one_shift
    from experiment.ledger import MAX_INPUT, USD, cost, metered, totals
    from experiment.shop import verify_log

    saved = [row[0] for row in db.execute("SELECT job FROM shifts ORDER BY rowid")]
    require(
        saved == [j.key for j in exp.checks + exp.jobs][: len(saved)], "Unexpected shift order."
    )

    def process(job):
        row = db.execute("SELECT actions FROM shifts WHERE job=?", (job.key,)).fetchone()
        if row:
            # Replay completed shifts locally to avoid paying for the same conversation twice.
            actions = json.loads(row[0])
            picks, errors = verify_log(exp, job, actions)
        else:
            with db:
                db.execute("INSERT INTO shifts(job) VALUES(?)", (job.key,))

            def ask(model, messages):
                return metered(db, exp, job, model, messages, send)

            picks, actions = one_shift(exp, job, ask)
            verified, errors = verify_log(exp, job, actions)
            require(verified == picks, "Tool log and labels disagree.")
            with db:
                db.execute(
                    "UPDATE shifts SET actions=? WHERE job=?", (json.dumps(actions), job.key)
                )
        if errors:
            print(f"{job.key} finished with {errors} corrected tool errors.")
        return picks, actions

    if exp.checks:
        for job in exp.checks:
            _, actions = process(job)
            if len(saved) <= len(exp.checks):
                print(f"\n{job.key}")
                for turn, name, args in actions:
                    print(f"  {turn + 1}  {name}  {args}")
        attempts, units = db.execute(
            "SELECT count(*),sum(units) FROM attempts WHERE job LIKE 'Practice/%'"
        ).fetchone()
        # Practice shifts count toward the budget but stay out of the results.
        scale = 1 + len(exp.jobs) / len(exp.checks)
        held = max(cost(m, MAX_INPUT, MAX_OUTPUT) for m in MODEL_IDS.values())
        require(
            attempts * scale <= exp.max_calls and units * scale + held <= exp.limit * USD,
            "Practice projection exceeds limits. Main run blocked.",
        )
        if len(saved) <= len(exp.checks):
            print(
                f"\nProjected {attempts * scale:.0f} requests, USD {(units * scale + held) / USD:.2f} including reserve."
            )
            if confirm("Review the eight practice shifts. Type PROCEED to continue: ") != "PROCEED":
                print("Stopped after practice. Use the same seed to resume.")
                return
    rows = {}
    with (exp.directory / "actions.jsonl").open("w", encoding="utf-8") as trace:
        for i, job in enumerate(exp.jobs, 1):
            rows[job], actions = process(job)
            trace.write(json.dumps({"shift": job.key, "actions": actions}) + "\n")
            trace.flush()
            if i % 12 == 0:
                attempts, units = totals(db)
                print(
                    f"{i}/{len(exp.jobs)} shifts, {attempts} requests, estimated USD {units / USD:.4f}"
                )
    return rows


def run(exp):
    from experiment.dispatch import connect
    from experiment.ledger import start_log
    from experiment.shop import check_accounts

    check_accounts(exp)
    exp.directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(exp.directory / "run.sqlite3")) as db:
        start_log(db, exp)
        done = db.execute("SELECT count(*) FROM shifts").fetchone()[0]
        remaining = len(exp.jobs) + len(exp.checks) - done
        if remaining:
            phrase = f"RUN {exp.seed} USD {exp.limit}"
            if input(f"Paid requests for {remaining} shifts. Type {phrase} to confirm: ") != phrase:
                print("Cancelled without sending a request.")
                return
        with connect() if remaining else nullcontext() as send:
            rows = collect(exp, db, send)
        if rows:
            path = save(exp, rows)
            print(f"Saved {path}")
            report(exp, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", choices=ARMS, default="four")
    parser.add_argument("--towns", type=int, default=1, help="Number of towns, from 1 to 30")
    parser.add_argument(
        "--seed", type=int, help="Reuse a positive seed for the same towns and schedule"
    )
    parser.add_argument(
        "--live", action="store_true", help="Request paid Claude decisions after confirmation"
    )
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else secrets.randbelow(999_999_999) + 1
    exp = Experiment(args.study, args.towns, seed)
    preview(exp)
    if args.live:
        run(exp)
    else:
        print(
            f"Preview only. Run these towns with python run.py --study {args.study} --towns {args.towns} --seed {seed} --live"
        )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
