# VR OrderFlow Decision Desk

[**Try the interactive demo**](https://vr-orderflow-decision-desk.chakraharivenkateshw.chatgpt.site/) · [**Watch the 1 min 49 sec walkthrough**](https://vr-orderflow-decision-desk.chakraharivenkateshw.chatgpt.site/watch/) · [**Read the audit**](evidence/audit.txt)

**Would you approve a $4,600 purchase?** Ironwood Supply is cleared. Its invoice is new. The manager threshold is $7,500.

[Open the casebook](evidence/Decision-Desk.html) after downloading the repository, or [watch the narrated demo](demo/Decision-Desk-Demo.mp4). The HTML works as a local file. GitHub’s code viewer shows the source. All suppliers, requests and rules are fictional. No order or payment is executed.

## Take the two-minute tour

1. Choose **Reveal the decision**. A different agent recorded $4,800 for the same mill retrofit two hours earlier. Rule P7.3 combines the amounts to $9,400. A manager must review the request. The two purchases could both be legitimate.
2. Open **Meko trace**. Follow the reviewer’s memory ID back to PO-1041. Expand the retrieved policy and select **Recheck report** to compare the decision text with the saved artifact digest.
3. In **What if?**, try $2,000, then $2,700. The first total passes at $6,800. Exactly $7,500 needs review. Remove the memory hit and the desk holds for reconciliation. The original never changes.
4. Select **PO-1043**. North dock stays separate. **PO-1052** shows why an approval exactly 24 hours old no longer counts.
5. Open **Shared learning**. Reveal the simulated correction and show the next session. **Recovery** shows what survived an interruption. Export the [audit report](evidence/audit.txt) and the [14 primary traces](evidence/traces.json). The two uncommitted probes and the restart log are in [study.json](evidence/study.json).

## What makes the memory useful?

A ledger can tally approved orders, but a new agent sees an unfamiliar name, IW Industrial. Two Meko conversations check the **same** $2,000 request against the **same** eight-case ledger. The first cannot verify the supplier. A simulated reviewer records CR-17 in Meko. A fresh history reader retrieves that correction, links Ironwood Supply’s $4,800 and finds a $6,800 total. Neither probe creates a commitment. With a $3,200 request in PO-1050 the same correction reveals an $8,000 total that still needs a manager.

Meko Local supplies neural retrieval, policy knowledge, shared memories, conversation histories, report artifacts and native tool traces. A separate PostgreSQL ledger checks exact matches and integer cents. Each role is a bounded Python workflow with its own Meko conversation. All roles use one authorized identity in a dedicated datapack. No generative model decides who gets to spend money.

## Reproduce locally

Use Python 3.12. On Windows, use `py -3.12` in place of `python`. These commands use only the standard library and work without Meko credentials.

```sh
python -m unittest discover -v
python verify.py
python presentation.py
python run.py --output local-exercise
```

- **Recorded** means replay of the supplied live Meko Local and PostgreSQL evidence. The verifier checks the entire chain without a network connection. The presentation command regenerates the HTML, metrics and audit text from that recording.
- **Offline exercise** uses an in-memory list and SQLite by default. No Meko evidence is manufactured. Its output goes in a new directory. Never point a test at the evidence folder.
- **Live** uses an actual MCP connection. See [MEKO.md](MEKO.md) for Linux installation, privacy settings, a fresh datapack and troubleshooting. In a configured Linux environment, run `bash pg-test.sh bash reproduce.sh local-live`. This starts temporary PostgreSQL and uses two sequential Python processes against the same Meko service. The resulting HTML is a recording of that new run. Credentials are required only for this path.

On an ordinary browser the file downloads and local calculations work offline. If a preview blocks scripts, open the downloaded HTML in Chrome or Edge. Use the order ID as a URL fragment, for example `#PO-1042`. Hash comparison requires Web Crypto. The Python verifier remains available when a browser disables it.

## Results on the supplied cases

| Evidence available | Correct status | Correct status and reason |
| --- | ---: | ---: |
| Meko plus the ledger | 14/14 | 14/14 |
| All earlier approved ledger facts, no alias correction | 14/14 | 13/14 |
| Request alone with the same policy | 10/14 | 9/14 |

The ledger-only comparison got every status right. PO-1050 exposes the difference in reasoning. Without the correction it requested identity verification. With the correction it requested a manager because of spend. See the [evaluation design](Evaluation.md) and [per-case outputs](evidence/metrics.json). These authored examples establish behavior on the fixture only.

## Inspect the implementation

- [Architecture and data flow](Architecture.md) explains who can supply evidence, how the ledger checks it and what happens on a restart.
- [Inputs](cases.csv), [policy](policy.txt), [routing](core.py), [orchestration](run.py), [MCP adapter](meko_live.py) and [verification](verify.py) reproduce the workflow.
- [Recorded environment](evidence/RunNotes.md), [verification](evidence/verification.txt), [browser checks](qa/browser.py), [captions](demo/Captions.srt) and [narration credits](demo/credits.txt) document the demonstration.
- The small [presentation builder](presentation.py) embeds only the reviewed synthetic dataset. The [HTML template](desk.html) needs a data packet. Open the file inside `evidence` to interact.

## Scope and attribution

This is a stand-alone ContextCon Challenge 07 entry developed from an earlier Decision Desk prototype. It contains no private OrderFlow business implementation or customer data. AI assistance was used for programming, documentation, design, testing and synthetic narration. CR-17 is scripted in the recorded batch. An operator can instead confirm the fictional correction with `--supervised` in a fresh run.

The prototype is single-tenant, sequential and constrained to one policy version and a small approved supplier registry. It uses whole-hour event times. Uncertain mid-write states require inspection. Saved records are unsigned. No production authorization, payment integration, real-world accuracy, user study, legal compliance or savings claims are made.

The self-contained page in `docs/index.html` is a copy for static hosting. To regenerate a release, run `python presentation.py`, copy the rebuilt HTML to `docs/index.html`, then run `python qa/check_release.py`. That script checks both recordings and scans the release for selected credential patterns. In a Git checkout it also scans reachable blobs and commit metadata.
