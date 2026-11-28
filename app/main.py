import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from typing import Literal

from app.causal import CausalWorkspace, SCHEMA as CAUSAL_SCHEMA, evidence_graph
from app.runtime import StepRuntime
from app.opencode_runtime import OpenCodeRuntime, OpenCodeSettings, OpenCodeError, OpenCodeActionError

from app.config import (
    ROOT, DATABASE_PATH, OPENAI_BASE_URL, OPENAI_API_KEY,
    OPENAI_MODEL, LLM_CONFIGURED, MAX_AGENT_TURNS,
    OPENCODE_BASE_URL, OPENCODE_USERNAME, OPENCODE_PASSWORD, OPENCODE_MODEL,
    OPENCODE_AGENT, OPENCODE_DIRECTORY, OPENCODE_TIMEOUT, OPENCODE_CONFIGURED,
)

APP_DIR = Path(__file__).resolve().parent
app = FastAPI(title="Evidence Agent Platform", version="0.3.0")
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def db_path() -> Path:
    return DATABASE_PATH if DATABASE_PATH.is_absolute() else (ROOT / DATABASE_PATH).resolve()


def connect():
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(path), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    schema = """
    CREATE TABLE IF NOT EXISTS tasks(
      id TEXT PRIMARY KEY, title TEXT NOT NULL, question TEXT NOT NULL,
      mode TEXT NOT NULL, status TEXT NOT NULL, summary TEXT, conclusion TEXT,
      error TEXT, stop_requested INTEGER DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS events(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, event_type TEXT NOT NULL,
      message TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS hypotheses(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, code TEXT NOT NULL,
      title TEXT NOT NULL, description TEXT NOT NULL, status TEXT NOT NULL,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS claims(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, title TEXT NOT NULL,
      statement TEXT NOT NULL, claim_type TEXT NOT NULL, status TEXT NOT NULL,
      created_at TEXT NOT NULL, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS observations(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, tool_name TEXT NOT NULL,
      summary TEXT NOT NULL, raw_json TEXT NOT NULL, source TEXT NOT NULL,
      observed_at TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS evidence(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, observation_id TEXT NOT NULL,
      title TEXT NOT NULL, content TEXT NOT NULL, quality_json TEXT NOT NULL,
      status TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS evidence_links(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, evidence_id TEXT NOT NULL,
      target_type TEXT NOT NULL, target_id TEXT NOT NULL, relation TEXT NOT NULL,
      rationale TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS conflicts(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, evidence_a_id TEXT NOT NULL,
      evidence_b_id TEXT NOT NULL, conflict_type TEXT NOT NULL,
      description TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS verifications(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, claim_id TEXT NOT NULL,
      verdict TEXT NOT NULL, policy_id TEXT NOT NULL, result_json TEXT NOT NULL,
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_events_task ON events(task_id, created_at);
    CREATE INDEX IF NOT EXISTS idx_evidence_task ON evidence(task_id, created_at);
    CREATE TABLE IF NOT EXISTS runtime_sessions(
      id TEXT PRIMARY KEY, task_id TEXT NOT NULL, runtime TEXT NOT NULL,
      session_id TEXT NOT NULL, base_url TEXT NOT NULL, version TEXT NOT NULL,
      agent TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
      created_at TEXT NOT NULL, closed_at TEXT
    );
    """
    with connect() as c:
        c.executescript(schema)
        c.executescript(CAUSAL_SCHEMA)
        # Older claims must not retain a completion verdict without a structured chain.
        old = c.execute("SELECT id,task_id FROM claims WHERE claim_type IN ('ROOT_CAUSE','CAUSAL') AND status='SUPPORTED' "
                        "AND NOT EXISTS (SELECT 1 FROM causal_chains cc WHERE cc.claim_id=claims.id)").fetchall()
        for row in old:
            c.execute("UPDATE claims SET status='STALE',updated_at=? WHERE id=?", (now(), row["id"]))
            c.execute("UPDATE tasks SET status='NEEDS_REVIEW',summary=NULL,conclusion=NULL,updated_at=? "
                      "WHERE id=? AND status='COMPLETED'", (now(), row["task_id"]))
        c.commit()


class Store:
    def open_runtime_session(self, task_id, session_id, version, settings):
        record_id = uid("runtime")
        with connect() as c:
            c.execute("INSERT INTO runtime_sessions VALUES(?,?,?,?,?,?,?,?,?,?,?)", (
                record_id, task_id, "opencode", session_id, settings.base_url, version,
                settings.agent, settings.model, "ACTIVE", now(), None))
        return record_id

    def close_runtime_session(self, record_id, status):
        with connect() as c:
            c.execute("UPDATE runtime_sessions SET status=?,closed_at=? WHERE id=?", (status, now(), record_id))

    def runtime_sessions(self, task_id):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM runtime_sessions WHERE task_id=? ORDER BY rowid", (task_id,))]

    def event(self, task_id, event_type, message, payload=None):
        with connect() as c:
            c.execute(
                "INSERT INTO events VALUES(?,?,?,?,?,?)",
                (uid("evt"), task_id, event_type, message,
                 json.dumps(payload or {}, ensure_ascii=False), now())
            )

    def create_task(self, title, question, mode):
        task_id, ts = uid("task"), now()
        with connect() as c:
            c.execute(
                "INSERT INTO tasks(id,title,question,mode,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (task_id, title, question, mode, "CREATED", ts, ts)
            )
        self.event(task_id, "TASK_CREATED", "任务已创建", {"mode": mode})
        return self.task(task_id)

    def task(self, task_id):
        with connect() as c:
            row = c.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            return dict(row) if row else None

    def tasks(self):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM tasks ORDER BY created_at DESC LIMIT 100")]

    def update_task(self, task_id, **fields):
        allowed = {"status", "summary", "conclusion", "error", "stop_requested"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return
        fields["updated_at"] = now()
        sql = ", ".join(f"{k}=?" for k in fields)
        with connect() as c:
            c.execute(f"UPDATE tasks SET {sql} WHERE id=?", (*fields.values(), task_id))

    def hypotheses(self, task_id):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM hypotheses WHERE task_id=? ORDER BY created_at", (task_id,))]

    def create_hypotheses(self, task_id, items):
        existing = len(self.hypotheses(task_id))
        created = []
        with connect() as c:
            for i, item in enumerate(items):
                hid = uid("hyp")
                code = item.get("code") or f"H{existing+i+1:03d}"
                ts = now()
                c.execute("INSERT INTO hypotheses VALUES(?,?,?,?,?,?,?,?)",
                    (hid, task_id, code, item["title"], item.get("description", ""), "INVESTIGATING", ts, ts))
                created.append({"id": hid, "code": code, "title": item["title"]})
        self.event(task_id, "HYPOTHESES_CREATED", f"创建了 {len(created)} 个竞争假设", {"items": created})
        return created

    def create_claim(self, task_id, title, statement, claim_type):
        cid, ts = uid("claim"), now()
        with connect() as c:
            c.execute("INSERT INTO claims VALUES(?,?,?,?,?,?,?,?)",
                (cid, task_id, title, statement, claim_type, "UNVERIFIED", ts, ts))
        self.event(task_id, "CLAIM_CREATED", f"创建待验证声明：{title}", {"claim_id": cid})
        return next(x for x in self.claims(task_id) if x["id"] == cid)

    def claims(self, task_id):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM claims WHERE task_id=? ORDER BY created_at", (task_id,))]

    def observation(self, task_id, tool_name, summary, raw, tags):
        oid, eid, ts = uid("obs"), uid("ev"), now()
        quality = {"tags": tags, "source": tool_name, "freshness": "CURRENT",
                   "reliability": "SIMULATED" if tool_name in DEMO else "TOOL_RESULT",
                   "directness": "OBSERVATION"}
        with connect() as c:
            c.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?)",
                (oid, task_id, tool_name, summary, json.dumps(raw, ensure_ascii=False), tool_name, ts, ts))
            c.execute("INSERT INTO evidence VALUES(?,?,?,?,?,?,?,?)",
                (eid, task_id, oid, summary, json.dumps(raw, ensure_ascii=False),
                 json.dumps(quality, ensure_ascii=False), "ACTIVE", ts))
        self.event(task_id, "OBSERVATION_COLLECTED", summary,
                   {"observation_id": oid, "evidence_id": eid, "tool": tool_name})
        return {"observation_id": oid, "evidence_id": eid, "summary": summary, "raw": raw}

    def evidence(self, task_id):
        with connect() as c:
            rows = c.execute("SELECT * FROM evidence WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            item["quality"] = json.loads(item.pop("quality_json"))
            if item["quality"].get("source") in DEMO:
                item["quality"]["reliability"] = "SIMULATED"
            result.append(item)
        return result

    def observations(self, task_id):
        with connect() as c:
            rows = c.execute("SELECT * FROM observations WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            item["raw"] = json.loads(item.pop("raw_json"))
            result.append(item)
        return result

    def links(self, task_id):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM evidence_links WHERE task_id=? ORDER BY created_at", (task_id,))]

    def link_evidence(self, task_id, evidence_ids, target_type, target_id, relation, rationale):
        tables = {"claim": "claims", "hypothesis": "hypotheses", "causal_edge": "causal_edges"}
        if target_type not in tables or relation not in {"SUPPORTS", "REFUTES", "CONTRADICTS"}:
            raise ValueError("无效的关联类型")
        evidence_ids = list(dict.fromkeys(evidence_ids))
        if not evidence_ids:
            raise ValueError("请选择至少一条证据")
        created = []
        with connect() as c:
            if not c.execute(f"SELECT id FROM {tables[target_type]} WHERE id=? AND task_id=?", (target_id, task_id)).fetchone():
                raise ValueError("关联目标必须属于当前任务")
            for eid in evidence_ids:
                exists = c.execute("SELECT id FROM evidence WHERE id=? AND task_id=? AND status='ACTIVE'", (eid, task_id)).fetchone()
                if not exists:
                    raise ValueError("证据必须属于当前任务且处于有效状态")
                previous = c.execute("SELECT id,relation,rationale FROM evidence_links WHERE task_id=? AND evidence_id=? AND target_type=? AND target_id=?",
                                     (task_id, eid, target_type, target_id)).fetchone()
                if previous:
                    c.execute("UPDATE evidence_links SET relation=?,rationale=? WHERE id=?", (relation, rationale, previous["id"]))
                    if target_type == "hypothesis":
                        provisional = {"SUPPORTS": "SUPPORTED", "REFUTES": "WEAKENED", "CONTRADICTS": "CONFLICTED"}[relation]
                        c.execute("UPDATE hypotheses SET status=?,updated_at=? WHERE id=? AND task_id=?",
                                  (provisional, now(), target_id, task_id))
                    created.append(previous["id"])
                    continue
                lid = uid("link")
                c.execute("INSERT INTO evidence_links VALUES(?,?,?,?,?,?,?,?)",
                    (lid, task_id, eid, target_type, target_id, relation, rationale, now()))
                if target_type == "hypothesis":
                    provisional = {"SUPPORTS": "SUPPORTED", "REFUTES": "WEAKENED",
                                   "CONTRADICTS": "CONFLICTED"}.get(relation)
                    if provisional:
                        c.execute("UPDATE hypotheses SET status=?,updated_at=? WHERE id=? AND task_id=?",
                                  (provisional, now(), target_id, task_id))
                created.append(lid)
        if target_type == "causal_edge":
            causal.invalidate(task_id, edge_ids={target_id}, reason="因果环节证据关联已更新")
        elif target_type == "claim":
            causal.invalidate(task_id, claim_ids={target_id}, reason="声明证据关联已更新")
        self.event(task_id, "EVIDENCE_LINKED", f"关联 {len(created)} 条证据到 {target_type}",
                   {"target_id": target_id, "relation": relation, "evidence_ids": evidence_ids})
        return created

    def conflicts(self, task_id):
        with connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM conflicts WHERE task_id=?", (task_id,))]

    def verifications(self, task_id):
        with connect() as c:
            rows = c.execute("SELECT * FROM verifications WHERE task_id=? ORDER BY created_at", (task_id,)).fetchall()
        result = []
        for r in rows:
            item = dict(r)
            item["result"] = json.loads(item.pop("result_json"))
            result.append(item)
        return result

    def save_verification(self, task_id, claim_id, verdict, policy_id, result):
        vid, ts = uid("ver"), now()
        with connect() as c:
            c.execute("INSERT INTO verifications VALUES(?,?,?,?,?,?,?)",
                (vid, task_id, claim_id, verdict, policy_id, json.dumps(result, ensure_ascii=False), ts))
            c.execute("UPDATE claims SET status=?,updated_at=? WHERE id=? AND task_id=?",
                (verdict, ts, claim_id, task_id))
        self.event(task_id, "VERIFICATION_COMPLETED", f"验证结果：{verdict}",
                   {"verification_id": vid, "claim_id": claim_id, "verdict": verdict})

    def workspace(self, task_id):
        task = self.task(task_id)
        if not task:
            return None
        with connect() as c:
            events = []
            for r in c.execute("SELECT * FROM events WHERE task_id=? ORDER BY created_at DESC LIMIT 100", (task_id,)):
                x = dict(r)
                x["payload"] = json.loads(x.pop("payload_json"))
                events.append(x)
        events.reverse()
        return {
            "task": task, "hypotheses": self.hypotheses(task_id), "claims": self.claims(task_id),
            "observations": self.observations(task_id), "evidence": self.evidence(task_id),
            "links": self.links(task_id), "conflicts": self.conflicts(task_id),
            "verifications": self.verifications(task_id), "events": events,
            "causal": causal.snapshot(task_id), "runtime_sessions": self.runtime_sessions(task_id)
        }


store = Store()
causal = CausalWorkspace(store, connect, now, uid)


class CausalNodeInput(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    time_evidence_id: str | None = None
    time_field: str | None = None


class CausalEdgeInput(BaseModel):
    source_key: str
    target_key: str
    mechanism: str = Field(min_length=1, max_length=4000)
    supporting_evidence_ids: list[str] = Field(default_factory=list, max_length=100)
    refuting_evidence_ids: list[str] = Field(default_factory=list, max_length=100)


class CreateChain(BaseModel):
    claim_id: str
    title: str = Field(min_length=1, max_length=200)
    nodes: list[CausalNodeInput] = Field(min_length=2, max_length=40)
    edges: list[CausalEdgeInput] = Field(min_length=1, max_length=80)


class VerificationEngine:
    async def verify(self, task_id, claim_id):
        ws = store.workspace(task_id)
        claim = next((x for x in ws["claims"] if x["id"] == claim_id), None)
        if not claim:
            raise ValueError("Claim not found")
        evidence_map = {e["id"]: e for e in ws["evidence"]}
        links = [x for x in ws["links"] if x["target_type"] == "claim" and x["target_id"] == claim_id]
        links = [x for x in links if evidence_map.get(x["evidence_id"], {}).get("status") == "ACTIVE"]
        linked = [evidence_map[x["evidence_id"]] for x in links]
        support = [x for x in links if x["relation"] == "SUPPORTS"]
        refute = [x for x in links if x["relation"] in {"REFUTES", "CONTRADICTS"}]
        tags = {tag for e in linked for tag in e["quality"].get("tags", [])}
        supporting_ids = {x["evidence_id"] for x in support}
        sources = {e["quality"].get("source") for e in linked if e["id"] in supporting_ids and e["quality"].get("source")}
        root_cause = claim["claim_type"] in {"ROOT_CAUSE", "CAUSAL"}
        checks = [
            {"id":"supporting_evidence","label":"存在支持声明的有效证据",
             "passed":len({x['evidence_id'] for x in support}) >= (2 if root_cause else 1),"detail":f"支持证据 {len(support)} 条"},
            {"id":"source_diversity","label":"证据来源具有一定独立性",
             "passed":len(sources) >= (2 if root_cause else 1),"detail":f"来源 {len(sources)} 个"}
        ]
        if root_cause:
            chains = [c for c in ws["causal"]["chains"] if c["claim_id"] == claim_id]
            chain_results = [causal.verify(task_id, c["id"]) for c in chains]
            checks += [
                {"id":"causal_chain","label":"因果链每个环节均满足证据要求",
                 "passed":bool(chain_results) and all(r["status"] == "SUPPORTED" for r in chain_results),
                 "detail": f"关联因果链 {len(chain_results)} 条，逐环检查支持证据、原始时序和上游依赖"},
                {"id":"counter_evidence","label":"完成主动反证检查",
                 "passed":"counter_evidence" in tags,"detail":"需要保留反证调查结果"},
                {"id":"competing_hypotheses","label":"考虑多个竞争假设",
                 "passed":len(ws["hypotheses"]) >= 2,"detail":f"当前假设 {len(ws['hypotheses'])} 个"}
            ]
        checks.append({"id":"conflict_review","label":"不存在未处理的关键证据冲突",
                       "passed":not any(x["status"]=="UNRESOLVED" for x in ws["conflicts"]),
                       "detail":f"未解决冲突 {sum(x['status']=='UNRESOLVED' for x in ws['conflicts'])} 个"})
        failed = [x for x in checks if not x["passed"]]
        verdict = "CONFLICTED" if any(x["status"]=="UNRESOLVED" for x in ws["conflicts"]) else (
            "CONFLICTED" if root_cause and any(r["status"] == "CONFLICTED" for r in chain_results) else
            "CONFLICTED" if (refute and support) or any(x["relation"] == "CONTRADICTS" for x in links) else "REFUTED" if refute else
            "SUPPORTED" if not failed else "INSUFFICIENT")
        result = {
            "verdict": verdict, "claim_id": claim_id, "claim": claim["statement"],
            "policy_id": "ROOT_CAUSE_V2" if root_cause else "FACT_V1",
            "causal_chain_results": chain_results if root_cause else [],
            "checks": checks, "supporting_evidence_ids":[x["evidence_id"] for x in support],
            "refuting_evidence_ids":[x["evidence_id"] for x in refute],
            "evidence_gaps":[{"requirement_id":x["id"],"question":x["label"],
                              "expected_evidence":x["detail"],"blocking":True} for x in failed],
            "independent_check":{"type":"DETERMINISTIC_RULE_CHECK",
              "note":"规则检查通过表示证据要求满足，不等同于实验性因果证明；尚未执行独立语义审查。"}
        }
        store.save_verification(task_id, claim_id, verdict, result["policy_id"], result)
        if verdict != "SUPPORTED":
            task = store.task(task_id)
            if task["status"] == "COMPLETED":
                store.update_task(task_id, status="NEEDS_REVIEW", summary=None, conclusion=None)
        return result


DEMO = {
    "query_metrics": {
        "summary":"订单服务 P99 从 120ms 升高到 2400ms；请求量和重试率先上升，数据库 CPU 随后升高。",
        "raw":{"time_window":"09:00-09:10","p99_latency_ms":{"baseline":120,"current":2400},
               "request_rate_multiplier":5,"retry_rate_multiplier":8,"retry_spike_at":"09:02",
               "db_cpu_percent":95,"db_cpu_spike_at":"09:04",
               "event_times":{"upstream_timeout":"2026-11-27T09:01:55+08:00","retry_spike":"2026-11-27T09:02:11+08:00",
                              "db_saturation":"2026-11-27T09:04:03+08:00","latency_spike":"2026-11-27T09:04:20+08:00"}},
        "tags":["symptom","traffic_spike","retry_spike","db_cpu","temporal"]},
    "query_traces": {
        "summary":"Trace 显示重试请求放大，数据库等待时间上升发生在重试率上升之后。",
        "raw":{"trace_sample_count":120,"retry_attempts_p95":8,"db_wait_ms_p95":1650,
               "app_queue_wait_ms_p95":180,"retry_spike_at":"09:02","db_wait_spike_at":"09:04"},
        "tags":["trace","temporal","retry_to_db_wait","causal_path"]},
    "query_logs": {
        "summary":"应用日志出现上游超时后的连续重试记录，数据库慢查询告警晚于重试日志。",
        "raw":{"retry_log_count":1842,"upstream_timeout_count":231,"first_retry_log_at":"09:02:11",
               "first_db_slow_query_alert_at":"09:04:03",
               "sample":["upstream timeout; retry attempt=1","upstream timeout; retry attempt=2",
                         "database query latency elevated"]},
        "tags":["logs","retry_logs","temporal","source_diversity"]},
    "check_counter_evidence": {
        "summary":"反证检查：故障前数据库指标正常；重试率先升高，数据库 CPU 后升高，削弱“数据库是最初根因”的假设。",
        "raw":{"db_cpu_at_09_00":32,"retry_rate_at_09_00":1,"retry_rate_at_09_02":8,
               "db_cpu_at_09_04":95,"non_retry_control_path_latency_ms":140,
               "interpretation":"retry amplification is upstream of database saturation"},
        "tags":["counter_evidence","temporal","alternative_checked"]}
}


class ToolRegistry:
    def schemas(self):
        def tool(name, description, props=None, required=None):
            return {"type":"function","function":{"name":name,"description":description,
                "parameters":{"type":"object","properties":props or {},"required":required or [],
                              "additionalProperties":False}}}
        chain_schema = CreateChain.model_json_schema()
        return [
            tool("query_metrics","只读查询监控指标。"),
            tool("query_traces","只读查询分布式 Trace。"),
            tool("query_logs","只读查询应用日志。"),
            tool("check_counter_evidence","主动寻找能够削弱当前假设的反面证据。"),
            tool("create_hypotheses","创建多个竞争假设。",{"hypotheses":{"type":"array","items":{"type":"object",
                "properties":{"code":{"type":"string"},"title":{"type":"string"},"description":{"type":"string"}},
                "required":["title","description"]}}},["hypotheses"]),
            tool("create_claim","创建需要验证的声明。",{"title":{"type":"string"},"statement":{"type":"string"},
                "claim_type":{"type":"string","enum":["FACT","STATE","COMPARISON","RELATION","TEMPORAL","CAUSAL","ROOT_CAUSE","ACTION_RESULT"]}},
                ["title","statement","claim_type"]),
            {"type":"function","function":{"name":"create_causal_chain", "description":"为因果或根因声明创建结构化因果链；每个事件的时间需引用原始观测中的带日期时区时间字段；每个环节记录机制、支持与反驳证据。", "parameters":chain_schema}},
            tool("verify_causal_chain","逐环检查因果链的证据、实际时序、反证和上游依赖。", {"chain_id":{"type":"string"}}, ["chain_id"]),
            tool("link_evidence","将证据关联到假设、声明或因果环节。",{"evidence_ids":{"type":"array","items":{"type":"string"}},
                "target_type":{"type":"string","enum":["claim","hypothesis","causal_edge"]},"target_id":{"type":"string"},
                "relation":{"type":"string","enum":["SUPPORTS","REFUTES","CONTRADICTS"]},
                "rationale":{"type":"string"}},["evidence_ids","target_type","target_id","relation","rationale"]),
            tool("verify_claim","调用验证引擎验证声明。",{"claim_id":{"type":"string"}},["claim_id"]),
            tool("finish_task","申请结束任务；证据不足时必须明确说明。",{"summary":{"type":"string"},
                "conclusion":{"type":"string"}},["summary","conclusion"])
        ]

    async def execute(self, task_id, name, args):
        if name in DEMO:
            d = DEMO[name]
            result = store.observation(task_id, name, d["summary"], d["raw"], d["tags"])
            return {"ok":True, **result}
        if name == "create_hypotheses":
            items = args.get("hypotheses", [])
            if not items: raise ValueError("hypotheses cannot be empty")
            return {"ok":True,"hypotheses":store.create_hypotheses(task_id, items)}
        if name == "create_claim":
            return {"ok":True,"claim":store.create_claim(task_id,args["title"],args["statement"],args.get("claim_type","FACT"))}
        if name == "create_causal_chain":
            return {"ok": True, "chain": causal.create(task_id, CreateChain.model_validate(args).model_dump())}
        if name == "verify_causal_chain":
            return {"ok": True, "verification": causal.verify(task_id, args["chain_id"])}
        if name == "link_evidence":
            links = store.link_evidence(task_id,args["evidence_ids"],args["target_type"],args["target_id"],
                                        args["relation"],args.get("rationale",""))
            return {"ok":True,"created_links":len(links)}
        if name == "verify_claim":
            return {"ok":True,"verification":await verifier.verify(task_id,args["claim_id"])}
        if name == "finish_task":
            return {"ok":True,"finish_requested":True,**args}
        raise ValueError(f"Unsupported tool: {name}")


class DemoStepRuntime(StepRuntime):
    async def next_action(self, task, ws, tools):
        done = {x["tool_name"] for x in ws["observations"]}
        if "query_metrics" not in done: return {"name":"query_metrics","arguments":{},"reason":"确认故障现象"}
        if not ws["hypotheses"]:
            return {"name":"create_hypotheses","arguments":{"hypotheses":[
                {"code":"H001","title":"数据库资源饱和是最初根因","description":"数据库 CPU 和等待升高直接导致接口延迟。"},
                {"code":"H002","title":"上游超时引发重试风暴","description":"上游超时导致请求重试放大，继而增加数据库负载。"},
                {"code":"H003","title":"应用线程池耗尽","description":"应用线程池排队是接口延迟的主要原因。"}]},
                "reason":"建立竞争假设"}
        for name, reason in [
            ("query_traces","检查调用链和时间关系"),
            ("query_logs","从日志来源交叉验证"),
            ("check_counter_evidence","主动寻找反证")
        ]:
            if name not in done: return {"name":name,"arguments":{},"reason":reason}
        if not ws["claims"]:
            return {"name":"create_claim","arguments":{
                "title":"重试风暴是订单服务延迟升高的主要触发因素",
                "statement":"上游超时引发的请求重试放大先于数据库资源饱和，并通过增加数据库负载导致订单服务 P99 延迟升高。",
                "claim_type":"ROOT_CAUSE"},"reason":"形成可验证的根因声明"}
        claim = ws["claims"][0]
        if not any(c["claim_id"] == claim["id"] for c in ws["causal"]["chains"]):
            by_tool = {o["tool_name"]: next(e["id"] for e in ws["evidence"] if e["observation_id"] == o["id"]) for o in ws["observations"]}
            metrics = by_tool["query_metrics"]
            # Older demo observations have no event_times. Acquire a fresh, traceable observation.
            if not any(o["tool_name"] == "query_metrics" and "event_times" in o["raw"] for o in ws["observations"]):
                return {"name":"query_metrics", "arguments":{}, "reason":"补充原始事件时间以建立因果链"}
            keys = ["upstream_timeout", "retry_spike", "db_saturation", "latency_spike"]
            titles = ["上游超时", "请求重试放大", "数据库资源饱和", "订单服务 P99 延迟升高"]
            mechanisms = ["上游调用超时触发重试，日志记录连续重试请求。", "重试放大增加数据库请求压力，Trace 显示数据库等待随后上升。", "数据库资源饱和及等待增加，抬高订单请求的端到端延迟。"]
            supports = [[by_tool["query_logs"], metrics], [by_tool["query_traces"], metrics, by_tool["check_counter_evidence"]], [by_tool["query_traces"], metrics]]
            return {"name": "create_causal_chain", "arguments": {
                "claim_id": claim["id"], "title": "上游超时到订单服务延迟的因果链",
                "nodes": [{"key": k, "title": title, "time_evidence_id": metrics, "time_field": f"event_times.{k}"} for k, title in zip(keys, titles)],
                "edges": [{"source_key": keys[i], "target_key": keys[i+1], "mechanism": mechanisms[i], "supporting_evidence_ids": supports[i]} for i in range(3)]},
                "reason": "建立逐环可追溯的因果链"}
        claim_links = [x for x in ws["links"] if x["target_type"]=="claim" and x["target_id"]==claim["id"]]
        if not claim_links:
            return {"name":"link_evidence","arguments":{"evidence_ids":[x["id"] for x in ws["evidence"]],
                "target_type":"claim","target_id":claim["id"],"relation":"SUPPORTS",
                "rationale":"关联指标、Trace、日志和反证结果"},"reason":"建立声明证据链"}
        counter = next((e for e in ws["evidence"] if "counter_evidence" in e["quality"]["tags"]),None)
        h1 = next((h for h in ws["hypotheses"] if h["code"]=="H001"),None)
        h2 = next((h for h in ws["hypotheses"] if h["code"]=="H002"),None)
        if counter and h1 and not any(x["evidence_id"]==counter["id"] and x["target_id"]==h1["id"] for x in ws["links"]):
            return {"name":"link_evidence","arguments":{"evidence_ids":[counter["id"],],"target_type":"hypothesis",
                "target_id":h1["id"],"relation":"REFUTES","rationale":"数据库 CPU 升高晚于重试率升高"},
                "reason":"用反证削弱数据库原始根因假设"}
        if counter and h2 and not any(x["evidence_id"]==counter["id"] and x["target_id"]==h2["id"] for x in ws["links"]):
            return {"name":"link_evidence","arguments":{"evidence_ids":[counter["id"]],"target_type":"hypothesis",
                "target_id":h2["id"],"relation":"SUPPORTS","rationale":"时序支持重试放大先于数据库饱和"},
                "reason":"比较竞争假设"}
        if claim["status"] not in {"SUPPORTED", "REFUTED"}:
            return {"name":"verify_claim","arguments":{"claim_id":claim["id"]},"reason":"执行根因验证"}
        return {"name":"finish_task","arguments":{
            "summary":"完成指标、Trace、日志和反证调查，并比较了三个竞争假设。",
            "conclusion":"在本地模拟场景中，证据更支持上游超时引发重试风暴。重试放大先于数据库 CPU 和等待时间升高；数据库饱和更像是下游结果，而非最初触发因素。此结论仅用于验证平台闭环，不代表真实生产环境诊断。"},
            "reason":"申请结束任务"}


class OpenAICompatibleStepRuntime(StepRuntime):
    async def next_action(self, task, ws, tools):
        if not LLM_CONFIGURED:
            raise RuntimeError("未配置 OPENAI_API_KEY 和 OPENAI_MODEL，请使用 Demo 模式或填写 .env。")
        context = {
            "task":{"title":task["title"],"question":task["question"]},
            "hypotheses":ws["hypotheses"],"claims":ws["claims"],
            "observations":ws["observations"],"evidence":ws["evidence"],
            "evidence_links":ws["links"],"verification_records":ws["verifications"],
            "unresolved_conflicts":ws["conflicts"],
            "causal_workspace": ws["causal"]
        }
        messages = [
            {"role":"system","content":"""你是证据驱动调查智能体。平台控制外层 Agent Loop，你每轮只调用一个工具。
事实必须来自工具证据；复杂问题先提出至少两个竞争假设；主动调用 check_counter_evidence；
创建 Claim 后显式关联 Evidence；根因声明必须调用 verify_claim；
CAUSAL 和 ROOT_CAUSE 声明必须先调用 create_causal_chain 建立结构化因果链；
事件时间须引用原始观测的 ISO 8601 日期时区字段，不能编造时间；每条因果环节单独关联证据并解释机制；
通过 link_evidence 可以补充因果环节的支持或反证；verify_claim 会自动逐环复核因果链；
验证不足时继续调查；只允许只读工具，不得尝试生产写操作；
不要凭空宣称任务完成。证据不足时可以申请阶段性结束，但必须说明不确定性。"""},
            {"role":"user","content":"当前任务和 Evidence Workspace：\\n"+json.dumps(context,ensure_ascii=False,default=str)}
        ]
        payload = {"model":OPENAI_MODEL,"messages":messages,"tools":tools.schemas(),
                   "tool_choice":"auto","temperature":0.2}
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(OPENAI_BASE_URL+"/chat/completions",
                headers={"Authorization":f"Bearer {OPENAI_API_KEY}"},json=payload)
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
        calls = message.get("tool_calls") or []
        if not calls:
            return {"name":"finish_task","arguments":{"summary":"模型未返回工具调用。","conclusion":message.get("content") or "未形成可验证结论。"},"reason":"模型返回文本"}
        fn = calls[0]["function"]
        args = fn.get("arguments","{}")
        if isinstance(args,str): args=json.loads(args)
        return {"name":fn["name"],"arguments":args,"reason":"模型根据当前证据状态自主选择"}


class CompletionPolicy:
    def check(self, ws):
        if not ws["claims"]:
            return {"allowed":False,"reason":"尚未形成可验证声明","gaps":["创建至少一个 Claim"]}
        critical = [c for c in ws["claims"] if c["claim_type"] in {"ROOT_CAUSE","CAUSAL"}]
        unresolved = [c for c in critical if c["status"] not in {"SUPPORTED","REFUTED"}]
        unsupported_chains = [c for c in critical if c["status"] == "SUPPORTED" and (
            not any(chain["claim_id"] == c["id"] for chain in ws["causal"]["chains"]) or
            any(chain["status"] != "SUPPORTED" for chain in ws["causal"]["chains"] if chain["claim_id"] == c["id"]))]
        unresolved += unsupported_chains
        if unresolved:
            return {"allowed":False,"reason":"关键根因声明尚未通过验证",
                    "gaps":[f"{c['title']} 当前状态为 {c['status']}" for c in unresolved]}
        if not any(c["status"] in {"SUPPORTED","REFUTED"} for c in ws["claims"]):
            return {"allowed":False,"reason":"没有已验证声明","gaps":["至少需要一个已验证声明"]}
        return {"allowed":True,"reason":"完成条件满足","gaps":[]}


def opencode_settings():
    return OpenCodeSettings(base_url=OPENCODE_BASE_URL, directory=OPENCODE_DIRECTORY,
                            username=OPENCODE_USERNAME, password=OPENCODE_PASSWORD,
                            model=OPENCODE_MODEL, agent=OPENCODE_AGENT, timeout=OPENCODE_TIMEOUT)


def create_runtime(mode):
    if mode == "demo":
        return DemoStepRuntime()
    if mode == "llm":
        return OpenAICompatibleStepRuntime()
    if mode == "opencode":
        return OpenCodeRuntime(opencode_settings(), on_session=store.open_runtime_session,
                               on_event=store.event, on_close=store.close_runtime_session)
    raise ValueError("不支持的 Runtime")


class AgentLoop:
    def __init__(self):
        self._active = set()
        self._decisions = {}

    def request_stop(self, task_id):
        decision = self._decisions.get(task_id)
        if decision:
            decision.cancel()

    async def run(self, task_id):
        if task_id in self._active:
            return
        task = store.task(task_id)
        if not task: return
        self._active.add(task_id)
        store.update_task(task_id,status="RUNNING",error=None,stop_requested=0)
        store.event(task_id,"RUN_STARTED","Agent Loop 已启动",{"mode":task["mode"]})
        tools = ToolRegistry()
        runtime = None
        completion = CompletionPolicy()
        try:
            runtime = create_runtime(task["mode"])
            for turn in range(MAX_AGENT_TURNS):
                current = store.task(task_id)
                if current["stop_requested"]:
                    store.update_task(task_id,status="CANCELLED")
                    store.event(task_id,"RUN_CANCELLED","任务已停止")
                    return
                ws = store.workspace(task_id)
                decision = asyncio.create_task(runtime.next_action(current,ws,tools))
                self._decisions[task_id] = decision
                try:
                    action = await decision
                except OpenCodeActionError as exc:
                    store.event(task_id, "ACTION_REJECTED", "模型动作未通过校验，返回修正反馈",
                                {"stage": "decision", "error": str(exc)})
                    continue
                finally:
                    self._decisions.pop(task_id, None)
                if store.task(task_id)["stop_requested"]:
                    store.update_task(task_id, status="CANCELLED")
                    store.event(task_id, "RUN_CANCELLED", "任务已停止，未执行返回的动作")
                    return
                name,args = action["name"],action.get("arguments",{})
                store.event(task_id,"AGENT_DECISION",f"第 {turn+1} 轮：{action.get('reason',name)}",
                            {"tool":name,"arguments":args})
                try:
                    result = await tools.execute(task_id,name,args)
                except ValueError as exc:
                    store.event(task_id, "ACTION_REJECTED", "工具参数被拒绝，返回修正反馈",
                                {"stage": "tool", "tool": name, "arguments": args, "error": str(exc)})
                    continue
                if name=="finish_task" or result.get("finish_requested"):
                    gate = completion.check(store.workspace(task_id))
                    if gate["allowed"]:
                        store.update_task(task_id,status="COMPLETED",summary=result.get("summary",""),
                                          conclusion=result.get("conclusion",""))
                        store.event(task_id,"TASK_COMPLETED","任务满足完成条件",gate)
                        return
                    store.event(task_id,"COMPLETION_BLOCKED",gate["reason"],gate)
                    continue
                store.event(task_id,"TOOL_COMPLETED",f"工具执行完成：{name}",{"tool":name,"result":result})
            store.update_task(task_id,status="INCONCLUSIVE",summary="达到最大推理轮数，输出阶段性结果。",
                              conclusion="未满足完整完成条件，请检查验证记录和证据缺口。")
            store.event(task_id,"TURN_BUDGET_EXHAUSTED","达到最大 Agent Loop 轮数")
        except asyncio.CancelledError:
            store.update_task(task_id, status="CANCELLED")
            store.event(task_id, "RUN_CANCELLED", "调查已取消，当前模型请求已中断")
        except Exception as exc:
            store.update_task(task_id,status="FAILED",error=str(exc))
            store.event(task_id,"RUN_FAILED",f"执行失败：{exc}",{"error":str(exc)})
        finally:
            try:
                if runtime:
                    await runtime.close()
            finally:
                self._decisions.pop(task_id, None)
                self._active.discard(task_id)


agent_loop = AgentLoop()
verifier = VerificationEngine()


class CreateTask(BaseModel):
    title: str = Field(min_length=1,max_length=160)
    question: str = Field(min_length=5,max_length=4000)
    mode: str = "demo"


class EvidenceState(BaseModel):
    status: Literal["ACTIVE", "RETRACTED"]
    reason: str = Field(min_length=1, max_length=1000)


class LinkEvidence(BaseModel):
    evidence_ids: list[str] = Field(min_length=1, max_length=100)
    target_type: Literal["claim", "hypothesis", "causal_edge"]
    target_id: str
    relation: Literal["SUPPORTS", "REFUTES", "CONTRADICTS"]
    rationale: str = Field(min_length=1, max_length=4000)


@app.on_event("startup")
def startup():
    init_db()


@app.get("/")
def home():
    return FileResponse(APP_DIR/"templates"/"index.html")


@app.get("/api/health")
def health():
    return {"status":"ok","llm_configured":LLM_CONFIGURED,"opencode_configured":OPENCODE_CONFIGURED,
            "default_mode":"llm" if LLM_CONFIGURED else "demo"}


@app.get("/api/config")
def config():
    return {"llm_configured":LLM_CONFIGURED,"model":OPENAI_MODEL if LLM_CONFIGURED else None,
            "opencode_configured":OPENCODE_CONFIGURED,"opencode_model":OPENCODE_MODEL or None,
            "write_actions_enabled":False}


@app.get("/api/runtimes/opencode/health")
async def opencode_health():
    if not OPENCODE_CONFIGURED:
        return {"configured": False, "reachable": False, "error": "请在 .env 配置 OPENCODE_BASE_URL"}
    runtime = None
    try:
        runtime = OpenCodeRuntime(opencode_settings())
        return {"configured": True, **await runtime.probe()}
    except OpenCodeError as exc:
        return {"configured": True, "reachable": False, "error": str(exc)}
    finally:
        if runtime:
            await runtime.close()


@app.get("/api/tasks")
def list_tasks():
    return store.tasks()


@app.post("/api/tasks")
async def create_task(req: CreateTask):
    if req.mode not in {"demo","llm","opencode"}: raise HTTPException(400,"mode must be demo, llm or opencode")
    if req.mode=="llm" and not LLM_CONFIGURED:
        raise HTTPException(400,"未配置模型，请填写 .env，或使用 Demo 模式。")
    if req.mode == "opencode":
        health = await opencode_health()
        if not health["reachable"]:
            raise HTTPException(400, health["error"])
    return store.create_task(req.title.strip(),req.question.strip(),req.mode)


@app.post("/api/tasks/{task_id}/run")
async def run_task(task_id: str, background_tasks: BackgroundTasks):
    task=store.task(task_id)
    if not task: raise HTTPException(404,"task not found")
    if task["status"]=="RUNNING": return {"ok":True,"message":"already running"}
    background_tasks.add_task(agent_loop.run,task_id)
    return {"ok":True,"message":"scheduled"}


@app.post("/api/tasks/{task_id}/stop")
async def stop_task(task_id: str):
    if not store.task(task_id): raise HTTPException(404,"task not found")
    store.update_task(task_id,stop_requested=1)
    store.event(task_id,"STOP_REQUESTED","收到停止请求")
    agent_loop.request_stop(task_id)
    return {"ok":True}


@app.get("/api/tasks/{task_id}")
def task_detail(task_id: str):
    ws=store.workspace(task_id)
    if not ws: raise HTTPException(404,"task not found")
    ws["graph"] = evidence_graph(ws)
    return ws


@app.post("/api/tasks/{task_id}/verify/{claim_id}")
async def verify_claim(task_id: str,claim_id: str):
    if not store.task(task_id): raise HTTPException(404,"task not found")
    try: return await verifier.verify(task_id,claim_id)
    except ValueError as exc: raise HTTPException(404,str(exc))


@app.get("/api/tasks/{task_id}/graph")
def graph(task_id: str):
    ws = store.workspace(task_id)
    if not ws:
        raise HTTPException(404, "任务不存在")
    return evidence_graph(ws)


@app.post("/api/tasks/{task_id}/causal-chains")
def create_causal_chain(task_id: str, req: CreateChain):
    try:
        return causal.create(task_id, req.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/tasks/{task_id}/causal-chains/{chain_id}/verify")
async def verify_causal_chain(task_id: str, chain_id: str):
    chain = next((c for c in causal.snapshot(task_id)["chains"] if c["id"] == chain_id), None)
    if not chain:
        raise HTTPException(404, "因果链不存在")
    return await verifier.verify(task_id, chain["claim_id"])


@app.post("/api/tasks/{task_id}/evidence-links")
def link_task_evidence(task_id: str, req: LinkEvidence):
    try:
        ids = store.link_evidence(task_id, **req.model_dump())
        return {"ok": True, "link_ids": ids}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.patch("/api/tasks/{task_id}/evidence/{evidence_id}")
def update_evidence_state(task_id: str, evidence_id: str, req: EvidenceState):
    if not req.reason.strip():
        raise HTTPException(400, "请填写变更原因")
    with connect() as c:
        row = c.execute("SELECT * FROM evidence WHERE id=? AND task_id=?", (evidence_id, task_id)).fetchone()
        if not row:
            raise HTTPException(404, "证据不存在")
        if row["status"] == req.status:
            return {"ok": True, "changed": False}
        c.execute("UPDATE evidence SET status=? WHERE id=? AND task_id=?", (req.status, evidence_id, task_id))
        c.execute("UPDATE hypotheses SET status='INVESTIGATING',updated_at=? WHERE task_id=? AND id IN "
                  "(SELECT target_id FROM evidence_links WHERE task_id=? AND evidence_id=? AND target_type='hypothesis')",
                  (now(), task_id, task_id, evidence_id))
    causal.invalidate(task_id, evidence_ids={evidence_id}, reason=req.reason.strip())
    store.event(task_id, "EVIDENCE_STATUS_CHANGED", f"证据状态变更为 {req.status}：{req.reason.strip()}",
                {"evidence_id": evidence_id, "previous_status": row["status"], "status": req.status})
    return {"ok": True, "changed": True}
