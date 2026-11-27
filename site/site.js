'use strict';
const $=id=>document.getElementById(id);
const escapeHtml=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const sourceNames={query_metrics:'监控指标',query_traces:'分布式 Trace',query_logs:'应用日志',check_counter_evidence:'主动反证'};
let demo=null,selectedStep=0,selectedEvidence='query_metrics',retracted=false;
function renderChain(){
  $('chainStatus').className='pill '+(retracted?'stale':'supported');
  $('chainStatus').textContent=retracted?'待复核':'逐环证据满足';
  const nodes=new Map(demo.nodes.map(n=>[n.id,n]));
  $('demoChain').innerHTML=demo.nodes.map((n,i)=>{
    const event=`<div class="event-node"><b>${escapeHtml(n.title)}</b><small>${escapeHtml(n.occurred_at.slice(11,19))} · UTC+08:00</small></div>`;
    const step=demo.edges.findIndex(e=>e.source===n.id&&e.target===demo.nodes[i+1]?.id);
    return event+(step<0?'':`<div class="step-connector"><button type="button" class="step-button ${step===selectedStep?'selected':''} ${retracted?'pending':''}" data-step="${step}" aria-pressed="${step===selectedStep}" aria-label="查看${escapeHtml(nodes.get(demo.edges[step].source).title)}到${escapeHtml(nodes.get(demo.edges[step].target).title)}的证据"><b>因果环节 ${step+1}</b><span>${retracted?'待复核':'✓ 证据满足'}</span></button></div>`);
  }).join('');
  $('demoChain').querySelectorAll('[data-step]').forEach(button=>button.onclick=()=>{selectedStep=Number(button.dataset.step);renderChain();renderStep();$('demoChain').querySelector(`[data-step="${selectedStep}"]`)?.focus({preventScroll:true});});
}
function renderStep(){
  const edge=demo.edges[selectedStep],a=demo.nodes.find(n=>n.id===edge.source),b=demo.nodes.find(n=>n.id===edge.target);
  const checks=retracted?[
    {passed:false,label:'时间证据已撤回',detail:'原因与结果的原始时序来源需要重新核验。'},
    {passed:false,label:'环节和下游依赖进入待复核',detail:'保留历史记录，撤下当前结论，等待重新验证。'}
  ]:edge.checks;
  $('stepInspector').innerHTML=`<div class="eyebrow">CAUSAL LINK / ${selectedStep+1}</div><h3>${escapeHtml(a.title)} → ${escapeHtml(b.title)}</h3><p>${escapeHtml(edge.mechanism)}</p><h4>支持证据</h4><div>${edge.evidence_ids.map(id=>`<button class="evidence-pill ${retracted&&id==='query_metrics'?'retracted':''}" type="button" data-source="${escapeHtml(id)}">${escapeHtml(sourceNames[id]||id)}</button>`).join('')}</div><h4>${retracted?'依赖变化（交互示意）':'平台导出的逐环检查'}</h4>${checks.map(c=>`<div class="check ${c.passed?'':'fail'}"><span>${c.passed?'✓':'!'}</span><div><b>${escapeHtml(c.label)}</b><small>${escapeHtml(c.detail)}</small></div></div>`).join('')}`;
  $('stepInspector').querySelectorAll('[data-source]').forEach(button=>button.onclick=()=>{selectedEvidence=button.dataset.source;renderEvidence();$('evidenceContent').focus({preventScroll:true});$('evidenceContent').scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'auto':'smooth',block:'center'});});
}
function renderEvidence(){
  $('evidenceTabs').innerHTML=demo.evidence.map(e=>`<button type="button" role="tab" id="source-${escapeHtml(e.id)}" aria-controls="evidenceContent" aria-selected="${selectedEvidence===e.id}" class="evidence-tab" data-evidence="${escapeHtml(e.id)}">${escapeHtml(sourceNames[e.id]||e.id)}</button>`).join('');
  const e=demo.evidence.find(e=>e.id===selectedEvidence);
  $('evidenceContent').setAttribute('aria-labelledby','source-'+e.id);
  $('evidenceContent').innerHTML=`<h4>${escapeHtml(sourceNames[e.id]||e.id)} <span class="pill ${retracted&&e.id==='query_metrics'?'stale':'supported'}">${retracted&&e.id==='query_metrics'?'已撤回（示意）':'模拟观测'}</span></h4><p>${escapeHtml(e.title)}</p><pre>${escapeHtml(JSON.stringify(e.raw,null,2))}</pre>`;
  $('evidenceTabs').querySelectorAll('[data-evidence]').forEach(button=>button.onclick=()=>{selectedEvidence=button.dataset.evidence;renderEvidence();$('source-'+selectedEvidence)?.focus({preventScroll:true});});
}
function renderConclusion(){
  $('conclusion').classList.toggle('pending',retracted);
  $('conclusion').innerHTML=retracted?'<span class="conclusion-label">结论待复核</span><p>时序证据已撤回。依赖这条证据的三个因果环节与根因声明进入待复核，旧结论不再作为当前有效结果展示。恢复证据并重新验证后，才能重新生成结论。</p>':`<span class="conclusion-label">当前结论</span><p>${escapeHtml(demo.conclusion)}</p>`;
  $('retract').textContent=retracted?'恢复并复核（演示）':'撤回时序证据';
}
$('retract').onclick=()=>{retracted=!retracted;renderChain();renderStep();renderEvidence();renderConclusion();};
$('copy').onclick=async()=>{try{await navigator.clipboard.writeText($('startCommand').textContent);$('copy').textContent='已复制';setTimeout(()=>$('copy').textContent='复制命令',1800);}catch{$('copy').textContent='请选中命令复制';}};
fetch('./demo.json').then(response=>{if(!response.ok)throw Error('fixture');return response.json();}).then(data=>{if(!data.simulated||!Array.isArray(data.edges)||data.edges.length!==3)throw Error('fixture');demo=data;renderChain();renderStep();renderEvidence();renderConclusion();$('retract').disabled=false;}).catch(()=>{$('chainStatus').textContent='演示暂未加载';$('demoChain').innerHTML='<p class="error">模拟数据暂时无法加载，请刷新页面，或到 GitHub 查看完整演示说明。</p>';$('conclusion').innerHTML='<span class="conclusion-label">本地体验</span><p>你仍可以按下方步骤启动平台，运行内置模拟调查。</p>';});
