/* Dependency-free SVG explorer, backed by the persisted causal workspace. */
const verdictName=s=>({SUPPORTED:'证据满足',INSUFFICIENT:'证据不足',CONFLICTED:'存在冲突',REFUTED:'被反驳',STALE:'待复核',UNVERIFIED:'未验证',ACTIVE:'有效',RETRACTED:'已撤回',INVESTIGATING:'调查中',WEAKENED:'已削弱',RECORDED:'已记录',UNRESOLVED:'未解决'}[s]||s);
const graphKinds={observation:['原始观测','#73869b','#f0f4f8'],evidence:['证据','#087f78','#e9f6f3'],hypothesis:['竞争假设','#a96b12','#fff6e8'],causal_node:['因果事件','#456b9b','#edf3fa'],causal_edge:['因果环节','#087f78','#e9f6f3'],chain:['因果链','#6e6594','#f2eff9'],claim:['声明','#466c9b','#edf3fa'],verification:['验证记录','#23845b','#eaf7ef'],conflict:['证据冲突','#b74343','#fff0f0']};
const relationName={DERIVED_FROM:'形成证据',SUPPORTS:'支持',REFUTES:'反驳',CONTRADICTS:'冲突',CAUSES:'因果',PART_OF:'组成',EXPLAINS:'解释',VERIFIED_BY:'验证'};
let currentWorkspace=null, graphData={nodes:[],edges:[]}, graphSelection=null, graphView=null, graphWorld={width:1400,height:900}, graphTask=null;
let editorTask=null, editorDraft=[], editorLinks=[], evidenceChange=null;
const badge=s=>`<span class="tag ${esc(s)}">${esc(verdictName(s))}</span>`;
const evidenceTitle=id=>currentWorkspace?.evidence.find(e=>e.id===id)?.title||id;
const evidenceButtons=(links)=>links.map(l=>{const e=currentWorkspace.evidence.find(e=>e.id===l.evidence_id);return `<button class="evidence-chip ${l.relation==='SUPPORTS'?'':'refute'} ${e?.status==='RETRACTED'?'retracted':''}" data-graph-node="${esc(l.evidence_id)}">${esc(relationName[l.relation]||l.relation)} · ${esc(e?.quality.source||l.evidence_id)}</button>`}).join('');
function renderCausal(){
  const w=currentWorkspace,c=w.causal,names=Object.fromEntries(c.nodes.map(n=>[n.id,n.title]));
  $('newChainBtn').disabled=!w.claims.some(c=>['ROOT_CAUSE','CAUSAL'].includes(c.claim_type));
  $('causalList').innerHTML=c.chains.length?c.chains.map(chain=>{
    const nodes=c.nodes.filter(n=>n.chain_id===chain.id),steps=c.edges.filter(e=>e.chain_id===chain.id),claim=w.claims.find(x=>x.id===chain.claim_id);
    return `<article class="chain-card"><div class="panel-head"><div><h4>${esc(chain.title)}</h4>${badge(chain.status)}<p>解释：${esc(claim?.title||chain.claim_id)}</p></div><div class="chain-actions"><button class="btn ghost" data-graph-node="${esc(chain.id)}">在图谱中查看</button><button class="btn primary" data-verify-chain="${esc(chain.id)}">逐环重新验证</button></div></div><div class="chain-events">${nodes.map((n,i)=>`${i?'<span class="causal-arrow" aria-hidden="true">→</span>':''}<div class="causal-event"><button class="graph-open-node" data-graph-node="${esc(n.id)}">${esc(n.title)}</button><small>${esc(n.occurred_at||'尚未关联事件时间')}</small></div>`).join('')}</div>${steps.map(e=>{
      const links=w.links.filter(l=>l.target_type==='causal_edge'&&l.target_id===e.id);
      return `<section class="causal-step"><h4>${esc(names[e.source_id])} → ${esc(names[e.target_id])} ${badge(e.status)}</h4><p>${esc(e.mechanism)}</p><div class="step-evidence">${links.length?evidenceButtons(links):'<span class="muted">尚无环节证据</span>'}</div>${checksHtml(e.result.checks||[])}${e.result.reason?`<p class="form-error">${esc(e.result.reason)}</p>`:''}<details><summary>补充或更改环节证据</summary><form class="step-link-form" data-edge="${esc(e.id)}"><label>证据<select name="evidence" required>${w.evidence.filter(e=>e.status==='ACTIVE').map(e=>`<option value="${esc(e.id)}">${esc(e.quality.source+' · '+e.title)}</option>`).join('')}</select></label><label>关系<select name="relation"><option value="SUPPORTS">支持此环节</option><option value="REFUTES">反驳此环节</option><option value="CONTRADICTS">与此环节冲突</option></select></label><label>关联理由<input name="rationale" required maxlength="4000" placeholder="说明这条证据与此环节的关系"></label><button class="btn ghost" type="submit">保存关联并标记待复核</button></form></details></section>`;
    }).join('')}</article>`;
  }).join(''):`<div class="empty">尚未建立结构化因果链。${w.task.mode==='demo'?'点击下方重新调查，或创建一个新的演示任务。':'先建立因果声明，再添加事件和证据。'}</div>`;
  $('causalList').insertAdjacentHTML('beforeend',`<button class="btn ghost" data-rerun-task ${w.task.status==='RUNNING'?'disabled':''}>${c.chains.length?'重新调查并生成结论':'重新调查并建立因果链'}</button>`);
  document.querySelectorAll('.step-link-form').forEach(form=>form.onsubmit=async event=>{
    event.preventDefault();const data=new FormData(form),taskId=currentWorkspace.task.id,button=form.querySelector('button');button.disabled=true;
    try{await api(`/api/tasks/${taskId}/evidence-links`,{method:'POST',body:JSON.stringify({target_type:'causal_edge',target_id:form.dataset.edge,evidence_ids:[data.get('evidence')],relation:data.get('relation'),rationale:data.get('rationale')})});await refresh();toast('证据关联已保存，依赖环节已标记待复核');}catch(e){toast(e.message);button.disabled=false;}
  });
}
function checksHtml(checks){return checks.map(c=>`<div class="check-row"><span>${c.passed?'✓':'!'}</span><div><strong>${esc(c.label)}</strong><small>${esc(c.detail)}</small></div></div>`).join('');}
window.updateWorkspace=function(w){
  const changed=graphTask!==w.task.id;currentWorkspace=w;graphTask=w.task.id;graphData=w.graph;
  if(changed){graphView=null;graphSelection=null;$('graphSearch').value='';$('graphNeighbors').checked=false;}
  if(graphSelection&&!graphData.nodes.some(n=>n.id===graphSelection.id)&&graphSelection.type==='node')graphSelection=null;
  renderCausal();
  // Preserve original raw observation provenance in the existing evidence view.
  document.querySelectorAll('#evidenceList .evidence-card').forEach((card,i)=>{
    const e=w.evidence[i],o=w.observations.find(o=>o.id===e.observation_id);
    card.insertAdjacentHTML('beforeend',`<details class="raw-observation"><summary>原始观测 · ${esc(o?.source||'未知来源')}</summary><pre>${esc(JSON.stringify(o?.raw||{},null,2))}</pre></details><div class="evidence-actions"><button class="btn ghost" data-graph-node="${esc(e.id)}">图谱溯源</button><button class="btn ghost" data-evidence-state="${esc(e.id)}">${e.status==='ACTIVE'?'撤回证据':'恢复证据'}</button> ${badge(e.status)}</div>`);
  });
  $('graphLegend').innerHTML=Object.entries(graphKinds).filter(([kind])=>graphData.nodes.some(n=>n.kind===kind)).map(([kind,[label,color]])=>`<span class="legend-item" style="--node-color:${color}"><i class="legend-swatch"></i>${label}</span>`).join('')+'<span>实线：支持 / 因果　虚线：反驳 / 待复核</span>';
  if(!$('tab-graph').classList.contains('hide'))drawEvidenceGraph();
  renderInspector();
};
function visibleGraph(){
  const mode=$('graphMode').value,search=$('graphSearch').value.trim().toLowerCase();
  const allowed=mode==='causal'?new Set(['causal_node','causal_edge','chain','claim','evidence']):mode==='evidence'?new Set(['observation','evidence','hypothesis','claim','verification','conflict']):new Set(Object.keys(graphKinds));
  let nodes=graphData.nodes.filter(n=>allowed.has(n.kind));
  if(search){const matches=new Set(nodes.filter(n=>(n.label+' '+n.id).toLowerCase().includes(search)).map(n=>n.id));const related=new Set(matches);graphData.edges.forEach(e=>{if(matches.has(e.source)||matches.has(e.target)){related.add(e.source);related.add(e.target);}});nodes=nodes.filter(n=>related.has(n.id));}
  if($('graphNeighbors').checked&&graphSelection?.type==='node'){
    const id=graphSelection.id,neighbors=new Set([id]);graphData.edges.forEach(e=>{if(e.source===id||e.target===id){neighbors.add(e.source);neighbors.add(e.target);}});nodes=nodes.filter(n=>neighbors.has(n.id));
  }
  const ids=new Set(nodes.map(n=>n.id));return {nodes,edges:graphData.edges.filter(e=>ids.has(e.source)&&ids.has(e.target))};
}
function layoutGraph(data){
  const pos=new Map(),w=185,h=84,gap=215;
  const groups=Object.keys(graphKinds).reduce((o,k)=>(o[k]=data.nodes.filter(n=>n.kind===k),o),{});
  const causalPresent=groups.causal_node.length>0;
  const columns={observation:0,evidence:1,hypothesis:2,causal_node:3,causal_edge:3,chain:4,claim:5,verification:6,conflict:2};
  const used=[...new Set(data.nodes.map(n=>columns[n.kind]))].sort((a,b)=>a-b),col=new Map(used.map((c,i)=>[c,i]));
  for(const [kind,items] of Object.entries(groups)){
    items.forEach((n,i)=>{
      let y=65+i*125;
      if(kind==='causal_node'||kind==='causal_edge'){
        const chainIndex=currentWorkspace.causal.chains.findIndex(c=>c.id===n.data.chain_id);
        const prior=currentWorkspace.causal.chains.slice(0,chainIndex).reduce((sum,c)=>sum+currentWorkspace.causal.nodes.filter(x=>x.chain_id===c.id).length*210+70,0);
        y=65+prior+n.data.position*210+(kind==='causal_edge'?105:0);
      }
      if(kind==='chain')y=180+i*220;
      if(kind==='claim')y=(causalPresent?200:65)+i*130;
      if(kind==='verification')y=(causalPresent?200:65)+i*130;
      if(kind==='conflict')y=65+groups.hypothesis.length*125+i*125;
      pos.set(n.id,{x:30+col.get(columns[kind])*gap,y,w,h});
    });
  }
  let height=240;for(const p of pos.values())height=Math.max(height,p.y+p.h+35);
  return {pos,width:used.length*gap+30,height};
}
const svgNS='http://www.w3.org/2000/svg';
function svgEl(tag,attrs={},text){const el=document.createElementNS(svgNS,tag);for(const [k,v]of Object.entries(attrs))el.setAttribute(k,v);if(text!==undefined)el.textContent=text;return el;}
function wrapLabel(label,max=13){const chars=Array.from(label);if(chars.length<=max)return [label];return [chars.slice(0,max).join(''),chars.slice(max,max*2-1).join('')+(chars.length>max*2-1?'…':'')];}
window.drawEvidenceGraph=function(){
  if(!currentWorkspace)return;
  const data=visibleGraph(),layout=layoutGraph(data),svg=$('graphSvg');graphWorld={width:layout.width,height:layout.height};
  svg.replaceChildren(svgEl('title',{},`证据图谱：${data.nodes.length} 个节点，${data.edges.length} 条关系`));
  $('graphEmpty').classList.toggle('hide',data.nodes.length>0);
  $('graphSummary').textContent=`${data.nodes.length} / ${graphData.nodes.length} 个节点 · ${data.edges.length} 条关系 · ${currentWorkspace.task.mode==='demo'?'模拟观测':'调查工作区'}`;
  const defs=svgEl('defs');for(const [key,color] of [['default','#b5c4cf'],['support','#23845b'],['refute','#b74343'],['cause','#087f78']]){const marker=svgEl('marker',{id:`arrow-${key}`,viewBox:'0 0 10 10',refX:9,refY:5,markerWidth:6,markerHeight:6,orient:'auto-start-reverse'});marker.append(svgEl('path',{d:'M 0 0 L 10 5 L 0 10 z',fill:color}));defs.append(marker);}svg.append(defs);
  const connected=new Set(graphSelection?.type==='node'?[graphSelection.id]:[]);if(graphSelection?.type==='node')data.edges.forEach(e=>{if(e.source===graphSelection.id||e.target===graphSelection.id){connected.add(e.source);connected.add(e.target);}});
  const lanes=new Map();data.nodes.forEach(n=>{const p=layout.pos.get(n.id),label=['causal_edge','causal_node'].includes(n.kind)?'因果事件 / 环节':graphKinds[n.kind][0];lanes.set(p.x,lanes.has(p.x)?lanes.get(p.x).includes(label)?lanes.get(p.x):lanes.get(p.x)+' / '+label:label);});for(const [x,label]of lanes)svg.append(svgEl('text',{x,y:27,class:'lane-title'},label));
  for(const e of data.edges){const a=layout.pos.get(e.source),b=layout.pos.get(e.target),vertical=a.x===b.x;
    const x1=vertical?a.x+a.w/2:a.x+a.w,y1=vertical?a.y+a.h:a.y+a.h/2,x2=vertical?b.x+b.w/2:b.x,y2=vertical?b.y:b.y+b.h/2;
    const distance=Math.max(35,Math.abs(x2-x1)*.45),d=vertical?`M${x1},${y1} C${x1},${y1+18} ${x2},${y2-18} ${x2},${y2}`:`M${x1},${y1} C${x1+distance},${y1} ${x2-distance},${y2} ${x2},${y2}`;
    const selectedEdge=graphSelection?.type==='edge'&&graphSelection.id===e.id,dimmed=graphSelection?.type==='node'&&e.source!==graphSelection.id&&e.target!==graphSelection.id;
    const g=svgEl('g',{class:`graph-edge ${e.relation} ${e.data.status||''} ${dimmed?'dimmed':''} ${selectedEdge?'selected':''}`,role:'button',tabindex:0,'aria-label':`${relationName[e.relation]||e.relation}：${data.nodes.find(n=>n.id===e.source)?.label} → ${data.nodes.find(n=>n.id===e.target)?.label}`});
    const marker=['REFUTES','CONTRADICTS'].includes(e.relation)?'refute':e.relation==='SUPPORTS'?'support':e.relation==='CAUSES'?'cause':'default';
    g.append(svgEl('path',{d,class:'edge-hit'}),svgEl('path',{d,class:'edge-line','marker-end':`url(#arrow-${marker})`}));
    if(selectedEdge)g.append(svgEl('text',{x:(x1+x2)/2,y:(y1+y2)/2-8,'text-anchor':'middle'},relationName[e.relation]||e.relation));
    const select=()=>{graphSelection={type:'edge',id:e.id};drawEvidenceGraph();renderInspector();};g.onclick=select;g.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();select();}};svg.append(g);
  }
  for(const n of data.nodes){const p=layout.pos.get(n.id),g=svgEl('g',{class:`graph-node ${n.status} ${graphSelection?.id===n.id?'selected':''} ${connected.size&&!connected.has(n.id)?'dimmed':''}`,transform:`translate(${p.x},${p.y})`,role:'button',tabindex:0,'aria-label':`${graphKinds[n.kind][0]}：${n.label}，${verdictName(n.status)}`,style:`--node-fill:${graphKinds[n.kind][2]}`});
    g.append(svgEl('title',{},n.label),svgEl('rect',{width:p.w,height:p.h,rx:9}),svgEl('text',{x:12,y:18,class:'node-kind'},graphKinds[n.kind][0]));
    wrapLabel(n.label).forEach((line,i)=>g.append(svgEl('text',{x:12,y:37+i*17,class:'node-label'},line)));
    g.append(svgEl('circle',{cx:15,cy:72,r:3,class:'status-dot'}),svgEl('text',{x:24,y:76,class:'node-status'},verdictName(n.status)));
    const select=()=>{graphSelection={type:'node',id:n.id};drawEvidenceGraph();renderInspector();};g.onclick=select;g.onkeydown=ev=>{if(ev.key==='Enter'||ev.key===' '){ev.preventDefault();select();}};svg.append(g);
  }
  if(!graphView)fitGraph();else applyGraphView();
};
function applyGraphView(){if(graphView)$('graphSvg').setAttribute('viewBox',`${graphView.x} ${graphView.y} ${graphView.w} ${graphView.h}`);}
function fitGraph(){const svg=$('graphSvg'),rect=svg.getBoundingClientRect(),aspect=(rect.width||700)/(rect.height||570);let w=graphWorld.width,h=graphWorld.height;if(w/h<aspect)w=h*aspect;else h=w/aspect;graphView={x:-(w-graphWorld.width)/2,y:-15,w,h:h+30};applyGraphView();}
function zoomGraph(factor,point){if(!graphView)return;const v=graphView,newW=Math.min(12000,Math.max(250,v.w*factor)),scale=newW/v.w,px=point?.x??.5,py=point?.y??.5;graphView={x:v.x+v.w*px*(1-scale),y:v.y+v.h*py*(1-scale),w:newW,h:v.h*scale};applyGraphView();}
function focusGraphNode(id){graphSelection={type:'node',id};$('graphNeighbors').checked=false;$('graphSearch').value='';$('graphMode').value='all';activateTab('graph');graphView=null;drawEvidenceGraph();renderInspector();}
function renderInspector(){
  const root=$('graphInspector');if(!currentWorkspace)return;
  if(!graphSelection){root.innerHTML='<h4>追溯证据与结论</h4><p>点击节点查看原始观测、证据关联和逐环验证结果。点击连线查看关联理由。</p><p class="review-note">选中节点后，关联关系会高亮；勾选“仅看选中节点的关系”可聚焦局部。</p>';return;}
  const g=graphSelection.type==='node'?graphData.nodes.find(n=>n.id===graphSelection.id):graphData.edges.find(e=>e.id===graphSelection.id);
  if(!g){root.innerHTML='<p>该关系已更新，请重新选择。</p>';return;}
  if(graphSelection.type==='edge'){
    const a=graphData.nodes.find(n=>n.id===g.source),b=graphData.nodes.find(n=>n.id===g.target);
    root.innerHTML=`<div class="eyebrow">关系详情</div><h4>${esc(relationName[g.relation]||g.relation)}</h4><p>${esc(a?.label)} → ${esc(b?.label)}</p><p>${esc(g.data.rationale||'由工作区结构生成的关联关系')}</p><button class="btn ghost" data-graph-node="${esc(g.source)}">查看来源节点</button><button class="btn ghost" data-graph-node="${esc(g.target)}">查看目标节点</button>`;return;
  }
  const d=g.data,w=currentWorkspace;
  let body='';
  if(g.kind==='observation')body=`<p>来源：${esc(d.source)}</p><p>采集时间：${esc(d.observed_at)}</p><h5>原始观测</h5><pre>${esc(JSON.stringify(d.raw,null,2))}</pre>`;
  if(g.kind==='evidence'){
    const o=w.observations.find(o=>o.id===d.observation_id);
    body=`<p>来源：${esc(d.quality.source)} · ${esc(d.quality.reliability)}</p><p>观测时间：${esc(o?.observed_at)}</p><h5>原始观测</h5><pre>${esc(JSON.stringify(o?.raw||{},null,2))}</pre><button class="btn ghost" data-evidence-state="${esc(g.id)}">${d.status==='ACTIVE'?'撤回此证据':'恢复此证据'}</button>`;
  }
  if(g.kind==='causal_node')body=`<p>${esc(d.description)}</p><h5>原始事件时间</h5><p>${esc(d.occurred_at||'尚未关联')}</p><p>原始字段：${esc(d.time_field||'未提供')}</p>${d.time_evidence_id?`<button class="evidence-chip" data-graph-node="${esc(d.time_evidence_id)}">查看时间证据</button>`:''}`;
  if(g.kind==='causal_edge'){
    const a=w.causal.nodes.find(n=>n.id===d.source_id),b=w.causal.nodes.find(n=>n.id===d.target_id),links=w.links.filter(l=>l.target_type==='causal_edge'&&l.target_id===d.id);
    body=`<p>${esc(a?.title)} → ${esc(b?.title)}</p><h5>因果机制</h5><p>${esc(d.mechanism)}</p><h5>环节证据</h5><div class="step-evidence">${evidenceButtons(links)||'尚无关联证据'}</div>${checksHtml(d.result.checks||[])}${d.result.reason?`<p>${esc(d.result.reason)}</p>`:''}<button class="btn ghost" data-open-causal>管理环节证据</button>`;
  }
  if(g.kind==='chain')body=`<p>关联声明：${esc(w.claims.find(c=>c.id===d.claim_id)?.title)}</p><p>环节数：${w.causal.edges.filter(e=>e.chain_id===d.id).length}</p><button class="btn primary" data-verify-chain="${esc(d.id)}">逐环重新验证</button><button class="btn ghost" data-open-causal>查看完整因果链</button>`;
  if(g.kind==='claim')body=`<p>${esc(d.statement)}</p><button class="btn primary" data-verify-claim="${esc(d.id)}">重新验证声明</button>`;
  if(g.kind==='hypothesis')body=`<p>${esc(d.description)}</p>`;
  if(g.kind==='verification'){
    const current=w.claims.find(c=>c.id===d.claim_id);body=`<p>历史验证记录 · ${esc(d.created_at)}</p><p>声明当前状态：${esc(verdictName(current?.status))}</p><p>规则：${esc(d.policy_id)}</p>${checksHtml(d.result.checks||[])}<p>${esc(d.result.independent_check?.note)}</p>`;
  }
  if(g.kind==='conflict')body=`<p>${esc(d.description)}</p>`;
  const relations=graphData.edges.filter(e=>e.source===g.id||e.target===g.id);
  root.innerHTML=`<div class="eyebrow">${esc(graphKinds[g.kind][0])}</div><h4>${esc(g.label)}</h4>${badge(g.status)}<div class="inspector-id">${esc(g.id)}</div>${body}<h5>关联关系 · ${relations.length}</h5>${relations.map(e=>{const other=e.source===g.id?e.target:e.source,n=graphData.nodes.find(n=>n.id===other);return `<div class="check-row"><span>${e.source===g.id?'→':'←'}</span><div><small>${esc(relationName[e.relation]||e.relation)}</small><button class="graph-open-node" data-graph-node="${esc(other)}">${esc(n?.label||other)}</button></div></div>`}).join('')}`;
}
// Graph controls and pointer input.
$('graphMode').onchange=()=>{graphView=null;drawEvidenceGraph();};$('graphSearch').oninput=()=>{graphView=null;drawEvidenceGraph();};$('graphNeighbors').onchange=()=>{graphView=null;drawEvidenceGraph();};
$('graphFit').onclick=fitGraph;$('graphZoomIn').onclick=()=>zoomGraph(.8);$('graphZoomOut').onclick=()=>zoomGraph(1.25);
$('graphClear').onclick=()=>{graphSelection=null;$('graphNeighbors').checked=false;drawEvidenceGraph();renderInspector();};
$('graphExpand').onclick=()=>{const expanded=$('graphPanel').classList.toggle('expanded');$('graphExpand').textContent=expanded?'收起图谱':'展开图谱';requestAnimationFrame(fitGraph);};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&$('graphPanel').classList.contains('expanded')){$('graphPanel').classList.remove('expanded');$('graphExpand').textContent='展开图谱';requestAnimationFrame(fitGraph);}});
let graphDrag=null;
$('graphSvg').addEventListener('wheel',e=>{e.preventDefault();const r=e.currentTarget.getBoundingClientRect();zoomGraph(e.deltaY>0?1.12:.89,{x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height});},{passive:false});
$('graphSvg').onpointerdown=e=>{if(e.target.closest('.graph-node,.graph-edge')||!graphView)return;graphDrag={x:e.clientX,y:e.clientY,view:{...graphView}};e.currentTarget.setPointerCapture(e.pointerId);};
$('graphSvg').onpointermove=e=>{if(!graphDrag)return;const r=e.currentTarget.getBoundingClientRect();graphView={...graphDrag.view,x:graphDrag.view.x-(e.clientX-graphDrag.x)*graphDrag.view.w/r.width,y:graphDrag.view.y-(e.clientY-graphDrag.y)*graphDrag.view.h/r.height};applyGraphView();};
$('graphSvg').onpointerup=$('graphSvg').onpointercancel=()=>{graphDrag=null;};
new ResizeObserver(()=>{if(!$('tab-graph').classList.contains('hide')&&graphView)fitGraph();}).observe($('graphSvg'));
// Manual causal chain editor.
function timeFields(evidenceId){const e=currentWorkspace.evidence.find(e=>e.id===evidenceId),o=currentWorkspace.observations.find(o=>o.id===e?.observation_id),fields=[];function walk(value,path){if(value&&typeof value==='object')Object.entries(value).forEach(([key,v])=>walk(v,path?path+'.'+key:key));else if(typeof value==='string'&&/^\d{4}-\d{2}-\d{2}T/.test(value)&&/(Z|[+-]\d{2}:\d{2})$/.test(value)&&!isNaN(Date.parse(value)))fields.push([path,value]);}walk(o?.raw,'');return fields;}
function evidenceOptions(selectedId=''){return '<option value="">暂不关联时间</option>'+currentWorkspace.evidence.filter(e=>e.status==='ACTIVE'&&timeFields(e.id).length).map(e=>`<option value="${esc(e.id)}" ${e.id===selectedId?'selected':''}>${esc(e.quality.source+' · '+e.title)}</option>`).join('');}
function renderEditor(){
  $('chainEditorNodes').innerHTML=editorDraft.map((n,i)=>`<section class="editor-node"><div class="panel-head"><h4>事件 ${i+1}${i===0?' · 起始原因':' · 结果 / 中间事件'}</h4>${i===editorDraft.length-1&&i>1?'<button type="button" class="btn ghost" id="removeLastNode">移除此事件</button>':''}</div><label>事件名称<input data-node-index="${i}" data-node-field="title" value="${esc(n.title)}" required maxlength="200" placeholder="例如：请求重试放大"></label><div class="form-grid"><label>时间来源证据<select data-node-index="${i}" data-node-field="time_evidence_id">${evidenceOptions(n.time_evidence_id)}</select></label><label>原始观测时间字段<select data-node-index="${i}" data-node-field="time_field"><option value="">请选择时间字段</option>${timeFields(n.time_evidence_id).map(([field,value])=>`<option value="${esc(field)}" ${field===n.time_field?'selected':''}>${esc(field+' · '+value)}</option>`).join('')}</select></label></div></section>`).join('');
  $('chainEditorEdges').innerHTML=editorDraft.slice(1).map((n,i)=>{const link=editorLinks[i]||{mechanism:'',supporting_evidence_ids:[],refuting_evidence_ids:[]};editorLinks[i]=link;return `<section class="editor-edge"><h4>环节 ${i+1} · 事件 ${i+1} → 事件 ${i+2}</h4><label>因果机制<textarea data-edge-index="${i}" data-edge-field="mechanism" required rows="2" maxlength="4000" placeholder="说明前一事件通过什么机制影响后一事件">${esc(link.mechanism)}</textarea></label><div class="editor-evidence">${['supporting_evidence_ids','refuting_evidence_ids'].map((field,index)=>`<div><h4>${index?'反驳证据（可选）':'支持证据'}</h4>${currentWorkspace.evidence.filter(e=>e.status==='ACTIVE').map(e=>`<label><input type="checkbox" data-edge-index="${i}" data-edge-field="${field}" value="${esc(e.id)}" ${link[field].includes(e.id)?'checked':''}>${esc(e.quality.source+' · '+e.title)}</label>`).join('')}</div>`).join('')}</div></section>`;}).join('');
}
$('newChainBtn').onclick=()=>{editorTask=currentWorkspace.task.id;editorDraft=[{title:''},{title:''}];editorLinks=[];$('chainTitle').value='';$('chainFormError').textContent='';$('chainClaim').innerHTML=currentWorkspace.claims.filter(c=>['CAUSAL','ROOT_CAUSE'].includes(c.claim_type)).map(c=>`<option value="${esc(c.id)}">${esc(c.title)}</option>`).join('');renderEditor();$('chainDialog').showModal();};
$('closeChainDialog').onclick=()=>$('chainDialog').close();
$('addChainNode').onclick=()=>{if(editorDraft.length>=40)return;editorDraft.push({title:''});renderEditor();};
$('chainDialog').addEventListener('click',e=>{if(e.target.closest('#removeLastNode')){editorDraft.pop();editorLinks.pop();renderEditor();}});
$('chainDialog').addEventListener('input',e=>{const el=e.target;if(el.dataset.nodeIndex!==undefined){const n=editorDraft[+el.dataset.nodeIndex];n[el.dataset.nodeField]=el.value;if(el.dataset.nodeField==='time_evidence_id'){n.time_field='';renderEditor();}}if(el.dataset.edgeIndex!==undefined){const link=editorLinks[+el.dataset.edgeIndex],field=el.dataset.edgeField;if(el.type==='checkbox'){link[field]=el.checked?[...new Set([...link[field],el.value])]:link[field].filter(x=>x!==el.value);}else link[field]=el.value;}});
$('chainForm').onsubmit=async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{const payload={title:$('chainTitle').value.trim(),claim_id:$('chainClaim').value,nodes:editorDraft.map((n,i)=>({key:`n${i}`,title:n.title.trim(),time_evidence_id:n.time_evidence_id||null,time_field:n.time_field||null})),edges:editorLinks.map((l,i)=>({...l,source_key:`n${i}`,target_key:`n${i+1}`}))};await api(`/api/tasks/${editorTask}/causal-chains`,{method:'POST',body:JSON.stringify(payload)});$('chainDialog').close();await refresh();toast('因果链已保存，请逐环验证');}catch(err){$('chainFormError').textContent=err.message;}finally{button.disabled=false;}};
$('closeEvidenceDialog').onclick=()=>$('evidenceDialog').close();
$('evidenceStateForm').onsubmit=async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{await api(`/api/tasks/${evidenceChange.taskId}/evidence/${evidenceChange.evidenceId}`,{method:'PATCH',body:JSON.stringify({status:evidenceChange.status,reason:$('evidenceStateReason').value.trim()})});$('evidenceDialog').close();await refresh();toast('证据状态已更新，依赖结论需重新验证');}catch(err){$('evidenceStateError').textContent=err.message;}finally{button.disabled=false;}};
document.addEventListener('click',async event=>{
  const target=event.target.closest('button');if(!target||!currentWorkspace)return;
  if(target.dataset.graphNode){focusGraphNode(target.dataset.graphNode);return;}
  if(target.hasAttribute('data-open-causal')){$('graphPanel').classList.remove('expanded');$('graphExpand').textContent='展开图谱';activateTab('causal');return;}
  if(target.dataset.evidenceState){const evidence=currentWorkspace.evidence.find(e=>e.id===target.dataset.evidenceState);evidenceChange={taskId:currentWorkspace.task.id,evidenceId:evidence.id,status:evidence.status==='ACTIVE'?'RETRACTED':'ACTIVE'};$('evidenceStateTitle').textContent=evidence.status==='ACTIVE'?'撤回证据':'恢复证据';$('evidenceStateReason').value='';$('evidenceStateError').textContent='';$('evidenceDialog').showModal();return;}
  if(target.dataset.verifyChain||target.dataset.verifyClaim){target.disabled=true;const taskId=currentWorkspace.task.id,url=target.dataset.verifyChain?`/api/tasks/${taskId}/causal-chains/${target.dataset.verifyChain}/verify`:`/api/tasks/${taskId}/verify/${target.dataset.verifyClaim}`;try{const result=await api(url,{method:'POST',body:'{}'});await refresh();toast(`验证完成：${verdictName(result.verdict)}`);}catch(e){toast(e.message);target.disabled=false;}return;}
  if(target.hasAttribute('data-rerun-task')){target.disabled=true;try{await api(`/api/tasks/${currentWorkspace.task.id}/run`,{method:'POST',body:'{}'});await refresh();poll();toast('已重新开始调查');}catch(e){toast(e.message);target.disabled=false;}}
});
