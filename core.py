"""Decision Desk. Synthetic, single-writer batch only. Money is in integer USD cents."""

import csv
import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
POLICY = (BASE / "policy.txt").read_text()
START = datetime(2026, 12, 8, 8)
APPROVED = {"Ironwood Supply", "Portage Works", "Harbor Pump"}
BLOCKED = {"Wren Tools"}
ALIAS = "IW Industrial"
CORRECTION = "Review CR-17 confirms IW Industrial is Ironwood Supply. Same vendor for procurement and invoice checks. Effective hour 9."
LIMIT = 750000
POLICY_HASH = "479c33e50ae2c9a1f46a3f385b2e701111ae035f5c692de65b1e35a2b0ce1132"
if hashlib.sha256(POLICY.encode()).hexdigest() != POLICY_HASH:
    raise ValueError("Policy snapshot changed. Review rule implementation before enabling it.")


def money(c):
    whole, cents = divmod(abs(c), 100)
    return ("-" if c < 0 else "") + f"${whole:,}" + (f".{cents:02}" if cents else "")


def read_cases():
    with (BASE / "cases.csv").open(encoding="utf-8-sig") as source:
        rows = list(csv.DictReader(source))
    for r in rows:
        r.update(cents=int(r["cents"]), hour=int(r["hour"]))
        if (
            not 0 <= r["hour"] <= 8760
            or not 0 <= r["cents"] <= 1_000_000_000
            or not re.fullmatch(r"PO-\d{4}", r["id"])
            or not all(
                re.fullmatch(r"[a-zA-Z0-9 -]{0,60}", r[k]) for k in ("project", "vendor", "invoice")
            )
        ):
            raise ValueError("Invalid fictional demo record")
    if len({r["id"] for r in rows}) != len(rows) or any(
        a["hour"] >= b["hour"] for a, b in zip(rows, rows[1:])
    ):
        raise ValueError("Use unique IDs and increasing hours")
    return rows


def fact(r, vendor):
    return (
        f"Approved {r['id']} | {vendor} | {r['project']} | {r['invoice']} | "
        f"{r['cents']} cents | hour {r['hour']} | purchase order commitment."
    )


class Ledger:
    """One temporary ledger for the batch. Replayed from verified receipt checkpoints."""

    def __init__(self, dsn=None):
        if dsn:
            import psycopg

            self.db = psycopg.connect(dsn, autocommit=True)
            self.engine = "PostgreSQL"
        else:
            self.db = sqlite3.connect(":memory:", isolation_level=None)
            self.engine = "SQLite"
        self.run(
            "CREATE TEMP TABLE ledger(id TEXT PRIMARY KEY, fingerprint TEXT, vendor TEXT, project TEXT, invoice TEXT, cents BIGINT, t INT, result TEXT, fact TEXT)"
        )
        self.run(
            "CREATE UNIQUE INDEX once_per_supplier ON ledger(vendor,invoice) WHERE result='Approved'"
        )

    def run(self, query, args=()):
        return self.db.execute(
            query.replace("?", "%s") if self.engine == "PostgreSQL" else query, args
        )

    def commit(self, d):
        r = d["raw"]
        fp = hashlib.sha256(
            json.dumps(
                [r, d["vendor"], d["rule"], d["prior"], d["total"], d["title"]], sort_keys=True
            ).encode()
        ).hexdigest()
        old = self.run("SELECT fingerprint,result FROM ledger WHERE id=?", (r["id"],)).fetchone()
        if old:
            if old != (fp, d["status"]):
                raise ValueError("Conflicting request or status")
            return False
        if self.run("SELECT 1 FROM ledger WHERE t>=?", (r["hour"],)).fetchone():
            raise ValueError("The demo ledger requires increasing, distinct hours")
        if d["status"] == "Approved":
            v = d["vendor"]
            past, matched, dup = self.lookup(v, r)
            if (
                v not in APPROVED
                or not r["project"].strip()
                or not r["invoice"].strip()
                or type(r["cents"]) is not int
                or r["cents"] <= 0
                or d["rule"] != "P7.3"
                or dup
                or d["prior"] != [m[0] for m in matched]
                or past + r["cents"] != d["total"]
                or d["total"] >= LIMIT
            ):
                raise ValueError("Unsafe or stale approval")
        self.run(
            "INSERT INTO ledger VALUES (?,?,?,?,?,?,?,?,?)",
            (
                r["id"],
                fp,
                d["vendor"],
                r["project"],
                r["invoice"],
                r["cents"],
                r["hour"],
                d["status"],
                fact(r, d["vendor"]),
            ),
        )
        return True

    def lookup(self, v, r):
        window = (
            " FROM ledger WHERE result='Approved' AND vendor=? AND lower(project)=? AND t>? AND t<?"
        )
        args = (v, r["project"].lower(), r["hour"] - 24, r["hour"])
        total = int(self.run("SELECT COALESCE(SUM(cents),0)" + window, args).fetchone()[0])
        matches = self.run("SELECT id,cents,fact" + window + " ORDER BY t", args).fetchall()
        dup = self.run(
            "SELECT id,fact FROM ledger WHERE vendor=? AND invoice=? AND result='Approved' AND t<?",
            (v, r["invoice"], r["hour"]),
        ).fetchone()
        return total, matches, dup


def route(r, ledger, memories, policy=POLICY):
    """Require memory/SQL agreement. No text from a supplier can change a rule."""
    if type(r.get("hour")) is not int or not 0 <= r["hour"] <= 8760:
        raise ValueError("A valid event time is required")
    # Treat absent fields as unknown, never as an approval. Invalid cents cannot be coerced.
    r = {"invoice": "", "project": "", "vendor": "", "cents": 0, **r}
    for name in ("invoice", "project", "vendor"):
        r[name] = " ".join(r[name].split()) if isinstance(r[name], str) else ""
    r["invoice"] = r["invoice"].upper()
    invalid = type(r["cents"]) is not int or not 0 < r["cents"] <= 1_000_000_000
    if invalid:
        r["cents"] = 0
    alias = r["vendor"] == ALIAS and CORRECTION in memories and r["hour"] >= 9
    v = "Ironwood Supply" if alias else r["vendor"]
    past, matches, duplicate = ledger.lookup(v, r)
    prior = [x[0] for x in matches]
    total = r["cents"] + past
    required = {x[2] for x in matches}
    if duplicate:
        required.add(duplicate[1])
    missing = required - set(memories)
    unknown = set(memories) - {CORRECTION}
    # A remembered approval absent from the ledger is a conflict, even if similar.
    conflict = any(
        x.startswith("Approved ")
        and not ledger.run(
            "SELECT id FROM ledger WHERE fact=? AND result='Approved'", (x,)
        ).fetchone()
        for x in unknown
    )
    if (
        not isinstance(policy, str)
        or POLICY.strip() != policy.strip()
        or missing
        or conflict
        or any(x != CORRECTION and not x.startswith("Approved ") for x in memories)
    ):
        result = (
            "Review",
            "Evidence gap",
            "P7.2",
            "The verified policy, ledger and shared evidence must agree. Reconcile before acting.",
        )
    elif v in BLOCKED:
        result = (
            "Rejected",
            "Blocked supplier",
            "P7.1",
            f"{v} is on the fictional supplier block list. Refer this request to procurement.",
        )
    elif duplicate:
        result = (
            "Rejected",
            "Duplicate invoice",
            "P7.1",
            f"{r['invoice']} already appeared on approved {duplicate[0]}. Reconcile that invoice first.",
        )
    elif not r["project"] or not r["invoice"] or r["cents"] <= 0 or v not in APPROVED:
        result = (
            "Review",
            "Missing details",
            "P7.2",
            "Confirm the supplier, project, positive amount and invoice before approval.",
        )
    elif total >= LIMIT:
        result = (
            "Review",
            "Manager required",
            "P7.3",
            f"{money(total)} reaches the {money(LIMIT)} review threshold. A purchase manager must decide.",
        )
    else:
        result = (
            "Approved",
            "Within limit",
            "P7.3",
            f"{money(total)} is below the review threshold. The supplier and invoice checks passed.",
        )
    status, title, rule, why = result
    events = [
        [
            "Intake",
            f"{r['id']} requests {money(r['cents'])} for {r['project'] or 'an unspecified project'} from {r['vendor']}. Invoice {r['invoice']}.",
        ],
        [
            "Supplier check",
            (
                "CR-17 matches IW Industrial to Ironwood Supply."
                if alias
                else (
                    "Supplier blocked."
                    if v in BLOCKED
                    else "Verified supplier."
                    if v in APPROVED
                    else "Supplier unverified."
                )
            )
            + (
                f" Matched {duplicate[0]} on invoice."
                if duplicate
                else " No earlier approved invoice match."
            ),
        ],
        [
            "Shared memory",
            (
                "Earlier approvals in scope: " + ", ".join(prior) + " for " + money(past) + "."
                if prior
                else "No matching approvals in the preceding 24 hours."
            )
            + (" Shared evidence incomplete." if missing or conflict else ""),
        ],
        [
            "Policy check",
            f"{rule} · {next(line[5:] for line in POLICY.splitlines() if line.startswith(rule))}",
        ],
        ["Decision", f"{status}. {why}"],
    ]
    return dict(
        raw=r,
        id=r["id"],
        vendor=v,
        status=status,
        title=title,
        rule=rule,
        why=why,
        prior=prior,
        alias=alias,
        past=past,
        total=total,
        limit=LIMIT,
        events=events,
        date=(START + timedelta(hours=r["hour"])).strftime("%b %d, %H:%M CST"),
    )


def report(d):
    return "\n".join(
        [
            d["id"] + " | " + d["date"] + " | " + d["status"] + " | Fictional exercise",
            *[a + " | " + b for a, b in d["events"]],
            "Policy P7 v3 • Internal training only. No purchase was executed.",
        ]
    )


def ledger_note(d):
    """Record the exact reconciliation as a separate turn, including evidence used."""
    return json.dumps(
        {
            k: d[k]
            for k in ("id", "vendor", "alias", "prior", "past", "total", "limit", "rule", "store")
        },
        sort_keys=True,
    )
