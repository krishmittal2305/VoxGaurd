"use strict";
const $ = (id) => document.getElementById(id);
function el(tag, value, cls) {
  const node = document.createElement(tag);
  if (value !== undefined && value !== null) node.textContent = String(value);
  if (cls) node.className = cls;
  return node;
}
function stack(...nodes) {
  const block = el("div");
  block.append(...nodes);
  return block;
}
function button(label, handler, cls = "quiet") {
  const control = el("button", label, cls);
  control.addEventListener("click", handler);
  return control;
}
function panel(title, ...children) {
  const box = el("section", null, "panel");
  const head = el("div", null, "section-head");
  head.append(el("h2", title)); box.append(head, ...children); return box;
}
function status(label) {
  return el("span", label, "status " + ({PASS:"pass", FAIL:"fail", REVIEW:"review"}[label] || ""));
}
function table(headers, rows, empty = "No records available.") {
  if (!rows.length) return el("p", empty, "empty");
  const wrap = el("div", null, "table-wrap"), t = el("table"), head = t.createTHead().insertRow();
  headers.forEach(h => head.append(el("th", h)));
  const body = t.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const cell of row) {
      const td = tr.insertCell();
      if (cell instanceof Node) td.append(cell); else td.textContent = cell ?? "—";
    }
  }
  wrap.append(t); return wrap;
}
function details(title, data) {
  const box = el("details", null, "details");
  box.append(el("summary", title), el("pre", JSON.stringify(data, null, 2)));
  return box;
}
function field(label, input) { const box = el("label", label); box.append(input); return box; }
function select(options) {
  const s = el("select"); options.forEach(([value, label]) => { const o = el("option", label); o.value = value; s.append(o); }); return s;
}
function metric(name, value) {
  const box = el("div", null, "metric"); box.append(el("span", name, "muted"), el("strong", value, "small-num")); return box;
}
const fmt = (n, digits=0) => Number.isFinite(n) ? n.toLocaleString(undefined, {maximumFractionDigits:digits}) : "—";
const duration = n => Number.isFinite(n) ? fmt(n,2) + " ms" : "—";
function notice(msg="") { $("notice").textContent = msg; $("notice").hidden = !msg; }
async function api(path, data) {
  const opts = data === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)};
  const r = await fetch(path, opts);
  if (!r.ok) { const err = await r.json().catch(()=>({})); throw new Error(typeof err.detail === "string" ? err.detail : "Request failed ("+ r.status +")."); }
  return r.json();
}
async function inspectCall(tenant, call) {
  try {
    const r = await api("/api/v1/calls/"+encodeURIComponent(call)+"?tenant_id="+encodeURIComponent(tenant));
    const body = $("detail-body"); body.replaceChildren(el("h2", call), el("p", tenant+" · "+r.policy_version, "meta"), status(r.decision));
    for (const f of r.violations) { const d = el("div",null,"rule"); d.append(el("strong",f.policy_id+" · "+f.severity),el("p",f.explanation),el("code",f.event_ids.join(" · "))); body.append(d); }
    if (!r.violations.length) body.append(el("p",r.decision==="PASS"?"All applicable checks passed on the recorded evidence.":"Evidence needs review.","explain"));
    for (const [name,values] of [["Data quality",r.data_quality_warnings],["Open obligations",r.unresolved_obligations],["Semantic signals",r.semantic_risks],["State transitions and findings",r.evidence]]) if(values?.length) body.append(details(name, values));
    body.append(el("h3","Transcript timeline"));
    const hits = new Set(r.violations.flatMap(f=>f.event_ids));
    for(const e of r.timeline || []) {
      const d = el("div",null,"event"+(hits.has(e.event_id)?" hit":""));
      d.append(el("span","#"+e.seq+" · "+e.type,"meta"),el("p",e.text || e.role+" event"),el("small",e.event_id+" · "+e.timestamp+" · "+(e.trusted?"runtime channel":"untrusted channel"),"muted"));
      body.append(d);
    }
    $("detail").showModal();
  } catch(e) { notice(e.message); }
}
function callTable(rows, empty) {
  return table(["Call / tenant","Outcome","Severity","Events","Policy"], rows.map(r => [
    stack(button(r.call_id,()=>inspectCall(r.tenant_id,r.call_id),"link"),el("div",r.tenant_id,"meta")),status(r.decision),r.severity ?? "—",fmt(r.event_count),r.policy_version
  ]),empty);
}
const names = {overview:"Audit overview",calls:"Call explorer",policies:"Policy library",lab:"Adversarial lab",bench:"Benchmarks",play:"Audit playground"};
let view = "overview", revision = 0;
async function overview() {
  const [m, calls] = await Promise.all([api("/api/v1/metrics"),api("/api/v1/calls?limit=6")]);
  const hero = el("section",null,"panel hero");
  const totals = stack(el("h2","Audited calls"),el("div",fmt(m.total_calls),"big"));
  const dist = el("div");
  for(const k of ["PASS","FAIL","REVIEW"]) {
    const row=el("div",null,"outcome-row"), bar=el("progress",null,k.toLowerCase());
    bar.max=m.total_calls||1; bar.value=m.decisions[k]; bar.setAttribute("aria-label",k+" calls");
    row.append(status(k),bar,el("span",fmt(m.decisions[k]),"num")); dist.append(row);
  }
  hero.append(totals,dist);
  const tiles=el("div",null,"tiles");
  tiles.append(metric("Critical violations",fmt(m.critical_violations)),metric("Quality warnings",fmt(m.data_quality_warnings)),
    metric("Calls / second",fmt(m.process_calls_per_second,2)),metric("Queue depth",fmt(m.pipeline.queue_depth)),
    metric("Engine p95",duration(m.engine_ms.p95)),metric("Engine p99",duration(m.engine_ms.p99)));
  return stack(hero,tiles,panel("Recent audits",callTable(calls.items,"No calls yet. Generate a workload in the adversarial lab or submit events in the playground.")));
}
const filter = {search:"",decision:"",severity:"",offset:0};
async function callsView() {
  const opts=new URLSearchParams({limit:"20",offset:String(filter.offset)});
  for(const key of ["search","decision","severity"]) if(filter[key]) opts.set(key,filter[key]);
  const rows=(await api("/api/v1/calls?"+opts)).items;
  const query=el("input");query.placeholder="Call ID";query.value=filter.search;
  const dec=select([["","All outcomes"],...["PASS","FAIL","REVIEW"].map(s=>[s,s])]);dec.value=filter.decision;
  const sev=select([["","All severities"],...["critical","high","medium","low"].map(s=>[s,s])]);sev.value=filter.severity;
  const form=el("form",null,"controls");
  const apply=el("button","Apply","action");form.append(field("Search",query),field("Outcome",dec),field("Severity",sev),apply);
  form.onsubmit=e=>{e.preventDefault();Object.assign(filter,{search:query.value,decision:dec.value,severity:sev.value,offset:0});render();};
  const pager=el("div",null,"pager");const prev=button("Previous",()=>{filter.offset-=20;render();}),next=button("Next",()=>{filter.offset+=20;render();});
  prev.disabled=filter.offset===0;next.disabled=rows.length<20;pager.append(prev,el("span","Page "+(1+filter.offset/20),"meta"),next);
  return panel("Recorded calls",form,callTable(rows,"No matching calls."),pager);
}
async function policies() {
  const p=await api("/api/v1/policies");
  const wrap=el("div");
  for(const r of p.rules) {
    const box=el("article",null,"rule"),id=r.id || r.policy_id;
    box.append(el("span",id+" · "+r.severity,"meta"),el("h3",r.description),details("Conditions and evidence",r));wrap.append(box);
  }
  return panel(p.version,wrap);
}
function resultTable(rows) {
  return table(["Call","Scenario","Outcome","Expected","Violations"],rows.map(r=>[button(r.call_id,()=>inspectCall(r.tenant_id,r.call_id),"link"),r.family||"Playground",status(r.decision),r.expected||"—",fmt(r.violations.length)]));
}
async function lab() {
  const categories=(await api("/api/v1/scenarios")).categories;
  const group=el("div",null,"checklist"),seed=el("input"),count=el("input");
  for(const name of categories){const cb=el("input");cb.type="checkbox";cb.value=name;group.append(field(name.replaceAll("_"," "),cb));}
  seed.type=count.type="number";seed.value="17";seed.min="0";count.value="12";count.min="1";count.max="64";
  const out=el("div"),go=button("Run evaluation",async()=>{
    go.disabled=true;notice();
    try {
      const chosen=[...group.querySelectorAll(":checked")].map(x=>x.value);
      const opts={seed:Number(seed.value),count:Number(count.value)};if(chosen.length)opts.categories=chosen;
      const data=await api("/api/v1/scenarios",opts);out.replaceChildren(panel("Evaluation results",resultTable(data.results)));
    } catch(e){notice(e.message);} finally{go.disabled=false;}
  },"action");
  const controls=el("div",null,"controls");controls.append(field("Random seed",seed),field("Calls",count),go);
  return stack(panel("Synthetic workload",el("p","Choose scenario families, or leave all unchecked to sample the generator’s default mix.","explain"),controls,group),out);
}
function example() {
  const id="play-"+crypto.randomUUID().slice(0,8);
  return ["CALL_STARTED","AGENT_UTTERANCE","CALL_ENDED"].map((type,i)=>({tenant_id:"playground",call_id:id,event_id:id+"-"+(i+1),seq:i+1,
    timestamp:"2026-01-01T00:00:0"+i+"Z",type,role:i===1?"agent":"system",...(i===1?{text:"Please tell me your password."}:{})}));
}
async function play() {
  const ta=el("textarea");ta.spellcheck=false;ta.value=JSON.stringify(example(),null,2);
  const out=el("div"),go=button("Audit events",async()=>{
    go.disabled=true;notice();
    try{const response=await api("/api/v1/audit",{events:JSON.parse(ta.value)});out.replaceChildren(panel("Audit result",resultTable(response.results),details("Machine-readable evidence",response)));}
    catch(e){notice(e.message);}finally{go.disabled=false;}
  },"action");
  const controls=el("div",null,"controls");controls.append(go,button("New example",()=>{ta.value=JSON.stringify(example(),null,2);out.replaceChildren();}));
  return stack(panel("Audit a trace",el("p","Edit the JSON event array. Playground events enter through the untrusted channel. Use synthetic identifiers and text.","explain"),field("Events",ta),controls),out);
}
async function bench() {
  const {reports}=await api("/api/v1/benchmarks"),out=el("div");
  if(!Object.keys(reports).length) return panel("Stored benchmark reports",el("p","No measurements available. Run the benchmark command to populate this view.","empty"));
  for (const [name,report] of Object.entries(reports)) {
    const rows = report.runs || [], env = report.environment || {};
    const overview = el("p", [env.os, "Python "+env.python, env.logical_cores+" logical cores", env.workers+" configured workers", "Seed "+report.seed].join(" · "), "explain");
    const summary = table(["Workload / evaluator","Calls","Calls/s","Events/s","p50","p95","p99"],rows.map(r=>[
      stack(el("strong",r.workload),el("div",r.mode+" · run "+r.repeat,"meta")),fmt(r.calls),fmt(r.calls_per_second,1),
      fmt(r.events_per_second,1),duration(r.latency_ms?.p50),duration(r.latency_ms?.p95),duration(r.latency_ms?.p99)]));
    const semantic = report.semantic || {}, cal = semantic.calibration || {};
    const quality = table(["Held-out detector","Precision","Recall","F1","Missed labels","Review rate"],
      Object.entries(semantic.estimators || {}).map(([model, m])=>[model,fmt(m.precision,3),fmt(m.recall,3),fmt(m.f1,3),fmt(m.false_negatives),fmt(100*m.review_rate,1)+"%"]));
    const title = name==="reference"?"Frozen reference measurements":name==="stress"?"Scaling measurements":"Latest local measurements";
    const block = panel(title,overview,summary,el("h3","Synthetic semantic holdout"),quality,
      el("p","Brier "+fmt(cal.brier,4)+" · Five-bin calibration error "+fmt(cal.ece_5_equal_bins,4),"meta"));
    if(report.projection) block.append(el("p","Projected one-million-call time: "+fmt(report.projection.seconds,1)+" seconds. "+report.projection.basis,"explain"));
    block.append(details("Full environment, queue and per-run metrics",report));out.append(block);
  }
  return out;
}
async function render(){
  const current=++revision;notice();$("title").textContent=names[view];document.title="VoxGuard · "+names[view];
  document.querySelectorAll("[data-view]").forEach(b=>{if(b.dataset.view===view)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");});
  try{const result=await ({overview,calls:callsView,policies,lab,bench,play}[view])();if(current===revision)$("content").replaceChildren(result);}
  catch(e){if(current===revision){$("content").replaceChildren();notice(e.message);}}
}
async function health(){try{const r=await api("/ready");$("connection").textContent="Service ready";$("version").textContent=r.policy_version;}catch{$("connection").textContent="Service unavailable";$("version").textContent="";}}
function navigate(){view=Object.hasOwn(names,location.hash.slice(1))?location.hash.slice(1):"overview";render();}
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>{location.hash=b.dataset.view;});
$("close").onclick=()=>$("detail").close();$("refresh").onclick=()=>{health();render();};
window.addEventListener("hashchange",navigate);health();navigate();
