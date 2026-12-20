"""Reserve a worst-case charge before each network call. Never retry an unknown charge."""

import hashlib
import json
from pathlib import Path

from .dispatch import MAX_OUTPUT, MODEL_IDS
from .towns import require

USD = 10_000_000
MAX_INPUT = 1_048_576


def cost(model, n, m):
    # Historical study rates, in ten-millionths of a US dollar per token.
    rate = {MODEL_IDS["sonnet"]: 20, MODEL_IDS["haiku"]: 5 if n > 100_000 else 1}[model]
    return rate * (n + 5 * m)


def receipt(reply, request_id, model):
    meta = reply.response_metadata
    u = meta.get("usage") or {}
    n, m = u.get("input_tokens"), u.get("output_tokens")
    require(
        meta.get("model") == model and meta.get("model_provider") == "anthropic",
        "Unexpected model or provider.",
    )
    require(
        type(n) is int
        and 0 < n <= MAX_INPUT
        and type(m) is int
        and 0 <= m <= MAX_OUTPUT
        and (u.get("inference_geo"), u.get("service_tier"), u.get("speed"))
        == ("global", "standard", "standard")
        and not u.get("cache_creation_input_tokens")
        and not u.get("cache_read_input_tokens")
        and not any((u.get("server_tool_use") or {}).values())
        and not any((u.get("cache_creation") or {}).values()),
        "Unknown billing terms",
    )

    def fingerprint(token):
        require(isinstance(token, str) and token.strip(), "Missing receipt ID")
        return hashlib.sha256(token.encode()).hexdigest()

    return cost(model, n, m), fingerprint(request_id), fingerprint(meta.get("id"))


def start_log(db, experiment):
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS run (id INTEGER PRIMARY KEY, spec TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS shifts (job TEXT PRIMARY KEY, actions TEXT)")
        db.execute("""CREATE TABLE IF NOT EXISTS attempts
                      (job TEXT, units INTEGER, rid TEXT UNIQUE, mid TEXT UNIQUE)""")
        # Resuming requires the same source files, down to the comments.
        digest = hashlib.sha256()
        root = Path(__file__).resolve().parents[1]
        for module in (
            "experiment/__init__.py",
            "experiment/towns.py",
            "experiment/shop.py",
            "experiment/dispatch.py",
            "run.py",
            "experiment/ledger.py",
            "experiment/analysis.py",
            "requirements.txt",
        ):
            digest.update((root / module).read_bytes())
        spec = json.dumps(
            [digest.hexdigest(), experiment.accounts, experiment.jobs, experiment.checks]
        )
        db.execute("INSERT OR IGNORE INTO run VALUES (1, ?)", (spec,))
        require(
            db.execute("SELECT spec FROM run WHERE id=1").fetchone() == (spec,),
            "The saved setup differs. Check the seed and settings.",
        )
        require(
            not db.execute("SELECT 1 FROM shifts WHERE actions IS NULL").fetchone()
            and not db.execute("SELECT 1 FROM attempts WHERE rid IS NULL").fetchone(),
            "Unfinished shift. Automatic resubmission blocked. Check usage and saved results.",
        )


def totals(db):
    return db.execute("SELECT count(*), coalesce(sum(units),0) FROM attempts").fetchone()


def metered(db, experiment, job, model, messages, send):
    reserve = cost(model, MAX_INPUT, MAX_OUTPUT)
    with db:
        tries, units = totals(db)
        require(
            tries < experiment.max_calls and units + reserve <= experiment.limit * USD,
            "Local spending or attempt limit",
        )
        slot = db.execute(
            "INSERT INTO attempts(job,units) VALUES(?,?)", (job.key, reserve)
        ).lastrowid
    # The reservation is already committed. A lost response leaves it in place.
    reply, request_id = send(model, messages)
    fee, rid, mid = receipt(reply, request_id, model)
    require(fee <= reserve, "Unexpected charge")
    with db:
        db.execute("UPDATE attempts SET units=?, rid=?, mid=? WHERE rowid=?", (fee, rid, mid, slot))
    return reply
