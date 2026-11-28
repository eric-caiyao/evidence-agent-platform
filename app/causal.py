"""SQLite causal workspace and deterministic, per-link evidence review.

Passing these checks means evidence requirements are met, not that causation
has been established by an intervention or an independent semantic verifier.
"""
import json
from datetime import datetime


SCHEMA = """
CREATE TABLE IF NOT EXISTS causal_chains(
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL, claim_id TEXT NOT NULL,
 title TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS causal_nodes(
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL, chain_id TEXT NOT NULL,
 node_key TEXT NOT NULL, title TEXT NOT NULL, description TEXT NOT NULL,
 time_evidence_id TEXT, time_field TEXT, position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS causal_edges(
 id TEXT PRIMARY KEY, task_id TEXT NOT NULL, chain_id TEXT NOT NULL,
 source_id TEXT NOT NULL, target_id TEXT NOT NULL, mechanism TEXT NOT NULL,
 status TEXT NOT NULL, result_json TEXT NOT NULL, position INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_causal_chains_task ON causal_chains(task_id);
CREATE INDEX IF NOT EXISTS idx_causal_nodes_task ON causal_nodes(task_id);
CREATE INDEX IF NOT EXISTS idx_causal_edges_task ON causal_edges(task_id);
"""


def raw_field(raw, path):
    value = raw
    for key in path.split("."):
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("时间字段必须是带时区的 ISO 8601 字符串")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("事件时间必须包含日期和时区")
    return dt


class CausalWorkspace:
    def __init__(self, store, connect, now, uid):
        self.store, self.connect, self.now, self.uid = store, connect, now, uid

    def snapshot(self, task_id):
        with self.connect() as c:
            chains = [dict(x) for x in c.execute(
                "SELECT * FROM causal_chains WHERE task_id=? ORDER BY created_at,rowid", (task_id,))]
            nodes = [dict(x) for x in c.execute(
                "SELECT * FROM causal_nodes WHERE task_id=? ORDER BY position,rowid", (task_id,))]
            edges = [dict(x) for x in c.execute(
                "SELECT * FROM causal_edges WHERE task_id=? ORDER BY position,rowid", (task_id,))]
        for edge in edges:
            edge["result"] = json.loads(edge.pop("result_json"))
        evidence = {e["id"]: e for e in self.store.evidence(task_id)}
        observations = {o["id"]: o for o in self.store.observations(task_id)}
        for node in nodes:
            node["occurred_at"] = None
            try:
                e = evidence[node["time_evidence_id"]]
                node["occurred_at"] = raw_field(observations[e["observation_id"]]["raw"], node["time_field"])
            except (KeyError, TypeError, IndexError, ValueError, AttributeError):
                pass
        return {"chains": chains, "nodes": nodes, "edges": edges}

    def create(self, task_id, payload):
        if not self.store.task(task_id):
            raise ValueError("任务不存在")
        claims = {c["id"]: c for c in self.store.claims(task_id)}
        claim_id = payload.get("claim_id")
        if claim_id not in claims or claims[claim_id]["claim_type"] not in {"CAUSAL", "ROOT_CAUSE"}:
            raise ValueError("请选择当前任务的 CAUSAL 或 ROOT_CAUSE 声明")
        title = str(payload.get("title", "")).strip()
        nodes, edges = payload.get("nodes", []), payload.get("edges", [])
        if not title or len(title) > 200 or not 2 <= len(nodes) <= 40 or not 1 <= len(edges) <= 80:
            raise ValueError("因果链需要标题、2–40 个事件及 1–80 个环节")
        keys = [n.get("key") for n in nodes]
        if any(not isinstance(k, str) or not k.strip() for k in keys) or len(set(keys)) != len(keys):
            raise ValueError("事件 key 必须非空且唯一")
        evidence = {e["id"]: e for e in self.store.evidence(task_id)}
        observations = {o["id"]: o for o in self.store.observations(task_id)}
        adjacency, undirected, pairs = {k: [] for k in keys}, {k: set() for k in keys}, set()
        for n in nodes:
            if not str(n.get("title", "")).strip():
                raise ValueError("事件名称不能为空")
            eid, field = n.get("time_evidence_id"), n.get("time_field")
            if bool(eid) != bool(field):
                raise ValueError("时间证据与原始字段需要同时提供")
            if eid:
                if eid not in evidence or evidence[eid]["status"] != "ACTIVE":
                    raise ValueError("时间证据必须来自当前任务且处于有效状态")
                try:
                    timestamp(raw_field(observations[evidence[eid]["observation_id"]]["raw"], field))
                except (KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
                    raise ValueError(f"事件 {n['key']} 的时间字段 {field} 不存在或不是带日期、时区的有效时间") from exc
        for e in edges:
            a, b = e.get("source_key"), e.get("target_key")
            if a not in adjacency or b not in adjacency or a == b or (a, b) in pairs:
                raise ValueError("因果环节必须连接两个不同的本链事件，且不能重复")
            if not str(e.get("mechanism", "")).strip():
                raise ValueError("请填写每个环节的因果机制说明")
            pairs.add((a, b))
            adjacency[a].append(b)
            undirected[a].add(b)
            undirected[b].add(a)
            supports, refutes = e.get("supporting_evidence_ids", []), e.get("refuting_evidence_ids", [])
            if set(supports) & set(refutes):
                raise ValueError("同一证据不能同时支持和反驳同一个环节")
            for eid in supports + refutes:
                if eid not in evidence or evidence[eid]["status"] != "ACTIVE":
                    raise ValueError("环节证据必须来自当前任务且处于有效状态")
        visiting, visited = set(), set()

        def visit(k):
            if k in visiting:
                raise ValueError("因果链不能包含环路")
            if k in visited:
                return
            visiting.add(k)
            for child in adjacency[k]:
                visit(child)
            visiting.remove(k)
            visited.add(k)

        for k in keys:
            visit(k)
        connected, pending = set(), [keys[0]]
        while pending:
            k = pending.pop()
            if k not in connected:
                connected.add(k)
                pending.extend(undirected[k] - connected)
        if len(connected) != len(keys):
            raise ValueError("所有事件必须连接到同一条因果链")
        chain_id, ts = self.uid("chain"), self.now()
        node_ids = {k: self.uid("cause") for k in keys}
        with self.connect() as c:
            c.execute("INSERT INTO causal_chains VALUES(?,?,?,?,?,?,?)",
                      (chain_id, task_id, claim_id, title, "UNVERIFIED", ts, ts))
            for i, n in enumerate(nodes):
                c.execute("INSERT INTO causal_nodes VALUES(?,?,?,?,?,?,?,?,?)", (
                    node_ids[n["key"]], task_id, chain_id, n["key"], n["title"].strip(), n.get("description", ""),
                    n.get("time_evidence_id"), n.get("time_field"), i))
                if n.get("time_evidence_id"):
                    c.execute("INSERT INTO evidence_links VALUES(?,?,?,?,?,?,?,?)", (
                        self.uid("link"), task_id, n["time_evidence_id"], "causal_node", node_ids[n["key"]],
                        "SUPPORTS", f"事件时间来自原始观测字段 {n['time_field']}", ts))
            for i, e in enumerate(edges):
                edge_id = self.uid("step")
                c.execute("INSERT INTO causal_edges VALUES(?,?,?,?,?,?,?,?,?)", (
                    edge_id, task_id, chain_id, node_ids[e["source_key"]], node_ids[e["target_key"]],
                    e["mechanism"].strip(), "UNVERIFIED", "{}", i))
                for field, relation in [("supporting_evidence_ids", "SUPPORTS"), ("refuting_evidence_ids", "REFUTES")]:
                    for eid in dict.fromkeys(e.get(field, [])):
                        c.execute("INSERT INTO evidence_links VALUES(?,?,?,?,?,?,?,?)", (
                            self.uid("link"), task_id, eid, "causal_edge", edge_id, relation,
                            e.get("rationale") or e["mechanism"], ts))
        self.invalidate(task_id, claim_ids={claim_id}, reason="新增因果链，需要重新验证")
        self.store.event(task_id, "CAUSAL_CHAIN_CREATED", f"建立因果链：{title}", {"chain_id": chain_id})
        return next(c for c in self.snapshot(task_id)["chains"] if c["id"] == chain_id)

    def invalidate(self, task_id, evidence_ids=None, edge_ids=None, claim_ids=None, reason="证据关系发生变化"):
        """Invalidate direct links, downstream links and their dependent claims."""
        data = self.snapshot(task_id)
        links = self.store.links(task_id)
        evidence_ids, affected = set(evidence_ids or []), set(edge_ids or [])
        claims = set(claim_ids or [])
        nodes = {n["id"] for n in data["nodes"] if n["time_evidence_id"] in evidence_ids}
        for link in links:
            if link["evidence_id"] not in evidence_ids:
                continue
            if link["target_type"] == "causal_edge":
                affected.add(link["target_id"])
            elif link["target_type"] == "claim":
                claims.add(link["target_id"])
        for edge in data["edges"]:
            if edge["source_id"] in nodes or edge["target_id"] in nodes:
                affected.add(edge["id"])
        while True:
            downstream = {e["target_id"] for e in data["edges"] if e["id"] in affected}
            expanded = affected | {e["id"] for e in data["edges"] if e["source_id"] in downstream}
            if expanded == affected:
                break
            affected = expanded
        chain_ids = {e["chain_id"] for e in data["edges"] if e["id"] in affected}
        claims |= {c["claim_id"] for c in data["chains"] if c["id"] in chain_ids}
        with self.connect() as c:
            for edge_id in affected:
                c.execute("UPDATE causal_edges SET status='STALE',result_json=? WHERE id=? AND task_id=?",
                          (json.dumps({"reason": reason}, ensure_ascii=False), edge_id, task_id))
            for cid in chain_ids:
                c.execute("UPDATE causal_chains SET status='STALE',updated_at=? WHERE id=? AND task_id=?",
                          (self.now(), cid, task_id))
            for cid in claims:
                c.execute("UPDATE claims SET status='STALE',updated_at=? WHERE id=? AND task_id=?",
                          (self.now(), cid, task_id))
            if claims:
                c.execute("UPDATE tasks SET status=CASE WHEN status='COMPLETED' THEN 'NEEDS_REVIEW' ELSE status END,"
                          "summary=NULL,conclusion=NULL,updated_at=? WHERE id=?", (self.now(), task_id))
        if affected or claims:
            self.store.event(task_id, "CAUSAL_DEPENDENCIES_INVALIDATED", reason,
                             {"edge_ids": sorted(affected), "claim_ids": sorted(claims)})

    def verify(self, task_id, chain_id):
        data = self.snapshot(task_id)
        chain = next((c for c in data["chains"] if c["id"] == chain_id), None)
        if not chain:
            raise ValueError("当前任务中不存在这条因果链")
        nodes = {n["id"]: n for n in data["nodes"] if n["chain_id"] == chain_id}
        evidence = {e["id"]: e for e in self.store.evidence(task_id)}
        links = self.store.links(task_id)
        conflicts = self.store.conflicts(task_id)
        pending = [e for e in data["edges"] if e["chain_id"] == chain_id]
        results, node_incoming = {}, {}
        for edge in pending:
            node_incoming.setdefault(edge["target_id"], []).append(edge["id"])
        while pending:
            ready = [e for e in pending if all(i in results for i in node_incoming.get(e["source_id"], []))]
            if not ready:
                raise ValueError("因果链包含环路，无法验证")
            for edge in ready:
                a, b = nodes[edge["source_id"]], nodes[edge["target_id"]]
                linked = [l for l in links if l["target_type"] == "causal_edge" and l["target_id"] == edge["id"]]
                active = [l for l in linked if evidence.get(l["evidence_id"], {}).get("status") == "ACTIVE"]
                support = {l["evidence_id"] for l in active if l["relation"] == "SUPPORTS"}
                refute = {l["evidence_id"] for l in active if l["relation"] in {"REFUTES", "CONTRADICTS"}}
                sources = {evidence[eid]["quality"].get("source") for eid in support} - {None, ""}
                time_ok, time_detail = False, "原因和结果都需要关联有效的原始观测时间字段"
                try:
                    if all(evidence.get(n["time_evidence_id"], {}).get("status") == "ACTIVE" for n in (a, b)):
                        delta = (timestamp(b["occurred_at"]) - timestamp(a["occurred_at"])).total_seconds()
                        time_ok = delta > 0
                        time_detail = f"原因 {a['occurred_at']} → 结果 {b['occurred_at']}；间隔 {delta:g} 秒"
                except (ValueError, TypeError):
                    pass
                relevant_ids = support | refute | {a["time_evidence_id"], b["time_evidence_id"]}
                conflict = bool(refute) or any(c["status"] == "UNRESOLVED" and
                    (c["evidence_a_id"] in relevant_ids or c["evidence_b_id"] in relevant_ids) for c in conflicts)
                upstream = node_incoming.get(edge["source_id"], [])
                checks = [
                    {"id": "support", "label": "至少一条有效支持证据", "passed": bool(support), "detail": f"有效支持证据 {len(support)} 条"},
                    {"id": "mechanism", "label": "记录因果机制", "passed": bool(edge["mechanism"].strip()), "detail": edge["mechanism"]},
                    {"id": "temporal", "label": "原始观测时间支持原因先于结果", "passed": time_ok, "detail": time_detail},
                    {"id": "conflict", "label": "不存在有效反证或未解决冲突", "passed": not conflict, "detail": f"有效反证 {len(refute)} 条"},
                    {"id": "upstream", "label": "上游因果环节满足证据要求", "passed": all(results[i]["status"] == "SUPPORTED" for i in upstream), "detail": f"依赖上游环节 {len(upstream)} 个"},
                ]
                status = "CONFLICTED" if conflict else "SUPPORTED" if all(c["passed"] for c in checks) else "INSUFFICIENT"
                results[edge["id"]] = {"edge_id": edge["id"], "status": status, "checks": checks,
                    "supporting_evidence_ids": sorted(support), "refuting_evidence_ids": sorted(refute),
                    "source_count": len(sources), "verified_at": self.now(), "policy_id": "CAUSAL_EDGE_V1"}
                pending.remove(edge)
        status = "CONFLICTED" if any(r["status"] == "CONFLICTED" for r in results.values()) else (
            "SUPPORTED" if results and all(r["status"] == "SUPPORTED" for r in results.values()) else "INSUFFICIENT")
        with self.connect() as c:
            for eid, r in results.items():
                c.execute("UPDATE causal_edges SET status=?,result_json=? WHERE id=? AND task_id=?",
                          (r["status"], json.dumps(r, ensure_ascii=False), eid, task_id))
            c.execute("UPDATE causal_chains SET status=?,updated_at=? WHERE id=? AND task_id=?",
                      (status, self.now(), chain_id, task_id))
            # A stable successful recheck preserves the existing completed report.
            if status != chain["status"] or status != "SUPPORTED":
                c.execute("UPDATE claims SET status='STALE',updated_at=? WHERE id=? AND task_id=?",
                          (self.now(), chain["claim_id"], task_id))
                c.execute("UPDATE tasks SET status=CASE WHEN status='COMPLETED' THEN 'NEEDS_REVIEW' ELSE status END,"
                          "summary=NULL,conclusion=NULL,updated_at=? WHERE id=?", (self.now(), task_id))
        self.store.event(task_id, "CAUSAL_CHAIN_VERIFIED", f"因果链证据检查：{status}",
                         {"chain_id": chain_id, "status": status, "edge_results": list(results.values())})
        return {"chain_id": chain_id, "status": status, "edges": list(results.values()),
                "note": "逐环规则检查通过仅表示证据要求满足，不等同于实验性因果证明或独立语义审查。"}


def evidence_graph(ws):
    """Reify causal links as selectable nodes, so evidence can target a link."""
    nodes, edges = [], []

    def node(item, kind, label, status=None):
        nodes.append({"id": item["id"], "kind": kind, "label": label,
                      "status": status or item.get("status", "RECORDED"), "data": item})

    def edge(source, target, relation, data=None):
        edges.append({"id": f"graph-{len(edges)}", "source": source, "target": target,
                      "relation": relation, "data": data or {}})

    for o in ws["observations"]:
        node(o, "observation", o["summary"])
    for e in ws["evidence"]:
        node(e, "evidence", e["title"])
        edge(e["observation_id"], e["id"], "DERIVED_FROM")
    for h in ws["hypotheses"]:
        node(h, "hypothesis", f"{h['code']} · {h['title']}")
    for c in ws["claims"]:
        node(c, "claim", c["title"])
    for n in ws["causal"]["nodes"]:
        node(n, "causal_node", n["title"])
    for step in ws["causal"]["edges"]:
        node(step, "causal_edge", f"因果环节 {step['position']+1}")
        edge(step["source_id"], step["id"], "CAUSES", {"status": step["status"]})
        edge(step["id"], step["target_id"], "CAUSES", {"status": step["status"]})
    for chain in ws["causal"]["chains"]:
        node(chain, "chain", chain["title"])
        for step in ws["causal"]["edges"]:
            if step["chain_id"] == chain["id"]:
                edge(step["id"], chain["id"], "PART_OF")
        edge(chain["id"], chain["claim_id"], "EXPLAINS")
    for link in ws["links"]:
        source = next((e for e in ws["evidence"] if e["id"] == link["evidence_id"]), {})
        edge(link["evidence_id"], link["target_id"], link["relation"],
             {**link, "status": source.get("status", "ACTIVE")})
    for v in ws["verifications"]:
        node(v, "verification", f"历史验证 · {v['verdict']}", v["verdict"])
        edge(v["claim_id"], v["id"], "VERIFIED_BY")
    for c in ws["conflicts"]:
        node(c, "conflict", c["description"])
        edge(c["evidence_a_id"], c["id"], "CONTRADICTS")
        edge(c["evidence_b_id"], c["id"], "CONTRADICTS")
    valid = {n["id"] for n in nodes}
    return {"nodes": nodes, "edges": [e for e in edges if e["source"] in valid and e["target"] in valid]}
