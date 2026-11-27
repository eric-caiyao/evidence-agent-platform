import copy
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from app import main as m


class CausalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_db = m.DATABASE_PATH
        m.DATABASE_PATH = Path(self.temp.name) / "test.db"
        self.client = TestClient(m.app).__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        m.DATABASE_PATH = self.previous_db
        self.temp.cleanup()

    def task(self):
        response = self.client.post("/api/tasks", json={"title": "因果链回归", "question": "分析订单服务延迟原因", "mode": "demo"})
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def demo(self):
        task_id = self.task()
        self.assertEqual(self.client.post(f"/api/tasks/{task_id}/run").status_code, 200)
        ws = self.client.get(f"/api/tasks/{task_id}").json()
        self.assertEqual(ws["task"]["status"], "COMPLETED", ws["task"])
        return task_id, ws

    def payload(self, task_id):
        claim = m.store.create_claim(task_id, "因果声明", "A 触发 B 进而导致 C", "CAUSAL")
        evidence = m.store.observation(task_id, "test_metrics", "事件时间与机制观测", {
            "a": "2026-11-27T09:00:00+08:00", "b": "2026-11-27T09:01:00+08:00", "c": "2026-11-27T09:02:00+08:00"}, ["temporal"])["evidence_id"]
        return {"claim_id": claim["id"], "title": "A 到 C", "nodes": [
            {"key": key, "title": key, "time_evidence_id": evidence, "time_field": key} for key in "abc"],
            "edges": [{"source_key": a, "target_key": b, "mechanism": f"{a} 增加负载触发 {b}",
                       "supporting_evidence_ids": [evidence]} for a, b in [("a", "b"), ("b", "c")]]}

    def test_demo_and_complete_graph(self):
        task_id, ws = self.demo()
        self.assertEqual(len(ws["causal"]["nodes"]), 4)
        self.assertEqual(len(ws["causal"]["edges"]), 3)
        self.assertTrue(all(e["status"] == "SUPPORTED" for e in ws["causal"]["edges"]))
        self.assertEqual(ws["verifications"][-1]["policy_id"], "ROOT_CAUSE_V2")
        graph = self.client.get(f"/api/tasks/{task_id}/graph").json()
        ids = {n["id"] for n in graph["nodes"]}
        self.assertEqual({"observation", "evidence", "hypothesis", "claim", "causal_node", "causal_edge", "chain", "verification"}, {n["kind"] for n in graph["nodes"]})
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in graph["edges"]))
        self.assertTrue(any(e["relation"] == "REFUTES" for e in graph["edges"]))

    def test_reversed_actual_time_blocks_downstream(self):
        task_id = self.task()
        p = self.payload(task_id)
        p["nodes"][0]["time_field"], p["nodes"][1]["time_field"] = "b", "a"
        chain = m.causal.create(task_id, p)
        result = m.causal.verify(task_id, chain["id"])
        self.assertEqual(result["status"], "INSUFFICIENT")
        self.assertFalse(next(c for c in result["edges"][0]["checks"] if c["id"] == "temporal")["passed"])
        self.assertFalse(next(c for c in result["edges"][1]["checks"] if c["id"] == "upstream")["passed"])

    def test_retraction_invalidates_chain_claim_and_completion(self):
        task_id, ws = self.demo()
        evidence_id = next(e["id"] for e in ws["evidence"] if e["quality"]["source"] == "query_metrics")
        response = self.client.patch(f"/api/tasks/{task_id}/evidence/{evidence_id}", json={"status": "RETRACTED", "reason": "时间来源不可信"})
        self.assertEqual(response.status_code, 200)
        ws = m.store.workspace(task_id)
        self.assertEqual(ws["task"]["status"], "NEEDS_REVIEW")
        self.assertIsNone(ws["task"]["conclusion"])
        self.assertEqual(ws["claims"][0]["status"], "STALE")
        self.assertTrue(all(e["status"] == "STALE" for e in ws["causal"]["edges"]))
        self.assertFalse(m.CompletionPolicy().check(ws)["allowed"])
        response = self.client.post(f"/api/tasks/{task_id}/causal-chains/{ws['causal']['chains'][0]['id']}/verify")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["verdict"], "INSUFFICIENT")
        self.client.patch(f"/api/tasks/{task_id}/evidence/{evidence_id}", json={"status": "ACTIVE", "reason": "已核验来源"})
        self.assertEqual(m.store.workspace(task_id)["claims"][0]["status"], "STALE")
        verdict = self.client.post(f"/api/tasks/{task_id}/verify/{ws['claims'][0]['id']}").json()
        self.assertEqual(verdict["verdict"], "SUPPORTED")

    def test_counter_evidence_cannot_be_outvoted(self):
        task_id, ws = self.demo()
        edge = ws["causal"]["edges"][0]
        evidence = m.store.observation(task_id, "counter_trace", "上游调用未触发重试", {"retry": False}, ["counter_evidence"])
        response = self.client.post(f"/api/tasks/{task_id}/evidence-links", json={"evidence_ids": [evidence["evidence_id"]],
            "target_type": "causal_edge", "target_id": edge["id"], "relation": "REFUTES", "rationale": "控制路径反证"})
        self.assertEqual(response.status_code, 200)
        updated = m.store.workspace(task_id)
        self.assertTrue(all(e["status"] == "STALE" for e in updated["causal"]["edges"]))
        verdict = self.client.post(f"/api/tasks/{task_id}/verify/{ws['claims'][0]['id']}").json()
        self.assertEqual(verdict["verdict"], "CONFLICTED")
        self.assertEqual(verdict["causal_chain_results"][0]["edges"][0]["status"], "CONFLICTED")
        self.assertTrue(all(e["status"] == "INSUFFICIENT" for e in verdict["causal_chain_results"][0]["edges"][1:]))

    def test_invalid_graphs_and_cross_task_refs_are_atomic(self):
        task_id = self.task()
        p = self.payload(task_id)
        cycle = copy.deepcopy(p)
        cycle["edges"].append({"source_key": "c", "target_key": "a", "mechanism": "环路"})
        disconnected = copy.deepcopy(p)
        disconnected["edges"].pop()
        foreign_claim = copy.deepcopy(p)
        foreign_claim["claim_id"] = m.store.create_claim(self.task(), "其他声明", "其他任务", "CAUSAL")["id"]
        bad_time = copy.deepcopy(p)
        bad_time["nodes"][0]["time_field"] = "missing"
        for invalid in [cycle, disconnected, foreign_claim, bad_time]:
            response = self.client.post(f"/api/tasks/{task_id}/causal-chains", json=invalid)
            self.assertEqual(response.status_code, 400, response.text)
            self.assertEqual(len(m.causal.snapshot(task_id)["chains"]), 0)
        other = self.task()
        eid = p["nodes"][0]["time_evidence_id"]
        response = self.client.patch(f"/api/tasks/{other}/evidence/{eid}", json={"status": "RETRACTED", "reason": "越界"})
        self.assertEqual(response.status_code, 404)

    def test_duplicate_links_do_not_manufacture_evidence(self):
        task_id = self.task()
        p = self.payload(task_id)
        m.causal.create(task_id, p)
        eid = p["nodes"][0]["time_evidence_id"]
        for _ in range(3):
            m.store.link_evidence(task_id, [eid, eid], "claim", p["claim_id"], "SUPPORTS", "重复支持")
        links = [l for l in m.store.links(task_id) if l["target_type"] == "claim"]
        self.assertEqual(len(links), 1)
        result = self.client.post(f"/api/tasks/{task_id}/verify/{p['claim_id']}").json()
        self.assertEqual(result["verdict"], "INSUFFICIENT")

    def test_unchanged_successful_recheck_preserves_report(self):
        task_id, ws = self.demo()
        result = self.client.post(f"/api/tasks/{task_id}/causal-chains/{ws['causal']['chains'][0]['id']}/verify")
        self.assertEqual(result.json()["verdict"], "SUPPORTED")
        current = m.store.task(task_id)
        self.assertEqual(current["status"], "COMPLETED")
        self.assertEqual(current["conclusion"], ws["task"]["conclusion"])

    def test_old_claims_require_chain_after_migration(self):
        task_id = self.task()
        claim = m.store.create_claim(task_id, "旧根因", "旧文本结论", "ROOT_CAUSE")
        with m.connect() as c:
            c.execute("UPDATE claims SET status='SUPPORTED' WHERE id=?", (claim["id"],))
        m.store.update_task(task_id, status="COMPLETED", conclusion="旧结论")
        m.init_db()
        ws = m.store.workspace(task_id)
        self.assertEqual(ws["claims"][0]["status"], "STALE")
        self.assertEqual(ws["task"]["status"], "NEEDS_REVIEW")
        self.assertFalse(m.CompletionPolicy().check(ws)["allowed"])


if __name__ == "__main__":
    unittest.main()
