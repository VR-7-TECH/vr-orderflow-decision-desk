# Run with Meko Local

The recorded page needs only a browser. For Windows, download `evidence/Decision-Desk.html` and open it in Edge or Chrome. Python 3.12 on Windows can also run the standard-library replay commands in the [README](README.md). Native Meko Local does not support Windows. Use a supported Linux machine for the connected workflow below.

## Connected reproduction on Linux x86-64

Use a dedicated, unlinked Meko Local installation and a non-root account. Follow the [official installation guide](https://github.com/yugabyte/meko#install). The recorded version, local transport changes and model versions appear in [RunNotes](evidence/RunNotes.md). Install on a clean test machine, allow the model downloads to finish and wait for both the context engine and reranker to be ready. For a private run, disable usage reporting before starting the server and keep outbound connections disabled after provisioning. The settings below belong on the server process as well as the client. An already running server will not pick up a new shell environment.

```sh
export ORT_DISABLE_TELEMETRY=1 MEKO_CALL_HOME=false
export DO_NOT_TRACK=1 HF_HUB_DISABLE_TELEMETRY=1
meko start
meko status
```

In the repository root, prepare the Python environment. This lock includes the test-only `pgserver` package. It supplies the PostgreSQL 16.2 executables for the local reproduction.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-linux-py312.lock
python -m pip check
bash pg-test.sh python -m unittest discover -v
```

Create a **fresh, synthetic-only datapack** in the same shell. The server must be unlinked from Meko Cloud. The token is read directly into the process environment. Never print it, commit it, place it in the browser or record this shell with command tracing enabled.

```sh
export MEKO_MCP_URL="http://127.0.0.1:7777/mcp"
export MEKO_API_KEY="$(meko token)"
export MEKO_DATAPACK_ID="$(meko-cli create_datapack --json "DecisionDesk-$(date +%s)" | python -c 'import json,sys; print(json.load(sys.stdin)["datapack_id"])')"
export MEKO_VERIFY_TRACE=1
bash pg-test.sh bash reproduce.sh local-live
unset MEKO_API_KEY MEKO_DATAPACK_ID
```

Open `local-live/Decision-Desk.html`. The first worker intentionally exits after PO-1049. The second checks the same datapack and a saved checkpoint, starts a new temporary ledger and finishes the batch. A normal run reports 14 decisions, two independent probes, and a single recovery with zero duplicate inserts. IDs and latency will vary. The test helper binds PostgreSQL to loopback, uses a temporary password file, and removes its own temporary database on exit. It leaves the Meko datapack in place for inspection.

To use an existing dedicated PostgreSQL test database, obtain `DECISION_DSN` from a secret manager and run `bash reproduce.sh local-live` without the temporary PostgreSQL helper. Only temporary table access is needed. Without a DSN or helper, the ledger uses SQLite and is labelled accordingly.

## Supervised correction

On a different fresh datapack, use `bash pg-test.sh python run.py --live --supervised --output local-supervised`. The worker asks an operator to confirm the fictional vendor file CR-17. Withholding confirmation stops the workflow without adding the correction. The release recording uses the simulated reviewer for reproducibility. The review prompt is a demonstration, with no real-world identity verification.

## Operational notes

- **Missing key or datapack** stops before any live batch starts. A live run never falls back to the exercise. Verify the local port, server status and user permissions.
- **Unrecognized schema or unavailable model** stops processing. The adapter enumerates the server’s tools and checks outgoing arguments against 11 required schemas. Compare with the recorded release and wait for model readiness.
- **Evidence gap** creates a review hold when an actual return disagrees with the policy, prior reviewer receipt or SQL. A transport failure aborts the workflow. Resolve the source of uncertainty before proceeding. No purchase is sent.
- **Existing output directory** requires a fresh name. Resume a known complete checkpoint with `python run.py --live --resume --output local-live` using the original datapack and ledger type. A remaining `.in-progress` marker indicates uncertain remote writes. Inspect that pack and use a new one for a fresh demo.
- **Cloud** is not needed. The adapter contains an optional untested official cloud endpoint. It may consume quotas, transmit the synthetic data and return different fields. The full native trace check is specific to Meko Local. Do not use Cloud for the documented reproduction.
- **Inspection** uses `meko ui` on the original active service or saved receipts on any machine. The packaged evidence has no remote sign-in dependency. No private portal URL is shared.

See the official [MCP reference](https://docs.mekodata.ai/reference/mcp-server/), [trace and resume guide](https://docs.mekodata.ai/build-agentic-apps/trace-and-resume/) and [local source](https://github.com/yugabyte/meko).
