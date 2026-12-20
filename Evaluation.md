# What the results establish

The primary evidence was recorded on December 20, 2026. The [14-case fixture](cases.csv) and the expected status and reason lists in [verify.py](verify.py) are hand-authored software tests. They are neither random samples nor an estimate of field performance.

## Three comparisons

| Comparison | Status correct | Status and reason correct | What it receives |
| --- | ---: | ---: | --- |
| Recorded workflow | 14/14 | 14/14 | Retrieved policy, verified shared memories and ledger |
| Exact ledger history only | 14/14 | 13/14 | Every approved commitment in the same prefix and the fixed rule, without learned aliases |
| Request in isolation | 10/14 | 9/14 | Trusted vendor list and rule, empty history and no correction |

The controls are deterministic offline replays on the recorded requests. Each uses the same trusted policy and supplier registry. The ledger control receives an exact list of earlier commitments as if lookup were perfect. This deliberately strong baseline avoids attributing simple SQL aggregation to semantic retrieval. Neither baseline makes MCP calls. No latency or cost advantage is inferred.

PO-1042, PO-1045, PO-1051 and PO-1054 have different statuses in isolation. Both controls also miss PO-1050’s reason. It still needs review, but CR-17 changes the next action from identifying a supplier to reviewing an $8,000 commitment. The paired live PO-2040 probes go further. A $2,000 request changes from identity review to an eligible $6,800 total with the rule, request and ledger held constant.

## Retrieval and execution

- The primary recording contains 14 policy retrievals and 14 native trace sets, 90 conversations, 91 messages and 63 linked server tool events. All 334 per-decision MCP calls reported success. Setup adds 5 calls, two uncommitted probes add 44 and the recovery reads add 58. Native events and client calls cover different operations and must not be added together.
- Eight required evidence references were recovered out of eight. PO-1042, PO-1045, PO-1051 and PO-1053 require one each. PO-1050 requires a commitment and the alias. PO-1054 requires two commitments. References are deduplicated within each request. Multiple unrelated candidates are expected. The measure does not estimate precision or generalize to a larger datapack.
- The median was 1,159 ms across the 14 primary requests. A clean second batch in a fresh datapack measured 606.5 ms. Both runs had the same 14 report hashes and outcomes. Execution time varies with load. Primary evidence is retained even though the repeat was faster.
- Each case timer spans intake through report and conversation readback. PO-1049 includes the two probes in its elapsed time. Setup, SQL commit, checkpoint persistence, restart and HTML export are excluded. Token counts, dollar costs and time saved were not measured.

## Repeat the checks

Run `python verify.py` and `python verify.py evidence/repeat/traces.json`. Both folders have setup calls, tool schema fingerprints, conversation records, probe evidence and recovery receipts. `python presentation.py` reproduces the primary audit, UI and [per-case comparisons](evidence/metrics.json). No connection is needed for replay.

The 74 Python tests include routing, the MCP contract, deliberate receipt modifications, recovery at every prefix, missing credentials, controlled before and after comparisons, and independent review controls. Use `python -m unittest discover -v`. The tests that simulate operator input or MCP transport are marked in the source. They are separate from the recorded Meko runs.

For browser regression checks, install `playwright==1.62.0` in a separate test environment and install Chromium with `python -m playwright install chromium`. Run `python qa/browser.py`. To also exercise a separate offline output, set `DESK_EXERCISE` to that local HTML file. See [browser results](evidence/browser.txt).

## Comprehension check

An independent AI reviewer saw only the rendered interface and correctly identified PO-1041, the two-hour gap, the $9,400 total, P7.3 and manager review. The memory ID required expanding the handoff details. This is a usability observation from a software agent. No human tester was recruited or timed.

For a future human check, start at the opening question. Ask the reader to explain the outcome and next action, and point to the source record. Stop the timer when they name the earlier order, supplier and project match, time window, combined amount and threshold. Record errors as well as completion time with consent.
