# VR OrderFlow Decision Desk

## ContextCon · Challenge 07 · Show Your Work

**Would you approve a $4,600 purchase?**

The supplier is cleared, the invoice is new and the manager threshold is $7,500. A different agent approved $4,800 for the same mill retrofit two hours ago. That brings the total to $9,400. A buyer needs to know what counted, why the rule applied and who should decide next.

Decision Desk gives a purchasing manager a readable answer and a trail back to its sources. Meko retrieves the versioned policy and another agent’s commitment. PostgreSQL checks the exact supplier, project, invoice and time window. An auditor saves the report in Meko and reads it back byte for byte. A judge can inspect the original approval, compare projects and change the request to $2,000 without changing history.

A second experiment asks whether one agent’s correction can help another. A first session holds an unknown supplier for review. A simulated reviewer saves an alias in Meko. A new session retrieves it and clears the same $2,000 request at a combined $6,800. Neither probe changes the ledger. The correction establishes identity and cannot waive a spending rule.

Two independent local runs matched all 14 expected outcomes and reasons. After a deliberate stop, a new process checked 58 conversations, rebuilt nine ledger entries and retried them without duplication. The demonstration uses synthetic data, separate Meko conversations under one user, and deterministic monetary checks. No order is executed.

## Two-minute live walkthrough

| Time | Action and explanation |
| --- | --- |
| 0–12 s | Start on the question. “The supplier and invoice pass. Is $4,600 safe under a $7,500 rule?” |
| 12–29 s | Reveal PO-1042. “PO-1041 was approved for $4,800 two hours earlier. Same project, same supplier. The $9,400 total needs manager review.” |
| 29–47 s | Open Meko trace. Show the conversation ID, policy and memory search. Select Recheck report. “The saved response matches the report the auditor read back.” |
| 47–63 s | Open What if? Select $2,000 and then $2,700. “Below the threshold it passes. At the threshold it goes to review.” Return to the original. |
| 63–74 s | Select PO-1043. “North dock is a different project. The mill approval stays out.” |
| 74–96 s | Open Shared learning. Reveal CR-17 and show the second session. “The same request now resolves to Ironwood. No additional ledger entry was created.” |
| 96–113 s | Open Recovery. “A fresh process checked 58 conversations and rebuilt nine decisions. Retrying them inserted zero duplicates.” Export the audit and show its source IDs. |
| 113–120 s | Close the report and return to PO-1042. Ask the audience what triggered review and which prior order proves it. |

## Likely judge questions

**Could SQL do it alone?** SQL correctly classified all 14 statuses with complete ledger history. It gave the wrong reason on PO-1050. In the separate alias experiment the decision itself changed when the reader learned the identity. Meko also supplies the policy, retrieval provenance, shared conversation history and recoverable reports.

**Where is the AI?** Meko uses embedding search and reranking to find candidate evidence. The worker checks exact text, author, memory IDs, policy version and totals before routing. There is no generated purchase approval, model token bill or claim that a larger model is needed.

**Do the agents really share anything?** The reviewer writes a commitment to a single-user synthetic datapack. A history reader retrieves it in another conversation. The trace links that hit to its original reviewer message. This demonstrates sharing across roles and sessions, without claiming multi-user or cross-company access.

**Is CR-17 a human action?** The recording scripts it. A supervised run can require operator confirmation. The trusted alias and allowed supplier registry are intentionally narrow demo inputs.

**Can it handle a missed memory or an outage?** A required approval absent from retrieved evidence causes review. A failed connection aborts the batch. The demonstrated restart covers completed cases. A mid-write failure needs manual reconciliation.

**Are the records immutable?** The scenario tool does not write to them. The verifier compares messages, native events, purchases and digests. The export is unsigned, so an administrator capable of rewriting the whole bundle remains in the trust boundary.

**What has been measured?** On these synthetic cases there were 14 correct routes, eight required matches recovered and zero failed primary case calls. The two runs measured different latencies. Human review time, financial savings and real-world accuracy were not measured.

**What would a pilot require?** An approved supplier master, versioned policy governance, reviewer permissions, durable transactional writes, data retention rules and representative edge cases. Test it in read-only shadow mode against human decisions before operational use.
