"""Meko Cloud and Meko Local MCP client for the synthetic procurement exercise.

This client never falls back to test data. All writes target the configured datapack.
One case at a time. Each agent owns its conversation within that case.
"""

import asyncio
import base64
import json
import os
import re
import time
import uuid
from contextlib import AsyncExitStack
from hashlib import sha256
from urllib.parse import quote, urlsplit

LOCAL = "http://127.0.0.1:7777/mcp"
CLOUD = "https://mcp.mekodata.ai/mcp"


def _digest(data):
    return sha256(data).hexdigest()


def _decode(reply, tool):
    # Meko can return a tool-level error even when MCP isError is false.
    if reply.isError:
        raise RuntimeError(f"{tool} returned an MCP error. Inspect the Meko call log.")
    payload = reply.structuredContent
    if isinstance(payload, dict) and list(payload) == ["result"]:
        payload = payload["result"]
    if payload is None:
        payload = next((b.text for b in reply.content if b.type == "text"), "")
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            raise RuntimeError(
                f"{tool} did not return JSON. Check the Meko server and tool version."
            ) from None
    if not isinstance(payload, dict):
        raise RuntimeError(f"{tool} response was not an object")
    if payload.get("error") or payload.get("detail") or payload.get("success") is False:
        code = str(payload.get("error", "failed"))
        if not re.fullmatch("[a-zA-Z_]{1,60}", code):
            code = "failed"
        raise RuntimeError(f"{tool}: {code}. Inspect Meko usage, access and tool logs.")
    if isinstance(payload.get("data"), dict) and not payload.get("results"):
        return payload["data"]
    return payload


def _upload_allowed(endpoint, destination):
    src, dst = urlsplit(endpoint), urlsplit(destination)
    if dst.username or dst.password or dst.fragment:
        return False
    if endpoint == CLOUD:
        return (
            dst.scheme == "https"
            and dst.port in (443, None)
            and (dst.hostname or "").endswith(".amazonaws.com")
        )
    return (
        src.scheme == dst.scheme
        and src.hostname == dst.hostname
        and src.port == dst.port
        and dst.path.startswith("/api/v1/knowledge-uploads/")
    )


def _native_turns(data, agent, cid, expected):
    """Cross-check server message IDs and outputs, exporting operational fields only."""
    conversation = data["conversation"]
    if conversation["id"] != cid or conversation["agent_id"] != agent:
        raise RuntimeError("Meko returned a different conversation")
    keys = (
        "id",
        "at",
        "tool",
        "agent_id",
        "ok",
        "error_code",
        "ms",
        "memory_n",
        "kb_n",
        "conversation_n",
        "read_only",
    )
    turns = []
    for turn in conversation["thread"]:
        mid = turn["message_id"]
        if mid not in expected:
            continue
        if turn["output"] != expected[mid]:
            raise RuntimeError("Native and MCP records disagree")
        calls = [{k: c[k] for k in keys if k in c} for c in turn["calls"]]
        turns.append(
            {
                "message_id": mid,
                "started_at": turn["started_at"],
                "calls": calls,
                "memory_ids": turn.get("memory_ids", []),
            }
        )
    if {r["message_id"] for r in turns} != set(expected):
        raise RuntimeError("Native trace is missing a recorded Meko turn")
    return turns


class MekoLive:
    def __init__(self):
        self.url = os.getenv("MEKO_MCP_URL", LOCAL).strip().rstrip("/")
        self.key = os.getenv("MEKO_API_KEY", "").strip()
        self.pack = os.getenv("MEKO_DATAPACK_ID", "").strip()
        self.verify_native = os.getenv("MEKO_VERIFY_TRACE") == "1"
        if self.url != CLOUD and not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/mcp", self.url):
            raise ValueError("Use Meko Cloud or the local loopback MCP endpoint. See MEKO.md.")
        if not self.key or not self.pack:
            raise ValueError("Set MEKO_API_KEY and MEKO_DATAPACK_ID. See MEKO.md.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", self.pack):
            raise ValueError("Invalid datapack identifier")
        if self.verify_native and self.url == CLOUD:
            raise ValueError("MEKO_VERIFY_TRACE requires Meko Local. On Cloud use Observe.")
        self.batch = uuid.uuid4().hex
        self._reset("setup")
        self.setup_calls = []

    def _reset(self, case):
        self.case = str(case)
        self.sessions = {}
        self.calls = []
        self.saved = {}
        self.evidence = []

    async def __aenter__(self):
        import httpx
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        self.stack = AsyncExitStack()
        try:
            client = await self.stack.enter_async_context(
                httpx.AsyncClient(
                    headers={
                        "Authorization": f"Bearer {self.key}",
                        "User-Agent": "OrderFlowDemo/1.0",
                    },
                    timeout=60,
                    follow_redirects=False,
                    trust_env=self.url == CLOUD,
                )
            )
            self.http = client
            read, write, _ = await self.stack.enter_async_context(
                streamable_http_client(self.url, http_client=client)
            )
            self.session = await self.stack.enter_async_context(ClientSession(read, write))
            await asyncio.wait_for(self.session.initialize(), 30)
            page = await self.session.list_tools()
            self.schemas = {t.name: t.inputSchema for t in page.tools}
            while page.nextCursor:
                page = await self.session.list_tools(cursor=page.nextCursor)
                self.schemas.update({t.name: t.inputSchema for t in page.tools})
            required = {
                "conversation_create",
                "conversation_add_message",
                "conversation_get",
                "knowledgebase_search",
                "knowledgebase_upload_document",
                "knowledgebase_document_status",
                "context_search",
                "memory_add",
                "memory_search",
                "artifact_put",
                "artifact_get",
            }
            missing = required.difference(self.schemas)
            if missing:
                raise RuntimeError(f"Meko is missing tools: {sorted(missing)}")
            # Use the actual server contract, not a bundled guess at a tool's arguments.
            from jsonschema.validators import validator_for

            self.validators = {k: validator_for(self.schemas[k])(self.schemas[k]) for k in required}
            return self
        except BaseException:
            await self.stack.aclose()
            raise

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def _call(self, tool, **args):
        # No raw headers, presigned URLs or API keys in the exported receipts.
        args["datapack_id"] = self.pack
        if hasattr(self, "validators") and not self.validators[tool].is_valid(args):
            # Jsonschema errors can contain the complete payload. Do not print them.
            raise ValueError(f"MCP argument schema mismatch for {tool}")
        started = time.perf_counter()
        receipt = {
            "tool": tool,
            "conversation_id": args.get("conversation_id"),
            "agent": args.get("agent_id"),
            "ok": False,
        }
        self.calls.append(receipt)
        try:
            reply = await asyncio.wait_for(self.session.call_tool(tool, arguments=args), 90)
            data = _decode(reply, tool)
            for name in (
                "id",
                "message_id",
                "content_hash",
                "conversation_search_skipped",
                "state",
            ):
                if name in data:
                    receipt[name] = data[name]
            receipt["ok"] = True
            return data
        finally:
            receipt["elapsed_ms"] = round(1000 * (time.perf_counter() - started), 1)

    async def _owner(self, agent):
        agent = str(agent)
        if agent not in self.sessions:
            identity = f"{self.batch}/{self.case}/{agent}"
            created = await self._call(
                "conversation_create",
                agent_id=agent,
                session_id=str(uuid.uuid5(uuid.NAMESPACE_URL, identity)),
                title=f"OrderFlow {self.case} / {agent}",
            )
            cid = created.get("id") or created.get("conversation_id")
            if not cid:
                raise RuntimeError("conversation_create returned no conversation ID")
            self.sessions[agent] = cid
        return {"agent_id": agent, "conversation_id": self.sessions[agent]}

    async def seed(self, policy_text):
        if self.case != "setup":
            raise ValueError("Seed before beginning a case")
        raw = policy_text.encode()
        if not raw:
            raise ValueError("The policy document is empty")
        owner = await self._owner("policy-editor")
        cid = owner["conversation_id"]
        self.policy_hash = _digest(raw)
        filename = f"policy-{self.policy_hash[:12]}.txt"
        ticket = await self._call(
            "knowledgebase_upload_document",
            filename=filename,
            size=len(raw),
            content_hash=self.policy_hash,
            content_head_base64=base64.b64encode(raw[:3072]).decode(),
            conversation_id=cid,
        )
        if not ticket.get("already_uploaded"):
            import httpx

            if not _upload_allowed(self.url, ticket["url"]):
                raise RuntimeError("Unrecognized upload destination. No bytes sent.")
            # A separate client prevents sending the MCP credential to object storage.
            async with httpx.AsyncClient(
                timeout=60, follow_redirects=False, trust_env=self.url == CLOUD
            ) as upload:
                try:
                    sent = await upload.post(
                        ticket["url"],
                        data=ticket.get("fields") or {},
                        files={"file": (filename, raw, "text/plain")},
                    )
                    sent.raise_for_status()
                except httpx.HTTPError:
                    raise RuntimeError(
                        "Policy storage upload failed. Check Meko storage."
                    ) from None
        for _ in range(60):
            status = await self._call(
                "knowledgebase_document_status", conversation_id=cid, document_key=ticket["key"]
            )
            if status.get("state") == "completed":
                await self.turn(
                    "setup", "policy-editor", f"Indexed {filename}, SHA256 {self.policy_hash}"
                )
                return self.policy_hash
            if status.get("state") not in ("awaiting_upload", "indexing"):
                raise RuntimeError("Meko did not index the policy. Check the document status.")
            await asyncio.sleep(2)
        raise TimeoutError("Policy not indexed after 60 polls. Inspect the Meko knowledge base.")

    async def begin(self, case_id):
        if self.case == "setup":
            self.setup_calls = self.calls.copy()
        self._reset(case_id)

    async def recall(self, query):
        owner = await self._owner("policy-reader")
        response = await self._call(
            "context_search", query=query, limit=6, force_source="knowledge_base", **owner
        )
        kb = response.get("results", {}).get("knowledge_base")
        if not isinstance(kb, list) or not kb:
            # Direct search also handles an empty or unavailable context source.
            direct = await self._call("knowledgebase_search", query=query, limit=6, **owner)
            kb = direct.get("results")
        if not isinstance(kb, list) or not kb or not all(h.get("chunk_text") for h in kb):
            raise RuntimeError(
                "No verified policy retrieval. Review indexing and the search query."
            )
        reader = await self._owner("history-reader")
        result = await self._call("memory_search", query=query, limit=10, **reader)
        hits = result.get("results")
        if not isinstance(hits, list) or not all(h.get("memory") for h in hits):
            raise RuntimeError("Unexpected Meko memory_search response")
        data = {
            "knowledge_base": kb,
            "memory": [
                {k: h[k] for k in ("id", "agent_id", "memory", "score") if k in h} for h in hits
            ],
        }
        self.evidence.append({"query": query, **data})
        await self.turn(
            self.case,
            "policy-reader",
            "Retrieved policy for " + query + " | " + json.dumps(kb, ensure_ascii=False)[:4000],
        )
        await self.turn(
            self.case,
            "history-reader",
            "Memory matches for "
            + query
            + " | "
            + json.dumps(data["memory"], ensure_ascii=False)[:4000],
        )
        passages = [h["chunk_text"] for h in kb]
        memories = [h["memory"] for h in hits]
        return "\n".join(passages + memories)

    async def remember(self, text):
        owner = await self._owner("reviewer")
        data = await self._call("memory_add", text=text, **owner)
        ids = [item["id"] for item in data["results"] if item.get("id")]
        if not ids:
            raise RuntimeError("Memory has no Meko receipt")
        await self.turn(self.case, "reviewer", f"Saved {', '.join(ids)} | {text}")
        return ids

    async def turn(self, case_id, agent, summary):
        if str(case_id) != self.case:
            raise ValueError("Call begin(case_id) before recording this turn")
        owner = await self._owner(agent)
        request = f"Record {agent} evidence for {self.case}"
        output = str(summary)
        seed = _digest((owner["conversation_id"] + output).encode())
        data = await self._call(
            "conversation_add_message", **owner, input=request, output=output, seed=seed
        )
        message_id = data.get("message_id")
        if not message_id:
            raise RuntimeError("Turn has no Meko message ID")
        self.saved.setdefault(agent, {})[message_id] = output
        return message_id

    async def finish(self, case_id, report):
        if str(case_id) != self.case:
            raise ValueError("Cannot close a different case")
        raw = report.encode()
        if not 0 < len(raw) < 1_000_000:
            raise ValueError("Audit report must be nonempty and below 1 MB for inline verification")
        name = re.sub(r"[^a-zA-Z0-9_-]", "_", self.case)
        owner = await self._owner("auditor")
        saved = await self._call(
            "artifact_put",
            filename=f"decision-{name}.txt",
            content_base64=base64.b64encode(raw).decode(),
            content_type="text/plain",
            **owner,
        )
        digest = saved.get("content_hash")
        if digest != _digest(raw):
            raise RuntimeError("Uploaded report hash differs from the local report")
        received = await self._call("artifact_get", content_hash=digest, **owner)
        if base64.b64decode(received.get("content_base64", "")) != raw:
            raise RuntimeError("Audit artifact could not be verified")
        await self.turn(case_id, "auditor", f"Verified audit report SHA256 {digest}")
        history = {}
        for agent, expected in self.saved.items():
            for attempt in range(4):
                readback = await self._call(
                    "conversation_get", include_messages=True, limit=50, **await self._owner(agent)
                )
                messages = readback.get("messages") or []
                seen = {m.get("message_id") or m.get("id"): m.get("output") for m in messages}
                if all(seen.get(mid) == output for mid, output in expected.items()):
                    history[agent] = [
                        {
                            key: m[key]
                            for key in (
                                "message_id",
                                "id",
                                "conversation_id",
                                "input",
                                "output",
                                "created_at",
                            )
                            if key in m
                        }
                        for m in messages
                    ]
                    break
                if attempt < 3:
                    await asyncio.sleep(1)
            else:
                raise RuntimeError(f"Conversation read-back failed for {agent}")
        native = {}
        if self.verify_native:
            prefix = f"{self.url[:-4]}/api/v1/datapacks/{quote(self.pack, safe='')}/conversations"
            for agent, expected in self.saved.items():
                cid = self.sessions[agent]
                response = await self.http.get(f"{prefix}/{quote(cid, safe='')}")
                response.raise_for_status()
                native[agent] = _native_turns(response.json()["data"], agent, cid, expected)
        return {
            "case_id": self.case,
            "conversation_ids": dict(self.sessions),
            "turns": history,
            "evidence": self.evidence,
            "calls": self.calls,
            "native_traces": native,
            "artifact_hash": digest,
            "policy_hash": getattr(self, "policy_hash", None),
        }

    async def reread(self, rows):
        """Check remote turn outputs again on a fresh MCP connection before resuming."""
        for row in rows:
            trace = row["trace"]
            for agent, turns in trace["turns"].items():
                data = await self._call(
                    "conversation_get",
                    agent_id=agent,
                    conversation_id=trace["conversation_ids"][agent],
                    limit=50,
                    include_messages=True,
                )
                seen = {
                    m.get("message_id") or m.get("id"): m.get("output")
                    for m in data.get("messages") or []
                }
                if any(seen.get(m.get("message_id") or m.get("id")) != m["output"] for m in turns):
                    raise ValueError("Checkpoint is not backed by the connected datapack")
