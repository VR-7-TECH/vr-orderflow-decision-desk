# Architecture and evidence

## From request to audit

A sequential Python worker orchestrates distinct Meko conversations. The roles share one user identity, one isolated synthetic datapack and one temporary SQL connection. Meko Local stores context in its own embedded database. The PostgreSQL ledger belongs to the application. Its reconciliation is written back to Meko in a separate ledger turn. The demo makes no claim to run AMP or a YugabyteDB cluster.

| Stage | Reads and writes | Check before proceeding |
| --- | --- | --- |
| Policy editor | Uploads `policy.txt`, polls indexing and records its digest | Local policy file must match the pinned version. |
| Intake | Saves one structured request per case | Known ID format, event ordering and bounded values. |
| Policy reader | Uses `context_search` restricted to knowledge and, when empty, `knowledgebase_search` | Compare the entire retrieved text with the approved snapshot. |
| History reader | Uses `memory_search` with a ten-result limit | Verify reviewer origin and ID against this batch’s write receipts. |
| Ledger | Matches approved facts in SQL, checks for duplicate invoices and records an exact summary turn | A missing in-scope fact, unknown record or altered value blocks approval. |
| Decision | Applies the router in `core.py` and logs a concise reason | Explicit priority for unreliable evidence, blocked vendors, duplicates, incomplete input and the spend rule. |
| Reviewer | Writes an approved commitment or the scripted alias CR-17 with `memory_add` | Save the returned memory ID and literal text in the reviewer turn. |
| Auditor | Stores and fetches each report with `artifact_put` and `artifact_get` | Compare bytes and SHA-256, read the messages back and verify native Meko Local events. |

The semantic search retrieves candidates. SQL restricts spend to earlier approvals for the same verified supplier and project. The time window is open at both ends, with one distinct hour per case. An approval exactly 24 hours earlier drops out. Invoice uniqueness applies to the supplier across projects and across the entire stored history. An amount equal to 750,000 cents requires manager review. Missing supplier identity cannot be cleared by a high similarity score.

The static site uses the recorded receipts. Each page render has the original decision, the rule and its source. The scenario view only reads the selected case. The print view always uses the original. The browser can recompute a report digest, while `verify.py` checks the broader set of invariants. The downloadable trace JSON contains the 14 primary records. Probe and recovery evidence travel separately in `study.json`.

## Reconstruct PO-1042

1. In `evidence/traces.json`, locate PO-1041’s reviewer output. The reviewer wrote the commitment with memory ID `cfa438e8-92f7-4e4b-be8d-f5fcdcfd1d2c`.
2. Follow that ID in PO-1042’s history-reader message. Its Meko Local `memory_search` event is 38. The policy reader used `context_search` event 36. They are separate conversations.
3. The ledger turn names PO-1041, 480000 earlier cents and 940000 total cents. The decision conversation is `a40cdc6059f85e548d61a1a4122889dd`. The status is review.
4. The auditor wrote and retrieved the report in native events 46 and 47. Verify it with the saved artifact digest. Later independent runs have new IDs.

## Correction and recovery boundaries

Immediately before PO-1049, a separate PO-2040 probe is held for an unresolved alias. A reviewer then records CR-17 during the PO-1049 intake. A new probe session uses that memory, still before the PO-1049 ledger commit. The two probes cannot write commitment memories and never enter the ledger. The correction is narrowly defined in code for this fictional case. It cannot change the amount, threshold or supplier eligibility.

After each completed case the worker replaces a local checkpoint and clears the in-progress marker. The release reproduction deliberately exits with code 75 after nine completed cases. A new process checks those receipts and re-fetches their conversation outputs from the same datapack, reconstructs decisions from intake and retrieval evidence, then retries the writes. It never blindly reissues a Meko memory write. A changed request or outcome cannot reuse an ID. If a process dies mid-case, the marker blocks automatic resume. Review the synthetic datapack manually. Do not infer exactly-once delivery across remote services.

## Boundaries of trust

This is an unsigned local export with cross-checks, not an independently timestamped archive. A privileged party could rewrite the whole bundle. The test harness expects a single writer, fixed policy and a fresh datapack. It does not supply a multi-tenant permission system, durable database replication, a background outbox, real vendor master data or production approvals. Meko's exact installed version and networking adaptations appear in [RunNotes](evidence/RunNotes.md).
