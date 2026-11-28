import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import main as m
from app.opencode_runtime import OpenCodeError, OpenCodeRuntime, OpenCodeSettings, parse_action


class FakeOpenCode:
    """Contract fixture only. Live integration uses scripts/smoke_opencode.py."""
    def __init__(self):
        self.requests = []
        self.sessions = {}
        self.failure = None
        self.version = "2.2.6"
        self.steps = 1
        self.allow_tools = False
        self.permission = "deny"
        self.started = asyncio.Event()
        self.cancelled = False
        self.block = False
        self.action = None
        self.reject_first_chain = False
        self.archive_failure = False

    async def handle(self, request):
        self.requests.append(request)
        path = request.url.path
        if self.failure:
            return httpx.Response(self.failure, json={"message": "upstream-private-value"})
        if path == "/api/info":
            return httpx.Response(200, json={"version": self.version})
        if path == "/openapi.json":
            return httpx.Response(200, json={"paths": {"/api/session/{sessionID}/generate": {"post": {}}}})
        if path == "/api/agent":
            rules = [{"action": "*", "resource": "*", "effect": "deny"}]
            if self.allow_tools:
                rules.append({"action": "shell", "resource": "*", "effect": "allow"})
            return httpx.Response(200, json={"data": [{"id": "evidence-decision", "steps": self.steps, "permissions": rules}]})
        if path == "/api/session" and request.method == "POST":
            payload = json.loads(request.content)
            sid = "ses_test" + str(len(self.sessions))
            self.sessions[sid] = payload
            return httpx.Response(200, json={"data": {"id": sid}})
        sid = path.split("/")[3]
        if path.endswith("/permission"):
            return httpx.Response(200, json={"data": {"effect": self.permission}})
        if path.endswith("/generate"):
            self.started.set()
            if self.block:
                try:
                    await asyncio.Event().wait()
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            if self.action is not None:
                text = self.action
            else:
                task_id = self.sessions[sid]["metadata"]["evidence_task_id"]
                action = await m.DemoStepRuntime().next_action(m.store.task(task_id), m.store.workspace(task_id), m.ToolRegistry())
                if action['name'] == 'create_causal_chain' and self.reject_first_chain:
                    self.reject_first_chain = False
                    action['arguments']['nodes'][0]['time_field'] = 'retry_spike_at'
                text = json.dumps(action)
            return httpx.Response(200, json={"data": {"text": text}})
        if request.method == "PATCH":
            if self.archive_failure:
                return httpx.Response(500)
            return httpx.Response(204)
        raise AssertionError(f"Unexpected OpenCode operation: {request.method} {path}")


class ActionValidationTests(unittest.TestCase):
    def test_valid_action_and_single_fence(self):
        text = '{"name":"query_metrics","arguments":{},"reason":"确认故障"}'
        self.assertEqual(parse_action(text, m.ToolRegistry())["name"], "query_metrics")
        self.assertEqual(parse_action("```json\n" + text + "\n```", m.ToolRegistry())["arguments"], {})

    def test_unknown_tool_malformed_envelope_and_invalid_arguments(self):
        invalid = [
            "no JSON", '[]',
            '{"name":"shell","arguments":{"command":"pwd"},"reason":"investigate"}',
            '{"name":"query_metrics","arguments":{"extra":true},"reason":"metrics"}',
            '{"name":"query_metrics","arguments":{},"reason":"metrics","actions":[]}',
            '{"name":"create_claim","arguments":{"title":"root"},"reason":"claim"}',
            '{"name":"query_metrics","arguments":"{}","reason":"metrics"}',
        ]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(OpenCodeError):
                parse_action(value, m.ToolRegistry())

    def test_causal_chain_refs_and_required_fields_are_validated(self):
        action = {"name": "create_causal_chain", "reason": "链", "arguments": {
            "claim_id": "claim-1", "title": "A → B", "nodes": [{"key": "a", "title": "A"}, {"key": "b", "title": "B"}],
            "edges": [{"source_key": "a", "target_key": "b", "mechanism": "机制"}]}}
        self.assertEqual(parse_action(json.dumps(action), m.ToolRegistry())["name"], "create_causal_chain")
        action["arguments"]["edges"][0].pop("mechanism")
        with self.assertRaises(OpenCodeError):
            parse_action(json.dumps(action), m.ToolRegistry())

    def test_settings_hide_credentials_and_reject_credential_urls(self):
        settings = OpenCodeSettings("http://127.0.0.1:4097", "/workspace", password="private-value")
        self.assertNotIn("private-value", repr(settings))
        for url in ("file:///tmp", "http://user:password@localhost", "http://localhost/?password=x"):
            with self.assertRaises(OpenCodeError):
                OpenCodeSettings(url, "/workspace").validate()


class OpenCodeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fake = FakeOpenCode()
        settings = OpenCodeSettings("http://opencode.test", "/workspace", password="local-test-only", model="test/model#low")
        factory = lambda *args, **kwargs: OpenCodeRuntime(*args, **kwargs, transport=httpx.MockTransport(self.fake.handle))
        self.patches = [patch.object(m, "DATABASE_PATH", Path(self.temp.name) / "db.sqlite"),
                        patch.object(m, "OPENCODE_CONFIGURED", True), patch.object(m, "opencode_settings", return_value=settings),
                        patch.object(m, "OpenCodeRuntime", factory)]
        for p in self.patches:
            p.start()
        self.client = TestClient(m.app).__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def create(self):
        return self.client.post("/api/tasks", json={"title": "OpenCode contract", "question": "调查订单服务延迟", "mode": "opencode"})

    def test_opencode_mode_runs_platform_loop_and_gate(self):
        response = self.create()
        self.assertEqual(response.status_code, 200, response.text)
        task_id = response.json()["id"]
        self.client.post(f"/api/tasks/{task_id}/run")
        ws = self.client.get(f"/api/tasks/{task_id}").json()
        self.assertEqual(ws["task"]["status"], "COMPLETED", ws["task"])
        self.assertEqual(ws["task"]["mode"], "opencode")
        self.assertEqual(len(ws["evidence"]), 4)
        self.assertTrue(all(e["status"] == "SUPPORTED" for e in ws["causal"]["edges"]))
        self.assertEqual(len(ws["runtime_sessions"]), 1)
        session = ws["runtime_sessions"][0]
        self.assertEqual(session["status"], "CLOSED")
        self.assertTrue(session["closed_at"])
        self.assertNotIn("local-test-only", json.dumps(ws))
        body = self.fake.sessions[session["session_id"]]
        self.assertEqual(body["permissions"], [{"action": "*", "resource": "*", "effect": "deny"}])
        self.assertEqual(body["model"], {"providerID": "test", "id": "model", "variant": "low"})
        self.assertTrue(any(r.url.path.endswith('/generate') for r in self.fake.requests))
        self.assertFalse(any(r.url.path.endswith('/prompt') for r in self.fake.requests))
        self.assertTrue(any(e["event_type"] == "OPENCODE_DECISION" for e in ws["events"]))

    def test_incomplete_conclusion_remains_blocked(self):
        self.fake.action = json.dumps({"name": "finish_task", "arguments": {"summary": "done", "conclusion": "unsupported"}, "reason": "stop"})
        task_id = self.create().json()["id"]
        with patch.object(m, "MAX_AGENT_TURNS", 2):
            self.client.post(f"/api/tasks/{task_id}/run")
        ws = m.store.workspace(task_id)
        self.assertEqual(ws["task"]["status"], "INCONCLUSIVE")
        self.assertTrue(any(e["event_type"] == "COMPLETION_BLOCKED" for e in ws["events"]))
        self.assertEqual(ws["evidence"], [])

    def test_bad_decision_is_rejected_without_falling_back_to_demo(self):
        self.fake.action = '{"name":"shell","arguments":{},"reason":"run shell"}'
        task_id = self.create().json()["id"]
        with patch.object(m, 'MAX_AGENT_TURNS', 2):
            self.client.post(f"/api/tasks/{task_id}/run")
        ws = m.store.workspace(task_id)
        self.assertEqual(ws["task"]["status"], "INCONCLUSIVE")
        self.assertEqual(ws["observations"], [])
        self.assertEqual(ws["runtime_sessions"][0]["status"], "CLOSED")
        self.assertEqual(len([e for e in ws['events'] if e['event_type'] == 'ACTION_REJECTED']), 2)

    def test_probe_rejects_wrong_version_agent_and_auth(self):
        for field, value in [("version", "1.9"), ("steps", 2), ("allow_tools", True), ("failure", 401), ("failure", 500)]:
            with self.subTest(field=field):
                original = getattr(self.fake, field)
                setattr(self.fake, field, value)
                response = self.client.get('/api/runtimes/opencode/health')
                self.assertFalse(response.json()["reachable"])
                self.assertNotIn('upstream-private-value', response.text)
                self.assertNotIn('local-test-only', response.text)
                self.assertEqual(self.create().status_code, 400)
                setattr(self.fake, field, original)
        self.assertEqual(m.store.tasks(), [])

    def test_shell_permission_must_be_denied_before_generating(self):
        self.fake.permission = "allow"
        task_id = self.create().json()["id"]
        self.client.post(f'/api/tasks/{task_id}/run')
        self.assertEqual(m.store.task(task_id)["status"], "FAILED")
        self.assertFalse(any(r.url.path.endswith('/generate') for r in self.fake.requests))

    def test_rejected_time_field_is_feedback_then_corrected(self):
        self.fake.reject_first_chain = True
        task_id = self.create().json()['id']
        self.client.post(f'/api/tasks/{task_id}/run')
        ws = m.store.workspace(task_id)
        self.assertEqual(ws['task']['status'], 'COMPLETED', ws['task'])
        rejected = [e for e in ws['events'] if e['event_type'] == 'ACTION_REJECTED']
        self.assertEqual(len(rejected), 1)
        self.assertIn('retry_spike_at', rejected[0]['payload']['error'])
        self.assertEqual(len(ws['causal']['chains']), 1)
        prompts = [json.loads(r.content)['prompt'] for r in self.fake.requests if r.url.path.endswith('/generate')]
        self.assertTrue(any('ACTION_REJECTED' in p and 'retry_spike_at' in p for p in prompts))

    def test_archive_failure_keeps_completed_investigation(self):
        self.fake.archive_failure = True
        task_id = self.create().json()['id']
        self.client.post(f'/api/tasks/{task_id}/run')
        ws = m.store.workspace(task_id)
        self.assertEqual(ws['task']['status'], 'COMPLETED')
        self.assertEqual(ws['runtime_sessions'][0]['status'], 'ARCHIVE_FAILED')
        self.assertTrue(any(e['event_type'] == 'OPENCODE_CLEANUP_FAILED' for e in ws['events']))

    def test_explicit_configuration_required(self):
        with patch.object(m, 'OPENCODE_CONFIGURED', False):
            self.assertFalse(self.client.get('/api/runtimes/opencode/health').json()['configured'])
            self.assertEqual(self.create().status_code, 400)


class OpenCodeAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_timeout_is_sanitized_and_redirect_is_not_followed(self):
        def timeout(request):
            raise httpx.ReadTimeout('private-upstream-value', request=request)
        for transport in (httpx.MockTransport(timeout), httpx.MockTransport(lambda req: httpx.Response(302, headers={'location': 'https://other.example'}))):
            runtime = OpenCodeRuntime(OpenCodeSettings('http://opencode.test', '/workspace'), transport=transport)
            try:
                with self.assertRaises(OpenCodeError) as caught:
                    await runtime.probe()
                self.assertNotIn('private-upstream-value', str(caught.exception))
            finally:
                await runtime.close()

    async def test_stop_cancels_pending_generation_before_any_tool(self):
        with tempfile.TemporaryDirectory() as directory:
            fake = FakeOpenCode()
            fake.block = True
            settings = OpenCodeSettings('http://opencode.test', '/workspace')
            factory = lambda *args, **kwargs: OpenCodeRuntime(*args, **kwargs, transport=httpx.MockTransport(fake.handle))
            with patch.object(m, 'DATABASE_PATH', Path(directory) / 'test.db'), patch.object(m, 'opencode_settings', return_value=settings), patch.object(m, 'OpenCodeRuntime', factory):
                m.init_db()
                task = m.store.create_task('cancel', 'Cancel OpenCode generation', 'opencode')
                run = asyncio.create_task(m.agent_loop.run(task['id']))
                await asyncio.wait_for(fake.started.wait(), 3)
                await m.stop_task(task['id'])
                await asyncio.wait_for(run, 3)
                ws = m.store.workspace(task['id'])
                self.assertEqual(ws['task']['status'], 'CANCELLED')
                self.assertEqual(ws['observations'], [])
                self.assertTrue(fake.cancelled)
                self.assertEqual(ws['runtime_sessions'][0]['status'], 'CLOSED')
