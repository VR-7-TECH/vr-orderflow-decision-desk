"""Isolated MCP contract tests. No Meko process, funds or credentials are used."""

import base64
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from meko_live import (
    CLOUD,
    LOCAL,
    MekoLive,
    _decode,
    _digest,
    _native_turns,
    _upload_allowed,
)


def result(data):
    return SimpleNamespace(isError=False, structuredContent={"result": json.dumps(data)})


class StubSession:
    def __init__(self):
        self.cases = {}
        self.memory = []
        self.blob = None
        self.kb = [{"chunk_text": 'Rule "C" threshold is 500', "document_id": "doc"}]

    async def call_tool(self, tool, arguments):
        a = arguments
        assert a["datapack_id"] == "isolated"
        agent, cid = a.get("agent_id"), a.get("conversation_id")
        if tool == "conversation_create":
            self.cases[a["session_id"]] = (agent, [])
            return result({"id": a["session_id"]})
        assert cid in self.cases
        owner, messages = self.cases[cid]
        if agent:
            assert owner == agent
        if tool == "knowledgebase_upload_document":
            return result({"already_uploaded": True, "key": "policy"})
        if tool == "knowledgebase_document_status":
            return result({"state": "completed"})
        if tool == "conversation_add_message":
            messages.append({"message_id": a["seed"], "output": a["output"]})
            return result({"status": "accepted", "message_id": a["seed"]})
        if tool == "conversation_get":
            return result({"messages": messages})
        if tool == "memory_add":
            self.memory.append({"id": "m", "agent_id": agent, "memory": a["text"]})
            return result({"results": self.memory[-1:]})
        if tool == "memory_search":
            return result({"results": self.memory})
        if tool == "context_search":
            return result({"results": {"knowledge_base": self.kb}})
        if tool == "knowledgebase_search":
            return result({"results": self.kb})
        if tool == "artifact_put":
            self.blob = a["content_base64"]
            return result({"content_hash": _digest(base64.b64decode(self.blob))})
        if tool == "artifact_get":
            return result({"content_base64": self.blob})
        raise AssertionError(tool)


class MekoContract(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(
            os.environ,
            {"MEKO_DATAPACK_ID": "isolated", "MEKO_API_KEY": "stub-key", "MEKO_MCP_URL": LOCAL},
            clear=True,
        ):
            self.m = MekoLive()
        self.m.session = StubSession()

    async def test_cross_agent_memory_and_artifact_round_trip(self):
        m = self.m
        await m.seed('Rule "C" threshold is 500')
        await m.begin("A")
        self.assertNotIn("FACT", await m.recall("Rule C"))
        fact = 'FACT {"vendor":"Y"} END'
        await m.remember(fact)
        first = await m.finish("A", "Flag Y")
        await m.begin("B")
        evidence = await m.recall("Rule C and Y")
        self.assertIn('Rule "C"', evidence)
        self.assertIn(fact, evidence)
        await m.turn("B", "buyer", "Check Y again")
        second = await m.finish("B", "Hold")
        self.assertEqual(second["artifact_hash"], _digest(b"Hold"))
        self.assertEqual(second["turns"]["buyer"][0]["output"], "Check Y again")
        self.assertTrue(all(c["ok"] for c in second["calls"]))
        self.assertEqual(second["evidence"][0]["memory"][0]["agent_id"], "reviewer")
        self.assertNotEqual(
            first["conversation_ids"]["reviewer"], second["conversation_ids"]["history-reader"]
        )
        self.assertNotIn("stub-key", json.dumps(second))

    async def test_missing_policy_never_becomes_approval(self):
        await self.m.begin("X")
        self.m.session.kb = []
        with self.assertRaisesRegex(RuntimeError, "policy"):
            await self.m.recall("check")

    async def test_turn_cannot_cross_orders(self):
        await self.m.begin("A")
        with self.assertRaises(ValueError):
            await self.m.turn("B", "buyer", "bad")

    async def test_artifact_tampering(self):
        await self.m.begin("A")
        original = self.m.session.call_tool

        async def changed(tool, arguments):
            if tool == "artifact_get":
                return result({"content_base64": "eA=="})
            return await original(tool, arguments)

        self.m.session.call_tool = changed
        with self.assertRaisesRegex(RuntimeError, "verified"):
            await self.m.finish("A", "approved")

    def test_in_band_errors_are_not_empty_searches(self):
        with self.assertRaisesRegex(RuntimeError, "access_denied"):
            _decode(result({"error": "access_denied", "detail": "Not permitted"}), "memory_search")
        with self.assertRaises(RuntimeError):
            _decode(SimpleNamespace(isError=True), "memory_add")

    def test_upload_recipient(self):
        self.assertTrue(
            _upload_allowed(LOCAL, "http://127.0.0.1:7777/api/v1/knowledge-uploads/abc")
        )
        self.assertTrue(_upload_allowed(CLOUD, "https://bucket.s3.amazonaws.com/"))
        self.assertFalse(_upload_allowed(CLOUD, "http://127.0.0.1:7777/"))
        self.assertFalse(_upload_allowed(LOCAL, "http://127.0.0.1:7777/other"))
        self.assertFalse(_upload_allowed(CLOUD, "https://bucket.s3.amazonaws.com.example.org/"))

    def test_native_trace_redaction_and_verification(self):
        turn = {
            "message_id": "m1",
            "output": "Synthetic receipt",
            "started_at": "2026",
            "calls": [{"tool": "context_search", "steps": ["omit"]}],
            "plan": ["omit"],
            "metadata": "omit",
        }
        data = {"conversation": {"agent_id": "agent", "id": "cid", "thread": [turn]}}
        summary = _native_turns(data, "agent", "cid", {"m1": turn["output"]})
        self.assertEqual(summary[0]["calls"][0]["tool"], "context_search")
        self.assertNotIn("omit", json.dumps(summary))
        with self.assertRaises(RuntimeError):
            _native_turns(data, "agent", "cid", {"m1": "Changed"})
        with self.assertRaises(RuntimeError):
            _native_turns(data, "agent", "cid", {"missing": "Synthetic receipt"})


if __name__ == "__main__":
    unittest.main()
