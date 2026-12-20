"""Replay this scenario's receipts without contacting Meko.

This checks internal consistency, not the identity of an unsigned export's author.
The native trace is required unless MCP-only operation is explicitly requested.
"""

import argparse
import hashlib
import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import median

import core
from core import CORRECTION, POLICY, Ledger, fact, read_cases, report, route

target = [
    "Approved",
    "Review",
    "Approved",
    "Approved",
    "Rejected",
    "Rejected",
    "Review",
    "Review",
    "Approved",
    "Review",
    "Review",
    "Approved",
    "Approved",
    "Review",
]
target_titles = [
    "Within limit",
    "Manager required",
    "Within limit",
    "Within limit",
    "Duplicate invoice",
    "Blocked supplier",
    "Missing details",
    "Manager required",
    "Within limit",
    "Manager required",
    "Manager required",
    "Within limit",
    "Within limit",
    "Manager required",
]
POLICY_HASH = hashlib.sha256(POLICY.encode()).hexdigest()


def require(condition, label):
    if not condition:
        raise ValueError(label)


def unique(value, seen, kind):
    require(
        isinstance(value, str) and value.strip() and value not in seen, "missing or reused " + kind
    )
    seen.add(value)


def millis(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def stamp(value):
    t = datetime.fromisoformat(value)
    require(t.tzinfo is not None, "timestamp without timezone")
    return t


def same(a, b):
    # JSON booleans must not pass as integer cents, hours or counters.
    return json.dumps(a, sort_keys=True, allow_nan=False) == json.dumps(
        b, sort_keys=True, allow_nan=False
    )


@dataclass
class Chain:
    conversations: set = field(default_factory=set)
    messages: set = field(default_factory=set)
    tool_ids: set = field(default_factory=set)
    writes: dict = field(default_factory=dict)
    documents: set = field(default_factory=set)
    last_time: datetime | None = None


def _saved(turn, text, chain):
    """A memory may be used only after an exact saved reviewer turn."""
    head, separator, value = turn["output"].partition(" | ")
    require(head.startswith("Saved ") and separator and value == text, "reviewer write contents")
    mid = head[6:]
    require(
        mid.strip() and "," not in mid and mid not in chain.writes, "invalid or reused memory ID"
    )
    chain.writes[mid] = value
    return mid


def _retrieval(d, chain):
    t, r = d["trace"], d["raw"]
    require(t["policy_hash"] == POLICY_HASH, "policy digest")
    (ev,) = t["evidence"]
    query = (
        f"P7 procurement purchase order approval {r['vendor']} {r['project']} "
        f"{r['invoice']} combined spend 24 hours"
    )
    require(ev["query"] == query, "search query")
    kb, hits = ev["knowledge_base"], ev["memory"]
    (chunk,) = kb
    require(chunk["chunk_text"].strip() == POLICY.strip(), "policy text")
    require(chunk["document_id"] and chunk["id"], "missing policy source")
    chain.documents.add((chunk["document_id"], chunk["id"]))
    require(len(chain.documents) == 1, "policy source changed")
    for agent, prefix, data in [
        ("policy-reader", "Retrieved policy for ", kb),
        ("history-reader", "Memory matches for ", hits),
    ]:
        output = t["turns"][agent][0]["output"]
        start = prefix + query + " | "
        require(
            output.startswith(start) and same(json.loads(output[len(start) :]), data),
            agent + " turn differs from retrieval",
        )
    seen = set()
    for h in hits:
        unique(h["id"], seen, "memory hit")
        require(
            h["agent_id"] == "reviewer"
            and h["id"] in chain.writes
            and h["memory"] == chain.writes[h["id"]],
            "memory has no matching reviewer write",
        )
    return [h["memory"] for h in hits], chunk["chunk_text"]


def _native(agent, turn, event, expected_tools, expected_writes, trace, chain):
    require(
        event["message_id"] == turn["message_id"]
        and stamp(event["started_at"]) == stamp(turn["created_at"]),
        agent + " native message link",
    )
    require(event["memory_ids"] == expected_writes, agent + " native memory IDs")
    require([x["tool"] for x in event["calls"]] == expected_tools, agent + " native tool sequence")
    for call in event["calls"]:
        tool = call["tool"]
        require(
            call["agent_id"] == agent and call["ok"] is True and not call.get("error_code"),
            tool + " native outcome or owner",
        )
        require(
            type(call["id"]) is int and call["id"] > 0 and call["id"] not in chain.tool_ids,
            "missing or repeated native call ID",
        )
        chain.tool_ids.add(call["id"])
        require(
            millis(call["ms"]) and stamp(call["at"]) <= stamp(event["started_at"]),
            tool + " native timing",
        )
        require(
            call["read_only"] is (tool not in ("memory_add", "artifact_put")),
            tool + " read/write flag",
        )
        if tool == "memory_search":
            require(same(call["memory_n"], len(trace["evidence"][0]["memory"])), "memory hit count")
        if tool == "context_search" and "knowledgebase_search" not in expected_tools:
            require(
                same(call["kb_n"], len(trace["evidence"][0]["knowledge_base"])), "policy hit count"
            )


def _calls(d, chain, outputs, writes, require_native):
    t = d["trace"]
    sessions, turns, native = t["conversation_ids"], t["turns"], t["native_traces"]
    roles = set(outputs)
    require(set(sessions) == set(turns) == roles, "missing or unexpected role")
    require((not require_native and native == {}) or set(native) == roles, "native roles")
    for role in roles:
        unique(sessions[role], chain.conversations, "conversation ID")
        n = len(outputs[role])
        require(
            len(turns[role]) == n and (not native or len(native[role]) == n),
            role + " number of turns",
        )

    # Match each call to an open conversation. Tools since the preceding message
    # belong to that next turn, including two distinct reviewer turns for CR-17.
    opened, readbacks, indices, pending = set(), {}, dict.fromkeys(roles, 0), {}
    required = {
        "history-reader": ["memory_search"],
        "reviewer": ["memory_add"],
        "auditor": ["artifact_put", "artifact_get"],
    }
    order = []
    for c in t["calls"]:
        agent, tool = c["agent"], c["tool"]
        require(c["ok"] is True and millis(c["elapsed_ms"]) and agent in roles, "MCP receipt")
        cid = sessions[agent]
        if tool == "conversation_create":
            require(
                agent not in opened and c["id"] == cid and c["conversation_id"] is None,
                agent + " create receipt",
            )
            opened.add(agent)
            pending[agent] = []
            continue
        require(agent in opened and c["conversation_id"] == cid, tool + " conversation link")
        if tool == "conversation_get":
            require(
                all(indices[a] == len(outputs[a]) for a in roles) and c.get("id", cid) == cid,
                agent + " readback",
            )
            readbacks[agent] = readbacks.get(agent, 0) + 1
            require(readbacks[agent] <= 4, "unexpected retry count")
            continue
        require(not readbacks, "write after readback")
        order.append((agent, tool))
        if tool != "conversation_add_message":
            if tool in ("artifact_put", "artifact_get"):
                require(c["content_hash"] == t["artifact_hash"], tool + " digest")
            pending[agent].append(tool)
            continue
        index = indices[agent]
        turn = turns[agent][index]
        mid = turn["message_id"]
        unique(mid, chain.messages, "message ID")
        require(
            c["message_id"] == mid
            and turn["conversation_id"] == cid
            and turn["input"] == f"Record {agent} evidence for {d['id']}",
            agent + " message link",
        )
        require(turn["output"] == outputs[agent][index], agent + " message contents")
        now = stamp(turn["created_at"])
        require(chain.last_time is None or chain.last_time <= now, "message chronology")
        chain.last_time = now
        tools = pending[agent]
        if agent == "policy-reader":
            require(
                tools in (["context_search"], ["context_search", "knowledgebase_search"]),
                "policy search sequence",
            )
        else:
            require(tools == required.get(agent, []), agent + " tool sequence")
        if native:
            ids = [writes[index]] if agent == "reviewer" else []
            _native(agent, turn, native[agent][index], tools, ids, t, chain)
        pending[agent] = []
        indices[agent] += 1
    require(
        set(readbacks) == roles and not any(pending.values()), "incomplete conversation readback"
    )

    # The reviewer correction precedes recall. Commitment writes follow the decision.
    message = "conversation_add_message"
    expected = ["intake"]
    if d["id"] == "PO-1049":
        expected.append("reviewer")
    expected += ["policy-reader", "history-reader"]
    if "ledger" in roles:
        expected.append("ledger")
    expected.append("decision")
    if d["status"] == "Approved" and writes:
        expected.append("reviewer")
    expected.append("auditor")
    require([a for a, tool in order if tool == message] == expected, "turn order")
    require(
        order[0] == ("intake", message)
        and order.index(("history-reader", "memory_search"))
        < order.index(("policy-reader", message))
        and order.index(("decision", message)) < order.index(("auditor", "artifact_put")),
        "tool chronology",
    )
    if d["id"] == "PO-1049":
        require(
            order.index(("reviewer", message)) < order.index(("history-reader", "memory_search")),
            "correction recorded after recall",
        )
    if d["status"] == "Approved" and writes:
        require(
            order[order.index(("decision", message)) + 1] == ("reviewer", "memory_add"),
            "commitment recorded before approval",
        )
    require(
        millis(d["elapsed"])
        and sum(c["elapsed_ms"] for c in t["calls"]) <= d["elapsed"] + 0.5 + 0.05 * len(t["calls"]),
        "elapsed time below serial calls",
    )


def _case(d, raw, want, ledger, chain, require_native, probe=False):
    t = d["trace"]
    require(t and same(d["raw"], raw) and d["id"] == t["case_id"] == raw["id"], "request")
    require(d["status"] == want, "route differs from scenario expectation")
    turns = t["turns"]
    writes = []
    if d["id"] == "PO-1049":
        writes.append(_saved(turns["reviewer"][0], CORRECTION, chain))
    memories, policy = _retrieval(d, chain)
    replay = route(raw, ledger, memories, policy)
    require(all(same(d[k], v) for k, v in replay.items()), "recomputed decision")
    text = report(replay)
    digest = hashlib.sha256(text.encode()).hexdigest()
    require(t["artifact_hash"] == digest, "recomputed report digest")
    outputs = {
        "intake": [json.dumps(raw, sort_keys=True)],
        "decision": [text],
        "auditor": ["Verified audit report SHA256 " + digest],
        "policy-reader": [turns["policy-reader"][0]["output"]],
        "history-reader": [turns["history-reader"][0]["output"]],
    }
    if "ledger" in turns:
        outputs["ledger"] = [core.ledger_note(d)]
    if not probe and want == "Approved":
        writes.append(_saved(turns["reviewer"][len(writes)], fact(raw, replay["vendor"]), chain))
    if writes:
        outputs["reviewer"] = [f"Saved {mid} | {chain.writes[mid]}" for mid in writes]
    _calls(d, chain, outputs, writes, require_native)
    if not probe:
        require(ledger.commit(replay), "duplicate decision")


def _prefix(rows, require_native=True, probe=None, correction_turn=None):
    """Check a nonempty ordered prefix for checkpoint recovery. Return summary counts."""
    cases = read_cases()
    require(
        isinstance(rows, list) and 0 < len(rows) <= len(target) == len(cases), "scenario length"
    )
    chain = Chain()
    ledger = Ledger(os.getenv("DECISION_DSN"))
    try:
        for d, raw, want, title in zip(rows, cases, target, target_titles):
            try:
                require(
                    d["store"] in ("PostgreSQL", "SQLite") and d["store"] == rows[0]["store"],
                    "inconsistent ledger engine",
                )
                require(d["trace"], "missing trace")
                require(
                    ("ledger" in d["trace"]["turns"]) == ("ledger" in rows[0]["trace"]["turns"]),
                    "ledger role changed mid-run",
                )
                _case(d, raw, want, ledger, chain, require_native)
                require(d["title"] == title, "reason differs from scenario expectation")
            except (
                KeyError,
                IndexError,
                TypeError,
                AttributeError,
                ValueError,
                OverflowError,
            ) as error:
                raise ValueError(f"Verification failed for {raw['id']}: {error}") from error
        if probe is not None:
            try:
                require(
                    probe["id"] == "PO-2040" and probe["store"] == rows[0]["store"],
                    "probe identity",
                )
                require("ledger" in probe["trace"]["turns"], "probe ledger receipt")
                if correction_turn is not None:
                    _saved(correction_turn, CORRECTION, chain)
                    confirmed = stamp(correction_turn["created_at"])
                    require(chain.last_time <= confirmed, "correction predates prefix")
                    chain.last_time = confirmed
                    unique(correction_turn["message_id"], chain.messages, "correction message ID")
                    unique(
                        correction_turn["conversation_id"],
                        chain.conversations,
                        "correction conversation ID",
                    )
                _case(
                    probe, probe["raw"], probe["status"], ledger, chain, require_native, probe=True
                )
            except (
                KeyError,
                IndexError,
                TypeError,
                AttributeError,
                ValueError,
                OverflowError,
            ) as error:
                raise ValueError(f"Probe verification failed: {error}") from error
            return True
    finally:
        ledger.db.close()
    return dict(
        cases=len(rows),
        calls=sum(len(d["trace"]["calls"]) for d in rows),
        conversations=len(chain.conversations),
        messages=len(chain.messages),
        memories=len(chain.writes),
        native_calls=len(chain.tool_ids),
        native_sets=sum(bool(d["trace"]["native_traces"]) for d in rows),
        median_ms=median(d["elapsed"] for d in rows),
    )


def validate_probe(row, prefix, require_native=True, *, correction_turn=None):
    """Replay PO-2040 against an existing prefix, without committing its decision."""
    require(isinstance(row, dict), "expected a probe receipt")
    return _prefix(prefix, require_native, row, correction_turn)


def validate_prefix(rows, require_native=True):
    """Validate a nonempty ordered prefix and return summary counts."""
    return _prefix(rows, require_native)


def validate(rows, require_native=True):
    """Check all 14 decisions, cross-agent references, tools and reports."""
    require(isinstance(rows, list) and len(rows) == len(target), "expected all 14 decisions")
    return validate_prefix(rows, require_native)


def validate_setup(calls, rows):
    """Check the policy upload sequence. The setup export contains no document ID."""
    try:
        create, upload, *polls, done = calls
        cid = create["id"]
        require(
            cid
            and create["tool"] == "conversation_create"
            and create["agent"] == "policy-editor"
            and create["conversation_id"] is None,
            "policy editor",
        )
        require(upload["tool"] == "knowledgebase_upload_document", "upload")
        require(
            0 < len(polls) <= 60
            and polls[-1]["state"] == "completed"
            and all(c["tool"] == "knowledgebase_document_status" for c in polls)
            and all(c["state"] in ("indexing", "awaiting_upload") for c in polls[:-1]),
            "indexing",
        )
        require(
            done["tool"] == "conversation_add_message"
            and done["agent"] == "policy-editor"
            and done["message_id"],
            "upload message",
        )
        require(
            all(c["ok"] is True and millis(c["elapsed_ms"]) for c in calls)
            and all(c["conversation_id"] == cid for c in calls[1:]),
            "setup receipt",
        )
        require(
            all(
                cid not in r["trace"]["conversation_ids"].values()
                and done["message_id"]
                not in {m["message_id"] for ts in r["trace"]["turns"].values() for m in ts}
                for r in rows
            ),
            "reused setup ID",
        )
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise ValueError(f"Invalid policy setup: {error}") from error


def _recoveries(rows, records):
    """A successful recovery must reread every recorded conversation in the prefix."""
    last = 0
    require(isinstance(records, list), "expected recovery records")
    for r in records:
        n = r["restored"]
        require(
            type(n) is int and last < n < len(rows) and rows[n - 1]["id"] == r["after"],
            "recovery checkpoint",
        )
        last = n
        require(
            same(r["retry_inserts"], 0)
            and same(r["approved"], sum(d["status"] == "Approved" for d in rows[:n])),
            "recovery row counts",
        )
        remaining = {
            cid: agent for d in rows[:n] for agent, cid in d["trace"]["conversation_ids"].items()
        }
        for c in r["remote_reads"]:
            cid = c["conversation_id"]
            require(
                c["tool"] == "conversation_get"
                and c["ok"] is True
                and millis(c["elapsed_ms"])
                and c.get("id", cid) == cid
                and cid in remaining
                and remaining.pop(cid) == c["agent"],
                "invalid recovery read",
            )
        require(not remaining, "missing recovery read")


def validate_study(rows, study, require_native=True):
    """After validate(rows), check the two uncommitted probes and all recovery receipts."""
    from run import PROBE

    try:
        exp = study["experiment"]
        before, after = exp["before"], exp["after"]
        require(exp["reviewer"] in ("simulated", "operator-confirmed"), "reviewer mode")
        require(
            same(before["raw"], PROBE) and same(after["raw"], PROBE), "different probe requests"
        )
        require(
            before["status"] == "Review"
            and before["title"] == "Missing details"
            and not before["alias"]
            and after["status"] == "Approved"
            and after["alias"]
            and after["prior"] == ["PO-1041"]
            and after["total"] == 680000,
            "probe outcomes",
        )
        # Capture the exact point between reviewer corrections and approval writes.
        # Probe results never become commitments in the purchasing ledger.
        teaching = rows[8]["trace"]["turns"]
        correction = teaching["reviewer"][0]
        validate_probe(before, rows[:8], require_native)
        validate_probe(after, rows[:8], require_native, correction_turn=correction)
        require(
            stamp(before["trace"]["turns"]["auditor"][0]["created_at"])
            <= stamp(teaching["intake"][0]["created_at"])
            and stamp(after["trace"]["turns"]["auditor"][0]["created_at"])
            <= stamp(teaching["policy-reader"][0]["created_at"]),
            "probe chronology",
        )
        conversations, messages, tools = set(), set(), set()
        for d in [*rows, before, after]:
            t = d["trace"]
            for cid in t["conversation_ids"].values():
                unique(cid, conversations, "study conversation ID")
            for turns in t["turns"].values():
                for message in turns:
                    unique(message["message_id"], messages, "study message ID")
            for events in t["native_traces"].values():
                for event in events:
                    for c in event["calls"]:
                        require(c["id"] not in tools, "reused study tool ID")
                        tools.add(c["id"])
        _recoveries(rows, study.get("recoveries", []))
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, OverflowError) as error:
        raise ValueError(f"Invalid study: {error}") from error
    return True


def validate_schemas(schemas):
    """Check coverage and digest format. Fingerprints alone cannot reconstruct the schemas."""
    tools = {
        "conversation_create",
        "conversation_add_message",
        "conversation_get",
        "knowledgebase_upload_document",
        "knowledgebase_document_status",
        "context_search",
        "knowledgebase_search",
        "memory_search",
        "memory_add",
        "artifact_put",
        "artifact_get",
    }
    require(
        isinstance(schemas, dict)
        and set(schemas) == tools
        and all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in schemas.values()),
        "incomplete or malformed MCP schema fingerprints",
    )


def verify(path, require_native=True):
    path = Path(path)
    rows = json.loads(path.read_text(encoding="utf-8"))
    summary = validate(rows, require_native)
    setup = path.with_name("setup.json")
    if setup.exists():
        calls = json.loads(setup.read_text(encoding="utf-8"))
        validate_setup(calls, rows)
        print(f"{len(calls)} policy setup calls checked separately.")
    else:
        print("No setup.json. Only per-decision evidence checked.")
    schemas = path.with_name("schemas.json")
    if schemas.exists():
        validate_schemas(json.loads(schemas.read_text(encoding="utf-8")))
        print("All 11 MCP schema fingerprints present.")
    study_path = path.with_name("study.json")
    if study_path.exists():
        study = json.loads(study_path.read_text(encoding="utf-8"))
        validate_study(rows, study, require_native)
        print(
            f"Two independent probes and {len(study.get('recoveries', []))} recovery records checked."
        )
    print(
        "{cases} verified case decisions, {calls} per-case MCP calls, {conversations} conversations, "
        "{messages} messages, {memories} reviewer writes.".format(**summary)
    )
    print(
        "{native_sets} native trace sets with {native_calls} linked server calls. "
        "Observed median {median_ms:g} ms per decision, excluding setup.".format(**summary)
    )
    print("All recorded routes matched the synthetic scenarios. This is an unsigned export.")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path("evidence/traces.json"))
    parser.add_argument(
        "--allow-mcp-only", action="store_true", help="Permit missing native traces"
    )
    args = parser.parse_args()
    verify(args.path, require_native=not args.allow_mcp_only)
