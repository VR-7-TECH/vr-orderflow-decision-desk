# Recording provenance

The included primary and repeat recordings are independent, synthetic, full-stack runs on December 20, 2026. Both used Python 3.12.16, Meko Local and a separate temporary PostgreSQL 16.2 ledger. The second used a fresh copy of the code, a fresh virtual environment from the Linux lock, fresh PostgreSQL and a new Meko datapack.

## Isolation and compatibility

The test host blocked Unix domain sockets. To keep the official storage, search and ranking behavior, we rebuilt Yugabyte Meko release `meko-v1.20261215.0` (073f3bb) with Go 1.26.12 and the `sqlite_fts5,sqlite_vec` tags. The test version identifies as `1.20261215.0-localtest`. The accompanying [patch](loopback.diff) changes internal store and embedding service transport to local TCP and preserves startup marker files. Per-run authentication remained enabled. Unauthenticated probes of both internal listeners returned 401. The application used the ordinary Meko endpoint at `http://127.0.0.1:7777/mcp`.

An exploratory launch was stopped after the inference runtime attempted telemetry. It did not supply the packaged results. For both complete recordings the entire stack ran inside a private Linux network namespace with loopback only, no external routes, preloaded models, reporting disabled and runtime telemetry opt-out. Every recording used a dedicated empty datapack. The demo does not include tokens, service directories, private database files, user information, model weights or any live customer data.

## Components

- [Upstream archive](https://github.com/yugabyte/meko/releases/tag/meko-v1.20261215.0) for Linux x64. SHA-256 `fbc0fabc6de2c15aef7924df9595a8d022907346328f4a7d838c8152f9c02a84`.
- [Go tools](https://go.dev/dl/) for Linux AMD64. SHA-256 `625e6b3f7170876645a980a9c5813c1bba8b3182ba2d06f002b8dcbb599b9f1f`.
- Meko’s native local storage uses SQLite with vector search. The purchasing ledger uses PostgreSQL. Neither a managed Postgres service nor a distributed YugabyteDB cluster was used.
- Embeddings use `Xenova/all-MiniLM-L6-v2`, 384 dimensions, q8. The reranker uses `Xenova/ms-marco-MiniLM-L-6-v2`, q8. MCP protocol negotiation used 2025-11-25. The service enumerated 40 tools.
- The app validated arguments against the live schemas. `schemas.json` contains SHA-256 fingerprints of the 11 selected tool definitions. These establish which versions the client observed. They do not include the definitions themselves.

The stock Linux installation is recommended on hosts with Unix domain sockets. Stock binary compatibility and Windows live operation were not tested. The [Apache 2.0 license](Meko-APACHE-2.0.txt) accompanies the upstream patch. No upstream executable is distributed.
