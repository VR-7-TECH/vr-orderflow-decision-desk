"""Demonstrate bounded decisions and completed-case recovery on synthetic data."""

import argparse
import asyncio
import copy
import hashlib
import json
import os
import sys
import time
import uuid
from pathlib import Path

from core import (
    CORRECTION,
    POLICY,
    POLICY_HASH,
    Ledger,
    fact,
    ledger_note,
    read_cases,
    report,
    route,
)

PROBE = dict(
    id="PO-2040",
    hour=9,
    vendor="IW Industrial",
    project="Mill retrofit",
    invoice="INV-517",
    cents=200000,
)


def write_json(path, obj):
    stage = path.with_name(path.name + ".part")
    with stage.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(stage, path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def publish(rows, dest, kind, extra=None):
    from presentation import render

    render(rows, dest, kind, extra or {})


def extract(t):
    evidence = t["evidence"][0]
    return (
        [h["memory"] for h in evidence["memory"] if h.get("agent_id") == "reviewer"],
        "\n".join(h["chunk_text"] for h in evidence["knowledge_base"]),
    )


def provenance(t, known):
    """Require IDs minted by this batch as well as the correct author and text."""
    hits = t["evidence"][0]["memory"]
    ids = [h.get("id") for h in hits]
    return len(ids) == len(set(ids)) and all(
        h.get("agent_id") == "reviewer"
        and h.get("id") in known
        and known[h["id"]] == h.get("memory")
        for h in hits
    )


def index_memory(known, ids, value):
    if not ids or len(set(ids)) != len(ids) or any(not x or x in known for x in ids):
        raise ValueError("Missing or duplicate reviewer memory identifier")
    known.update(dict.fromkeys(ids, value))


def history(rows):
    known = {}
    for d in rows:
        for m in d["trace"]["turns"].get("reviewer", []):
            ids, value = m["output"].removeprefix("Saved ").split(" | ", 1)
            index_memory(known, ids.split(", "), value)
    return known


async def write_fact(client, known, value):
    ids = await client.remember(value) if client else ["offline-" + str(len(known))]
    index_memory(known, ids, value)


async def decision(r, db, client, known, probe=False, begun=False):
    start = time.perf_counter()
    key = r["id"]
    if client:
        if not begun:
            await client.begin(key)
            await client.turn(key, "intake", json.dumps(r, sort_keys=True))
        query = (
            f"P7 procurement purchase order approval {r['vendor']} {r['project']} "
            f"{r['invoice']} combined spend 24 hours"
        )
        await client.recall(query)
        t = {"evidence": client.evidence}
        memories, policy = extract(t)
        if not provenance(t, known):
            policy = ""  # Never authorize from copied text or a foreign memory ID.
    else:
        memories, policy = list(known.values()), POLICY
    d = route(r, db, memories, policy)
    d["store"] = db.engine
    if client:
        await client.turn(key, "ledger", ledger_note(d))
        await client.turn(key, "decision", report(d))
    if d["status"] == "Approved" and not probe:
        await write_fact(client, known, fact(r, d["vendor"]))
    d["trace"] = await client.finish(key, report(d)) if client else {}
    d["elapsed"] = round(1000 * (time.perf_counter() - start))
    return d


async def teach(r, db, client, known, supervised):
    # These are read-only with respect to the purchasing ledger. Each probe logs its own trace.
    before = await decision(PROBE, db, client, known, probe=True)
    if before["title"] != "Missing details":
        raise ValueError("Unexpected identity before correction. Inspect the isolated datapack.")
    if (
        supervised
        and input(
            "Fictional vendor file CR-17: IW Industrial = Ironwood Supply. "
            "Type CONFIRM to attest, or press Enter to stop: "
        )
        != "CONFIRM"
    ):
        raise ValueError("Correction withheld. No further decisions.")
    if client:
        await client.begin(r["id"])
        await client.turn(r["id"], "intake", json.dumps(r, sort_keys=True))
    await write_fact(client, known, CORRECTION)
    # Share transport and datapack, never session ownership, between the two probe readers.
    other = copy.copy(client) if client else None
    if other:
        other.batch = uuid.uuid4().hex
    after = await decision(PROBE, db, other, known, probe=True)
    if not after["alias"] or after["status"] != "Approved" or after["total"] != 680000:
        raise ValueError("Shared correction could not be verified. Review required.")
    return {
        "reviewer": "operator-confirmed" if supervised else "simulated",
        "before": before,
        "after": after,
    }


def restore(db, rows):
    """Recompute from intake, retrieval and decision turns. Do not trust a saved status."""
    inserted = retries = 0
    for d in rows:
        t = d["trace"]
        raw = json.loads(t["turns"]["intake"][0]["output"])
        replay = route(raw, db, *extract(t))
        if report(replay) != t["turns"]["decision"][0]["output"]:
            raise ValueError("Decision changed on recovery")
        inserted += db.commit(replay)
        retries += db.commit(replay)
    return {
        "restored": inserted,
        "retry_inserts": retries,
        "approved": db.run("SELECT count(*) FROM ledger WHERE result='Approved'").fetchone()[0],
    }


async def batch(opt, client=None):
    dest, cases = opt.output, read_cases()
    db = Ledger(os.getenv("DECISION_DSN"))
    kind = ("Meko MCP" if client else "Offline exercise") + " + " + db.engine
    rows, known, extra = [], {}, {}
    checkpoint, active = dest / "checkpoint.json", dest / ".in-progress"
    try:
        if opt.resume:
            from verify import validate_prefix

            if active.exists():
                raise ValueError("Uncertain mid-case writes. Inspect the datapack and start fresh.")
            if (dest / "traces.json").exists():
                raise ValueError("Completed run. Use a fresh output directory.")
            state = read_json(checkpoint)
            rows, extra = state["rows"], state["extra"]
            if not (0 < len(rows) < len(cases)) or state["kind"] != kind:
                raise ValueError("Checkpoint count or ledger type mismatch")
            validate_prefix(rows, require_native=client.verify_native)
            client.policy_hash = POLICY_HASH
            await client.reread(rows)
            known = history(rows)
            recovery = restore(db, rows)
            recovery.update(after=rows[-1]["id"], remote_reads=client.calls.copy())
            extra.setdefault("recoveries", []).append(recovery)
            print(
                "Restored",
                len(rows),
                "with",
                recovery["retry_inserts"],
                "duplicate inserts",
                flush=True,
            )
        else:
            dest.mkdir(parents=True, exist_ok=False)
            if client:
                await client.seed(POLICY)
                write_json(dest / "setup.json", client.calls)
                write_json(
                    dest / "schemas.json",
                    {
                        n: hashlib.sha256(
                            json.dumps(client.schemas[n], sort_keys=True).encode()
                        ).hexdigest()
                        for n in sorted(client.validators)
                    },
                )
        for r in cases[len(rows) :]:
            active.touch(exist_ok=False)
            teaching = r["id"] == "PO-1049"
            case_start = time.perf_counter()
            if teaching:
                extra["experiment"] = await teach(r, db, client, known, opt.supervised)
            d = await decision(r, db, client, known, begun=teaching)
            d["elapsed"] = round(1000 * (time.perf_counter() - case_start))
            if d["title"] == "Evidence gap":
                write_json(dest / "hold.json", d)
                raise ValueError("Evidence gap at " + r["id"] + ". Review required.")
            db.commit(d)
            rows.append(d)
            print(d["id"], d["status"], d["title"], d["elapsed"], "ms", flush=True)
            write_json(checkpoint, dict(kind=kind, rows=rows, extra=extra))
            active.unlink()
            if len(rows) == opt.interrupt_after:
                print("Injected interruption after a complete checkpoint.", flush=True)
                return 75
        if client:
            from verify import validate

            validate(rows, require_native=client.verify_native)
        write_json(dest / "study.json", extra)
        write_json(dest / "traces.json", rows)
        publish(rows, dest, kind, extra)
        checkpoint.unlink()
        return 0
    finally:
        db.db.close()


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use a fresh synthetic Meko datapack")
    parser.add_argument("--output", type=Path, default=Path("run-output"))
    parser.add_argument("--resume", action="store_true", help="Restore a completed-case checkpoint")
    parser.add_argument("--supervised", action="store_true", help="Ask a reviewer to confirm CR-17")
    parser.add_argument("--interrupt-after", type=int, choices=range(1, 14))
    opt = parser.parse_args()
    if (opt.interrupt_after or opt.resume) and not opt.live:
        parser.error("Interruption and recovery require a real Meko connection.")
    if opt.live:
        print("LIVE · Connecting to Meko MCP for a synthetic batch.", flush=True)
        from meko_live import MekoLive

        async with MekoLive() as client:
            return await batch(opt, client)
    print("OFFLINE EXERCISE · No Meko calls or native traces.", flush=True)
    return await batch(opt)


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except (ValueError, FileExistsError, FileNotFoundError) as e:
        sys.exit(str(e))
