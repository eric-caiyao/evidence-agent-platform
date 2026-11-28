const $=id=>document.getElementById(id);
let selected=null, timer=null, tasks=[];
function esc(v){return String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function toast(msg){$("toast").textContent=msg;$("toast").classList.remove("hide");setTimeout(()=>$("toast").classList.add("hide"),2600);}
async function api(url,opt={}){const r=await fetch(url,{headers:{"Content-Type":"application/json"},...opt});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(typeof d.detail==="string"?d.detail:JSON.stringify(d.detail||r.statusText));return d;}
const statusName=s=>({CREATED:"待运行",RUNNING:"执行中",COMPLETED:"已完成",INCONCLUSIVE:"结论不充分",FAILED:"执行失败",CANCELLED:"已停止",NEEDS_REVIEW:"待复核"}[s]||s);
async function loadTasks(){
  tasks=await api("/api/tasks");$("taskCount").textContent=tasks.length;
  $("taskList").innerHTML=tasks.length?tasks.map(t=>`<button class="task-item ${t.id===selected?"selected":""}" data-id="${esc(t.id)}"><b>${esc(t.title)}</b><small>${esc(t.question.slice(0,65))}${t.question.length>65?"…":""}</small><div class="task-meta"><span class="status ${esc(t.status)}">${statusName(t.status)}</span><small>${esc(t.mode.toUpperCase())}</small></div></button>`).join(""):`<div class="empty">还没有任务，创建一个开始体验。</div>`;
  document.querySelectorAll(".task-item").forEach(x=>x.onclick=()=>selectTask(x.dataset.id));
  $("statTotal").textContent=tasks.length;$("statRunning").textContent=tasks.filter(t=>t.status==="RUNNING").length;$("statCompleted").textContent=tasks.filter(t=>t.status==="COMPLETED").length;
}
async function selectTask(id){selected=id;await loadTasks();await detail(id);}
function renderEvidence(items,links,workspace){
  const names={};
  (workspace.hypotheses||[]).forEach(x=>names[x.id]=x.code+" "+x.title);
  (workspace.claims||[]).forEach(x=>names[x.id]=x.title);
  const evidenceHtml=items.length?items.map(e=>`<div class="evidence-card"><div><div class="evidence-id">${esc(e.id)}</div><span class="tag">${esc(e.status)}</span></div><div><b>${esc(e.title)}</b><p>${esc(e.content)}</p><span class="tag">${esc((e.quality.tags||[]).join(" · "))}</span></div><details><summary>来源与质量信息</summary><pre>${esc(JSON.stringify(e.quality,null,2))}</pre></details></div>`).join(""):`<div class="empty">暂无证据</div>`;
  const relationHtml=(links||[]).length?`<div class="block-title">证据关联关系</div>`+links.map(l=>`<div class="check-row"><span>↳</span><div><strong>${esc(l.evidence_id)} → ${esc(names[l.target_id]||l.target_id)}</strong><small>${esc(l.relation)} · ${esc(l.rationale)}</small></div></div>`).join(""):`<div class="muted">尚无显式证据关联</div>`;
  $("evidenceList").innerHTML=evidenceHtml+relationHtml;
}
function renderVerifications(items){
  $("verificationList").innerHTML=items.length?items.slice().reverse().map(v=>{const r=v.result||{};return `<div class="verify-card"><div class="block-title">判定结果 <span class="tag ${esc(v.verdict)}">${esc(v.verdict)}</span></div><div class="muted">Policy: ${esc(v.policy_id)} · ${esc(v.created_at)}</div>${(r.checks||[]).map(c=>`<div class="check-row"><span>${c.passed?"✓":"!"}</span><div><strong>${esc(c.label)}</strong><small>${esc(c.detail)}</small></div></div>`).join("")}${(r.evidence_gaps||[]).length?`<div class="gap-box"><b>证据缺口</b>${r.evidence_gaps.map(g=>`<p>• ${esc(g.question)}：${esc(g.expected_evidence)}</p>`).join("")}</div>`:""}<p class="muted">${esc(r.independent_check?.note||"")}</p></div>`}).join(""):`<div class="empty">还没有验证记录</div>`;
}
async function detail(id){
  const w=await api(`/api/tasks/${id}`),t=w.task;if(selected!==id)return;
  $("emptyDetail").classList.add("hide");$("taskDetail").classList.remove("hide");
  $("detailTitle").textContent=t.title;$("detailQuestion").textContent=t.question;
  $("detailStatus").textContent=statusName(t.status);$("detailStatus").className=`status ${t.status}`;
  $("stopBtn").classList.toggle("hide",t.status!=="RUNNING");
  const session=(w.runtime_sessions||[]).at(-1);
  $("runtimeInfo").textContent=session?`OpenCode ${session.version} · ${session.session_id} · ${session.status} · 仅生成下一步动作，平台执行工具`:'';
  $("miniStats").innerHTML=[["假设",w.hypotheses.length],["声明",w.claims.length],["证据",w.evidence.length],["验证",w.verifications.length]].map(x=>`<div class="mini"><span>${x[0]}</span><b>${x[1]}</b></div>`).join("");
  $("hypCount").textContent=w.hypotheses.length;
  $("hypotheses").innerHTML=w.hypotheses.length?w.hypotheses.map(h=>`<div class="hyp-card"><b>${esc(h.code)} · ${esc(h.title)}</b><p>${esc(h.description)}</p><span class="tag">${esc(h.status)}</span></div>`).join(""):`<div class="empty">Agent 尚未提出假设</div>`;
  $("claims").innerHTML=w.claims.length?w.claims.map(c=>`<div class="claim-card"><b>${esc(c.title)}</b><p>${esc(c.statement)}</p><span class="tag ${esc(c.status)}">${esc(c.status)}</span> <button class="btn ghost" data-verify-claim="${esc(c.id)}">重新验证</button></div>`).join(""):`<div class="empty">尚未形成声明</div>`;
  $("conclusion").textContent=t.conclusion||t.summary||(t.status==="NEEDS_REVIEW"?"证据要求或依赖关系已变化，原结论已撤下。请检查因果链并重新调查。":"任务尚未完成。");
  if(t.error)$("conclusion").textContent+=`\n执行错误：${t.error}`;
  $("statEvidence").textContent=w.evidence.length;
  renderEvidence(w.evidence,w.links,w);renderVerifications(w.verifications);
  if(window.updateWorkspace)window.updateWorkspace(w);
  $("timeline").innerHTML=w.events.length?w.events.slice().reverse().map(e=>`<div class="timeline-item"><b>${esc(e.message)}</b><p>${esc(e.event_type)}</p><small>${esc(e.created_at)}</small></div>`).join(""):`<div class="empty">暂无执行记录</div>`;
}
async function refresh(){await loadTasks();if(selected&&tasks.some(t=>t.id===selected))await detail(selected);}
function poll(){
  if(timer)clearInterval(timer);
  timer=setInterval(async()=>{try{await refresh();const t=tasks.find(x=>x.id===selected);if(!t||!['CREATED','RUNNING'].includes(t.status)){clearInterval(timer);timer=null;}}catch(e){toast(e.message);}},1500);
}
$("createForm").onsubmit=async e=>{
  e.preventDefault();
  try{
    const t=await api("/api/tasks",{method:"POST",body:JSON.stringify({title:$("taskTitle").value.trim(),question:$("taskQuestion").value.trim(),mode:$("taskMode").value})});
    selected=t.id;await refresh();await api(`/api/tasks/${t.id}/run`,{method:"POST",body:"{}"});toast("任务已创建并启动");poll();
  }catch(err){toast(err.message);}
};
$("refreshBtn").onclick=refresh;$("refreshTop").onclick=refresh;
$("stopBtn").onclick=async()=>{try{await api(`/api/tasks/${selected}/stop`,{method:"POST",body:"{}"});toast("已发送停止请求");}catch(e){toast(e.message);}};
function activateTab(name){
  const tab=document.querySelector(`.tab[data-tab="${name}"]`);if(!tab)return;
  document.querySelectorAll(".tab").forEach(x=>x.classList.toggle("active",x===tab));
  document.querySelectorAll(".tab-body").forEach(x=>x.classList.add("hide"));
  $(`tab-${tab.dataset.tab}`).classList.remove("hide");
  if(name==="graph"&&window.drawEvidenceGraph)requestAnimationFrame(window.drawEvidenceGraph);
}
document.querySelectorAll(".tab").forEach(tab=>tab.onclick=()=>activateTab(tab.dataset.tab));
async function init(){
  const c=await api("/api/config");
  $("modelBadge").textContent=c.llm_configured?`模型：${c.model}`:"Demo 模式可直接运行";
  if(c.llm_configured)$("taskMode").value="llm";
  await refresh();if(tasks.length)await selectTask(tasks[0].id);
  const current=tasks.find(t=>t.id===selected);if(current&&['CREATED','RUNNING'].includes(current.status))poll();
}
$('taskMode').onchange=()=>{$('opencodeConnection').classList.toggle('hide',$('taskMode').value!=='opencode');};
$('checkOpenCode').onclick=async()=>{const b=$('checkOpenCode');b.disabled=true;$('opencodeState').textContent='检查中…';try{const r=await api('/api/runtimes/opencode/health');$('opencodeState').textContent=r.reachable?`已连接 OpenCode ${r.version} · ${r.agent}`:r.error;}catch(e){$('opencodeState').textContent=e.message;}finally{b.disabled=false;}};
init().catch(e=>toast(e.message));
