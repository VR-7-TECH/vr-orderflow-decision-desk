"""Build read-only exhibits from the same saved receipts used for replay."""

import argparse
import json
from pathlib import Path
from statistics import median

from core import BASE, CORRECTION, POLICY, Ledger, report, route
from verify import target, target_titles, validate


def measured(rows):
    # Hold the prefix fixed. The SQL-only control knows the approved commitments,
    # but has no learned identities. The isolated case has no historical rows.
    empty, ledger = Ledger(), Ledger()
    results, required, found = [], 0, 0
    for d, status, title in zip(rows, target, target_titles, strict=True):
        r = d["raw"]
        cold = route(r, empty, [])
        facts = [
            f[0] for f in ledger.run("SELECT fact FROM ledger WHERE result='Approved'").fetchall()
        ]
        sql = route(r, ledger, facts)
        _past, matches, duplicate = ledger.lookup(d["vendor"], r)
        needs = {m[2] for m in matches}
        if duplicate:
            needs.add(duplicate[1])
        if d["alias"]:
            needs.add(CORRECTION)
        hits = {h["memory"] for h in d["trace"]["evidence"][0]["memory"]}
        required += len(needs)
        found += len(needs & hits)
        results.append(
            dict(
                id=d["id"],
                expected=[status, title],
                shared=[d["status"], d["title"]],
                isolated=[cold["status"], cold["title"]],
                sql=[sql["status"], sql["title"]],
                needed=len(needs),
                found=len(needs & hits),
            )
        )
        ledger.commit(d)
    empty.db.close()
    ledger.db.close()

    def scores(k):
        return {
            "status": sum(r[k][0] == r["expected"][0] for r in results),
            "reason_and_status": sum(r[k] == r["expected"] for r in results),
        }

    calls = [c for d in rows for c in d["trace"]["calls"]]
    return dict(
        needed=required,
        found=found,
        results=results,
        scores={k: scores(k) for k in ["shared", "sql", "isolated"]},
        median_ms=median(d["elapsed"] for d in rows),
        per_case_calls=len(calls),
        errors=sum(not c["ok"] for c in calls),
        policy_hits=sum(bool(d["trace"]["evidence"][0]["knowledge_base"]) for d in rows),
    )


def audit_text(rows, kind, extra, metrics):
    lines = [
        "VR OrderFlow Decision Desk    /    Purchasing audit",
        kind,
        "Fictional orders in USD. No purchase was executed.",
        "Cases use December 2026 Central Standard Time. Server event times are UTC.",
        "Policy snapshot",
        POLICY.strip(),
        "",
    ]
    if metrics:
        lines.extend(
            [
                f"Required facts recovered    {metrics['found']}/{metrics['needed']}",
                f"Policy retrievals    {metrics['policy_hits']}/{len(rows)}",
                f"Per-decision MCP calls    {metrics['per_case_calls']}   Errors    {metrics['errors']}",
                "Unsigned receipts. Timings exclude policy setup and ledger commits.",
                "",
            ]
        )
    for d in rows:
        t = d["trace"]
        lines += ["-" * 74, t["turns"]["decision"][0]["output"] if t else report(d)]
        if t:
            lines += [
                "Decision conversation    " + t["conversation_ids"]["decision"],
                "Policy document    " + t["evidence"][0]["knowledge_base"][0]["document_id"],
                "Artifact SHA-256    " + t["artifact_hash"],
                f"Elapsed    {d['elapsed']} ms    /    {len(t['calls'])} MCP calls",
            ]
            for agent in t["turns"]:
                calls = [
                    c["tool"] for turn in t["native_traces"].get(agent, []) for c in turn["calls"]
                ]
                lines.append(f"  {agent:<16} {t['conversation_ids'][agent]}    {', '.join(calls)}".rstrip())
            for hit in t["evidence"][0]["memory"]:
                text = hit["memory"]
                if (d["alias"] and text == CORRECTION) or any(
                    text.startswith("Approved " + i + " ") for i in d["prior"]
                ):
                    lines.append("  Matched memory    " + hit["id"] + "    " + text)
        lines.append("")
    if "experiment" in extra:
        x = extra["experiment"]
        lines += [
            "Controlled identity check    /    PO-2040    /    reviewer " + x["reviewer"],
            "No ledger writes. Same input, same rule and same eight-case prefix.",
        ]
        for side in ["before", "after"]:
            d = x[side]
            lines += [side.upper(), report(d), d["trace"].get("artifact_hash", "Offline exercise")]
    for rec in extra.get("recoveries", []):
        lines += [
            "",
            f"Restart after {rec['after']}    {rec['restored']} rows rebuilt, "
            f"{len(rec['remote_reads'])} remote reads, {rec['retry_inserts']} duplicate inserts.",
        ]
    return "\n".join(lines) + "\n"


def render(rows, dest, kind, extra):
    recorded = bool(rows[0]["trace"])
    metrics = {}
    if recorded:
        native = bool(rows[0]["trace"].get("native_traces"))
        validate(rows, require_native=native)
        if extra:
            from verify import validate_study

            validate_study(rows, extra, require_native=native)
        metrics = measured(rows)
    elif any(r["trace"] for r in rows):
        raise ValueError("Mixed recording and exercise")
    audit = audit_text(rows, kind, extra, metrics)
    packet = json.dumps(
        dict(kind=kind, rows=rows, policy=POLICY, audit=audit, study=extra, metrics=metrics),
        ensure_ascii=False,
        allow_nan=False,
    )
    template = (BASE / "desk.html").read_text(encoding="utf-8")
    if template.count("__DATA__") != 1:
        raise ValueError("Invalid HTML template")
    dest.mkdir(parents=True, exist_ok=True)
    if metrics:
        (dest / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (dest / "audit.txt").write_text(audit, encoding="utf-8", newline="\n")
    (dest / "Decision-Desk.html").write_text(
        template.replace("__DATA__", packet.replace("<", "\\u003c")), encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path, nargs="?", default=Path("evidence"))
    folder = p.parse_args().folder
    rows = json.loads((folder / "traces.json").read_text(encoding="utf-8"))
    study = folder / "study.json"
    extra = json.loads(study.read_text(encoding="utf-8")) if study.exists() else {}
    kind = (
        ("Recorded Meko MCP" if rows[0]["trace"] else "Offline exercise") + " + " + rows[0]["store"]
    )
    if rows[0]["trace"]:
        validate(rows)
    render(rows, folder, kind, extra)
