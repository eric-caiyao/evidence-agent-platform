"""Run an opt-in real OpenCode investigation; this may incur model usage."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import main
from app.opencode_runtime import OpenCodeRuntime


async def smoke():
    main.init_db()
    probe = OpenCodeRuntime(main.opencode_settings())
    try:
        print('Connection:', json.dumps(await probe.probe(), ensure_ascii=False), flush=True)
    finally:
        await probe.close()
    task = main.store.create_task('OpenCode 实机接入验证',
        '调查订单服务 P99 延迟升高的根因。比较竞争假设、收集指标、Trace、日志与反证，建立逐环有证据和原始时间来源的因果链，验证根因并说明模拟数据边界。', 'opencode')
    print('Task:', task['id'], flush=True)
    await main.agent_loop.run(task['id'])
    ws = main.store.workspace(task['id'])
    report = {
        'task_id': task['id'], 'task_status': ws['task']['status'],
        'hypotheses': len(ws['hypotheses']), 'evidence': len(ws['evidence']),
        'chains': len(ws['causal']['chains']), 'causal_edges': len(ws['causal']['edges']),
        'edge_statuses': [e['status'] for e in ws['causal']['edges']],
        'claim_statuses': [c['status'] for c in ws['claims']],
        'runtime_sessions': [{k: r[k] for k in ('session_id', 'version', 'agent', 'status')} for r in ws['runtime_sessions']],
        'actions': [e['payload']['tool'] for e in ws['events'] if e['event_type'] == 'AGENT_DECISION'],
        'error': ws['task']['error'],
    }
    target = ROOT / 'data' / 'opencode-smoke-result.json'
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
    if ws['task']['status'] != 'COMPLETED':
        raise SystemExit('Live investigation did not complete; inspect the task timeline and evidence gaps.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True, help='Explicitly invoke the configured real model')
    parser.parse_args()
    asyncio.run(smoke())
