"""Export only the built-in fixture, using an isolated temporary database."""
import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from app import main


def build_fixture():
    previous_db = main.DATABASE_PATH
    try:
        with tempfile.TemporaryDirectory() as directory:
            main.DATABASE_PATH = Path(directory) / "demo.db"
            with TestClient(main.app) as client:
                task = client.post("/api/tasks", json={
                    "title": "订单服务延迟根因分析", "question": "比较竞争假设，调查订单服务 P99 延迟升高的原因。", "mode": "demo"
                }).json()
                response = client.post(f"/api/tasks/{task['id']}/run")
                response.raise_for_status()
                ws = client.get(f"/api/tasks/{task['id']}").json()
                if ws["task"]["status"] != "COMPLETED":
                    raise RuntimeError("Built-in demonstration did not complete")
                observations = {o["id"]: o for o in ws["observations"]}
                evidence_ids = {e["id"]: e["quality"]["source"] for e in ws["evidence"]}
                node_ids = {n["id"]: f"event-{i+1}" for i, n in enumerate(ws["causal"]["nodes"])}
                return {
                    "format_version": 1, "simulated": True, "title": task["title"],
                    "conclusion": ws["task"]["conclusion"],
                    "hypotheses": [{k: h[k] for k in ("code", "title", "description", "status")} for h in ws["hypotheses"]],
                    "evidence": [{"id": evidence_ids[e["id"]], "title": e["title"],
                                  "raw": observations[e["observation_id"]]["raw"],
                                  "quality": e["quality"]} for e in ws["evidence"]],
                    "nodes": [{"id": node_ids[n["id"]], "title": n["title"], "occurred_at": n["occurred_at"],
                               "time_evidence_id": evidence_ids[n["time_evidence_id"]], "time_field": n["time_field"]}
                              for n in ws["causal"]["nodes"]],
                    "edges": [{"id": f"step-{i+1}", "source": node_ids[e["source_id"]], "target": node_ids[e["target_id"]],
                               "mechanism": e["mechanism"], "status": e["status"], "checks": e["result"]["checks"],
                               "evidence_ids": [evidence_ids[l["evidence_id"]] for l in ws["links"]
                                                if l["target_type"] == "causal_edge" and l["target_id"] == e["id"] and l["relation"] == "SUPPORTS"]}
                              for i, e in enumerate(ws["causal"]["edges"])],
                }
    finally:
        main.DATABASE_PATH = previous_db


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail when tracked demonstration data is out of date")
    args = parser.parse_args()
    target = ROOT / "site" / "demo.json"
    content = json.dumps(build_fixture(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.check:
        if not target.exists() or target.read_text(encoding="utf-8") != content:
            raise SystemExit("site/demo.json is stale. Run python scripts/export_site_demo.py")
        print("Public demo fixture matches the isolated built-in demonstration.")
    else:
        target.write_text(content, encoding="utf-8")
        print("Exported built-in simulated data to site/demo.json")


if __name__ == "__main__":
    run()
