const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const api = async (p, o={}) => { const r = await fetch(p, {headers:{"Content-Type":"application/json"}, ...o});
  if (!r.ok) { let t = await r.text(); try { t = JSON.parse(t).detail || t } catch(e){}; throw new Error(typeof t === "string" ? t : JSON.stringify(t)); } return r.json(); };
const pct = v => v == null ? "–" : (100*v).toFixed(1) + "%";
const hm = h => { const m = Math.round((18 + h) * 60), d = Math.floor(m / 1440), r = m % 1440;
  return `${String(Math.floor(r / 60)).padStart(2,"0")}:${String(r % 60).padStart(2,"0")}${d ? ` +${d}d` : ""}`; };
const VANC = ["#2563eb","#7c3aed","#db2777","#0891b2","#ca8a04","#4d7c0f","#be123c","#0f766e"];
let RUN = null, EVENTS = [];
const sp = s => `<span class="pill ${({completed:"ok",awaiting_approval:"warn",failed:"bad",rejected:"bad"})[s]||"mute"}">${s.replace("_"," ")}</span>`;

function show(p){ $$(".page").forEach(x => x.classList.toggle("on", x.id === "p-"+p)); $$(".nav a").forEach(a => a.classList.toggle("on", a.dataset.p === p));
  if (p === "eval") loadEval(); if (p === "runs") loadRuns(); }
window.addEventListener("hashchange", () => show((location.hash||"#overview").slice(1).split("/")[0]));

async function boot(){
  const m = await api("/api/meta"); const by = {}; m.tools.forEach(t => (by[t.agent] ??= []).push(t));
  $("#ovFlow").innerHTML = Object.entries(by).map(([a,ts]) => `<div class="n ${ts.some(t=>t.consequential)?"h":""}"><b>${esc(a)}</b>${ts.map(t=>`<span class="mono">${esc(t.name)}</span>`).join("<br>")}</div>`).join('<span class="arrow">→</span>');
  $("#sup").oninput = e => $("#sv").textContent = e.target.value + "%";
  $("#runBtn").onclick = start; $("#evalBtn").onclick = rerunEval;
  $$("#tabs button").forEach(b => b.onclick = () => { $$("#tabs button").forEach(x => x.classList.toggle("on", x === b)); $$("#p-console .tabp").forEach(x => x.classList.toggle("on", x.id === "t-"+b.dataset.t)); });
  loadKpis();
  const h = (location.hash||"#overview").slice(1);
  if (h.startsWith("console/")) { show("console"); load(await api("/api/runs/" + h.split("/")[1])); } else show(h || "overview");
}
async function loadKpis(){
  const e = await api("/api/eval"); if (!e.available) return;
  const P = e.summary.policies, T = e.summary.tests;
  $("#ovKpis").innerHTML = [
    [`${P["lp+ins"].delivered_safe_kg.mean.toFixed(0)} kg`, `Safe kg per evening vs ${P.baseline.delivered_safe_kg.mean.toFixed(0)} kg nearest-NGO baseline (12/12 scenarios)`],
    [pct(P["lp+ins"].high_priority_fulfilment.mean), `High-priority NGO demand met vs ${pct(P.baseline.high_priority_fulfilment.mean)} baseline`],
    [`${P["lp+ins"].violations.mean.toFixed(0)} vs ${P.baseline.violations.mean.toFixed(0)}`, "Food-safety / cold-chain / capacity violations per plan (ours vs baseline)"],
    [`+${T["lp+ins_vs_greedy+ins:delivered_safe_kg"].mean_diff.toFixed(0)} kg`, `LP matching over greedy, same routing (p=${T["lp+ins_vs_greedy+ins:delivered_safe_kg"].wilcoxon_p})`],
  ].map(([v,l]) => `<div class="card kpi"><div class="v">${v}</div><div class="l">${esc(l)}</div></div>`).join("");
}
async function start(){
  const b = $("#runBtn"); b.disabled = true; b.innerHTML = '<span class="spin"></span> Agents working…';
  const faults = []; if ($("#f_lp").checked) faults.push("solver_failure"); if ($("#f_rt").checked) faults.push("routing_failure"); if ($("#f_cold").checked) faults.push("cold_van_breakdown");
  try { const r = await api("/api/runs", {method:"POST", body: JSON.stringify({seed: +$("#seed").value, supply_ratio: +$("#sup").value/100, cold_vans: +$("#cv").value,
      ambient_vans: +$("#av").value, matcher: $("#matcher").value, faults, corrupt_records: $("#f_bad").checked})});
    history.replaceState(null, "", "#console/" + r.id); await load(r); } catch(e){ alert(e.message); }
  b.disabled = false; b.textContent = "Run agents";
}
async function load(r){ RUN = r; EVENTS = await api(`/api/runs/${r.id}/events`); render(); }

function render(){
  const r = RUN, imp = r.impact, L = r.lots;
  $("#runBadge").innerHTML = `<span class="muted small mono">run ${r.id}</span> ${sp(r.status)}`;
  $("#kpis").innerHTML = [
    [L ? `${L.donations.reduce((s,d)=>s+d.kg,0)} kg` : "–", `accepted from ${r.scenario.donations.length} lots · ${L?.rejected.length ?? 0} rejected`],
    [imp ? `${imp.delivered_safe_kg} kg` : "–", imp ? `delivered safely · ~${imp.meals_est} meals (est.)` : "delivered safely"],
    [imp ? pct(imp.perishable_rescue_rate) : "–", "of perishable food rescued"],
    [imp ? `${imp.km} km` : "–", imp ? `${imp.kg_per_km} kg/km · ${r.recoveries} recover${r.recoveries===1?"y":"ies"}` : ""],
  ].map(([v,l]) => `<div class="card kpi"><div class="v">${v}</div><div class="l">${esc(l)}</div></div>`).join("");
  const plans = {}; EVENTS.filter(e => ["plan","replan","resume"].includes(e.kind)).forEach(e => (e.data?.plan||[]).forEach(p => plans[p.tool] ??= p));
  let h = r.steps.map(s => `<div class="step ${s.status}" title="${esc(s.error||"")}"><div class="a">${esc(s.agent)}</div><div class="t">${esc(s.tool)}</div><div class="alt">${s.status==="ok"?s.ms+" ms":s.status==="error"?"failed → re-planned":"rejected by verifier → re-planned"}${plans[s.tool]?.alternatives?.length?"<br>alt: "+esc(plans[s.tool].alternatives.join(", ")):""}</div></div>`);
  if (r.status !== "completed") { const done = new Set(r.steps.filter(s=>s.status==="ok").map(s=>s.tool));
    (r.plan||[]).filter(p => !done.has(p.tool)).forEach((p,i) => h.push(`<div class="step ${i===0&&r.status==="awaiting_approval"?"awaiting":"pending"}"><div class="a">${esc(p.agent)}${p.consequential?" · approval":""}</div><div class="t">${esc(p.tool)}</div><div class="alt">${i===0&&r.status==="awaiting_approval"?"waiting for human":"planned"}</div></div>`)); }
  $("#steps").innerHTML = h.join('<span class="arrow">→</span>');
  renderApproval(); renderMap(); renderChecks(); renderLots(); renderMatch(); renderRoutes(); renderNgo(); renderTl(); renderOut();
}
function renderApproval(){
  const r = RUN, box = $("#approvalBox");
  if (r.status === "awaiting_approval") { const s = r.pending.summary;
    box.innerHTML = `<div class="card approval"><div class="h"><h3>Approval required · dispatch route sheets to drivers</h3><span class="pill warn">consequential</span></div>
      <div class="b grid" style="grid-template-columns:1.3fr 1fr;gap:20px"><div><p style="margin-top:0">${s.vans_used.length} van(s), ${s.stops} stops, <b>${s.kg} kg</b> to <b>${s.ngos_served}</b> NGOs, ${s.km} km (routing <code>${esc(s.routing)}</code>).
        ${s.unrouted_jobs?`<br><span style="color:var(--warn)">${s.unrouted_jobs} matched job(s) could not be routed safely and will not move tonight.</span>`:""}
        ${s.rejected_lots?`<br><span class="muted">${s.rejected_lots} donated lot(s) were rejected by the Safety Agent (see Donated lots).</span>`:""}</p>
        <p class="small muted">All routes passed the food-safety simulation: arrival before safe-until and closing time, chilled food only in refrigerated vans, capacity and shift respected.</p></div>
      <div><label class="f">Approver</label><input id="apBy" value="dispatch coordinator"><label class="f">Note</label><textarea id="apNote" rows="2"></textarea>
        <div style="display:flex;gap:8px;margin-top:10px"><button class="btn ok" id="apYes">Approve &amp; dispatch</button><button class="btn bad" id="apNo">Reject</button></div></div></div></div>`;
    $("#apYes").onclick = () => decide(true); $("#apNo").onclick = () => decide(false);
  } else if (r.status === "rejected") box.innerHTML = `<div class="note">Rejected by ${esc(r.approvals.dispatch_routes.by)}. No route sheets were issued.</div>`;
  else if (r.status === "failed") box.innerHTML = `<div class="note" style="border-color:var(--bad);background:var(--bad-soft)">Run failed: ${esc(r.error)}</div>`;
  else box.innerHTML = "";
}
async function decide(ok){ try { await load(await api(`/api/runs/${RUN.id}/decision`, {method:"POST", body: JSON.stringify({approve: ok, by: $("#apBy").value || "coordinator", note: $("#apNote").value})})); } catch(e){ alert(e.message); } }

function renderMap(){
  const sc = RUN.scenario, X = x => 20 + x*36, Y = y => 20 + y*34; let s = "";
  for (let i = 0; i <= 20; i += 2) s += `<line x1="${X(i)}" y1="${Y(0)}" x2="${X(i)}" y2="${Y(15)}" stroke="#f1f5f9"/>`;
  for (let i = 0; i <= 15; i += 2) s += `<line x1="${X(0)}" y1="${Y(i)}" x2="${X(20)}" y2="${Y(i)}" stroke="#f1f5f9"/>`;
  const R = RUN.routes;
  if (R) { const J = Object.fromEntries(R.jobs.map(j => [j.id, j]));
    Object.entries(R.routes).forEach(([vid, st], k) => { if (!st.length) return;
      const pts = [[sc.hub.x, sc.hub.y], ...st.map(([jid, kind]) => kind === "P" ? J[jid].p : J[jid].d), [sc.hub.x, sc.hub.y]];
      s += `<polyline points="${pts.map(p=>X(p[0])+","+Y(p[1])).join(" ")}" fill="none" stroke="${VANC[k%8]}" stroke-width="2.2" stroke-opacity=".75" stroke-linejoin="round"><title>${vid}</title></polyline>`; }); }
  const rej = new Set((RUN.lots?.rejected||[]).map(r => r.id));
  sc.donations.forEach(d => s += `<circle cx="${X(d.x)}" cy="${Y(d.y)}" r="${4 + Math.sqrt(Math.max(d.kg,1))/1.6}" fill="${rej.has(d.id)?"#94a3b8":"#ea580c"}" fill-opacity=".85" stroke="#fff"><title>${esc(d.donor)} · ${d.kg} kg ${d.category} · ready ${hm(d.ready_h)} · safe until ${d.safe_until_h>0?hm(d.safe_until_h):"expired"}${rej.has(d.id)?" · REJECTED":""}</title></circle>`);
  sc.ngos.forEach(n => s += `<rect x="${X(n.x)-7}" y="${Y(n.y)-7}" width="14" height="14" rx="3" fill="#15803d" stroke="#fff"><title>${esc(n.name)} · priority ${n.priority} · ${n.beneficiaries} people · open ${hm(n.open_h)}–${hm(n.close_h)}${n.cold_storage?" · cold storage":""}</title></rect><text x="${X(n.x)+9}" y="${Y(n.y)+4}" font-size="9.5" fill="#166534">${n.id}${"★".repeat(n.priority-1)}</text>`);
  s += `<rect x="${X(sc.hub.x)-9}" y="${Y(sc.hub.y)-9}" width="18" height="18" fill="#0f172a" rx="2"/><text x="${X(sc.hub.x)}" y="${Y(sc.hub.y)+4}" font-size="9" fill="#fff" text-anchor="middle">HUB</text>`;
  if (R) s += Object.keys(R.routes).filter(v=>R.routes[v].length).map((v,k) => `<text x="${24 + k*70}" y="550" font-size="11" fill="${VANC[Object.keys(R.routes).indexOf(v)%8]}" font-weight="700">— ${v}${RUN.lots.vans.find(x=>x.id===v)?.cold?" ❄":""}</text>`).join("");
  $("#map").innerHTML = s;
}
function renderChecks(){
  const ev = EVENTS.filter(e => e.kind === "verify"); if (!ev.length) return;
  $("#checks").innerHTML = ev.map(e => `<div style="margin-bottom:10px"><div class="small muted mono">${esc((e.message.match(/on (\w+):/)||[])[1])}</div>${e.data.results.map(c =>
    `<div style="display:flex;justify-content:space-between;padding:4px 0;border-bottom:1px solid var(--line2)"><span class="mono">${c.check}</span>${c.passed?'<span class="pill ok">pass</span>':`<span class="pill ${c.severity==="error"?"bad":"warn"}">${c.severity==="error"?"fail":"warn"} · ${c.n}</span>`}</div>${c.passed?"":`<div class="small" style="color:${c.severity==="error"?"var(--bad)":"var(--warn)"}">${esc(c.violations.slice(0,3).join(" · "))}</div>`}`).join("")}</div>`).join("");
}
function renderLots(){
  const L = RUN.lots; if (!L) return; const rej = Object.fromEntries(L.rejected.map(r => [r.id, r]));
  $("#lots").innerHTML = `<table><tr><th>Lot</th><th>Donor</th><th>Food</th><th>kg</th><th>Ready</th><th>Safe until</th><th>Cold</th><th>Safety screening</th></tr>${RUN.scenario.donations.map(d => `<tr><td class="mono">${d.id}</td><td>${esc(d.donor)}</td><td>${esc(String(d.category).replace("_"," "))}</td><td>${d.kg}</td><td>${hm(d.ready_h)}</td><td>${d.safe_until_h>0?hm(d.safe_until_h):"—"}</td><td>${d.needs_cold?"❄":""}</td>
    <td>${rej[d.id] ? `<span class="pill bad">rejected</span> <span class="small">${esc(rej[d.id].reasons.join("; "))}</span>` : '<span class="pill ok">accepted</span>'}</td></tr>`).join("")}</table>`;
}
function renderMatch(){
  const M = RUN.matches; if (!M) return; const N = Object.fromEntries(RUN.scenario.ngos.map(n => [n.id, n]));
  $("#match").innerHTML = `<table><tr><th>Lot</th><th>NGO</th><th>Priority</th><th>kg</th><th>Food</th><th>Earliest arrival</th><th>Must arrive by</th><th>Value/kg</th></tr>${M.map(m => `<tr><td class="mono">${m.donation}</td><td>${esc(N[m.ngo].name)}</td><td>${"★".repeat(N[m.ngo].priority)}</td><td>${m.kg}</td><td>${m.category.replace("_"," ")}</td><td>${m.earliest_arrival!=null?hm(m.earliest_arrival):"not checked"}</td><td>${hm(m.deadline)}</td><td>${m.value_per_kg}</td></tr>`).join("")}</table>`;
}
async function renderRoutes(){
  const R = RUN.routes; if (!R) return;
  if (RUN.status === "completed") { const sheets = await api(`/api/runs/${RUN.id}/records/route_sheet`);
    $("#rt").innerHTML = `<div class="grid g2">${sheets.map(s => `<div class="card"><div class="h"><h3>${s.van}${s.refrigerated?" · ❄ refrigerated":""}</h3><span class="muted small">${s.km} km · approved by ${esc(s.approved_by)}</span></div><table><tr><th>Time</th><th>Action</th><th>Where</th><th>kg</th><th>Load</th></tr>${s.stops.map(x=>`<tr><td class="mono">${x.time}</td><td>${x.action}</td><td>${x.where}</td><td>${x.kg} ${x.category.replace("_"," ")}</td><td>${x.load_after}</td></tr>`).join("")}</table></div>`).join("")}</div>`;
  } else $("#rt").innerHTML = `<p class="muted">Route sheets are issued after approval. Planned: ${Object.entries(R.routes).map(([v,s])=>`${v}: ${s.length} stops`).join(" · ")}${R.unrouted.length?` · unrouted: ${R.unrouted.join(", ")}`:""}</p>`;
}
function renderNgo(){
  const R = RUN.routes; if (!R) return; const got = {}; R.jobs.filter(j => !R.unrouted.includes(j.id)).forEach(j => got[j.ngo] = (got[j.ngo]||0) + j.kg);
  $("#ngo").innerHTML = `<table><tr><th>NGO</th><th>Priority</th><th>People</th><th>Window</th><th>Cold</th><th>Demand kg</th><th>Planned kg</th><th style="width:30%">Fulfilment</th></tr>${RUN.scenario.ngos.map(n => { const d = Object.values(n.demand_kg).reduce((a,b)=>a+b,0), f = Math.min(1,(got[n.id]||0)/Math.max(1,d));
    return `<tr><td>${esc(n.name)}</td><td>${"★".repeat(n.priority)}</td><td>${n.beneficiaries}</td><td>${hm(n.open_h)}–${hm(n.close_h)}</td><td>${n.cold_storage?"❄":""}</td><td>${d}</td><td>${got[n.id]||0}</td><td><div class="bars"><div class="row" style="grid-template-columns:1fr 50px"><div class="track"><div class="fill" style="width:${100*f}%;background:var(--accent)"></div></div><span>${pct(f)}</span></div></div></td></tr>`; }).join("")}</table>`;
}
function renderTl(){ const t0 = EVENTS[0]?.ts || 0; $("#timeline").innerHTML = EVENTS.map(e => `<li class="${e.kind}"><span class="ts">+${((e.ts-t0)*1000).toFixed(0)}ms</span><span class="ag">${esc(e.agent)}</span><span><span class="kind">${e.kind}</span>${esc(e.message)}</span></li>`).join(""); }
async function renderOut(){ if (RUN.status !== "completed") { $("#out").innerHTML = '<div class="empty">Messages are queued after approval.</div>'; return; }
  const o = await api(`/api/runs/${RUN.id}/records/outbox`);
  $("#out").innerHTML = `<div class="scroll"><table><tr><th>To</th><th>Message</th><th>Status</th></tr>${o.map(x=>`<tr><td>${esc(x.to)}</td><td class="small">${esc(x.text)}</td><td><span class="pill mute">${esc(x.status)}</span></td></tr>`).join("")}</table></div>`; }

function bars(items, max, fmt){ return `<div class="bars">${items.map(([l,v,c]) => `<div class="row"><span>${esc(l)}</span><div class="track"><div class="fill" style="width:${100*v/max}%;background:${c}"></div></div><span>${fmt(v)}</span></div>`).join("")}</div>`; }
async function loadEval(){
  const e = await api("/api/eval"); if (!e.available) { $("#evalBody").innerHTML = '<div class="empty">No results.</div>'; return; }
  $("#evalAt").textContent = `generated ${e.generated_at} · ${e.runtime_s}s`;
  const P = e.summary.policies, T = e.summary.tests, pols = Object.keys(P);
  const lab = {"baseline":"Nearest + direct (baseline)","greedy+ins":"Greedy + insertion","lp+direct":"LP + direct (ablation)","lp+ins":"LP + insertion (ours)"};
  const C = {"baseline":"#94a3b8","greedy+ins":"#f59e0b","lp+direct":"#93c5fd","lp+ins":"var(--accent)"};
  const mx = k => Math.max(...pols.map(p => P[p][k].mean));
  $("#evalBody").innerHTML = `<div class="grid g3">
    <div class="card"><div class="h"><h3>Safe kg delivered / evening</h3></div><div class="b">${bars(pols.map(p=>[lab[p],P[p].delivered_safe_kg.mean,C[p]]), mx("delivered_safe_kg"), v=>v.toFixed(0))}</div></div>
    <div class="card"><div class="h"><h3>High-priority NGO fulfilment</h3></div><div class="b">${bars(pols.map(p=>[lab[p],P[p].high_priority_fulfilment.mean,C[p]]), 1, pct)}</div></div>
    <div class="card"><div class="h"><h3>Safety violations / plan</h3></div><div class="b">${bars(pols.map(p=>[lab[p],P[p].violations.mean,C[p]]), Math.max(1,mx("violations")), v=>v.toFixed(1))}<p class="small muted">Late, unchilled or overloaded deliveries in the raw plan.</p></div></div></div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><div class="h"><h3>All metrics (mean of ${e.scenarios.length} scenarios)</h3></div><div class="scroll"><table><tr><th>Metric</th>${pols.map(p=>`<th>${lab[p]}</th>`).join("")}</tr>
      ${["delivered_safe_kg","priority_weighted_kg","perishable_rescue_rate","high_priority_fulfilment","km","kg_per_km","fulfilment_gini","violations","unsafe_or_late_kg","ms"].map(k=>`<tr><td class="mono">${k}</td>${pols.map(p=>`<td>${P[p][k].mean.toFixed(k.includes("rate")||k.includes("fulfil")||k.includes("gini")?3:1)}</td>`).join("")}</tr>`).join("")}</table></div></div>
    <div class="card"><div class="h"><h3>Paired tests (LP + insertion vs …)</h3></div><div class="scroll"><table><tr><th>Comparison</th><th>Mean Δ</th><th>W/T/L</th><th>p</th></tr>${Object.entries(T).map(([k,t])=>`<tr><td class="mono small">${k}</td><td>${(t.mean_diff>=0?"+":"")+t.mean_diff}</td><td>${t.wins}/${t.ties}/${t.losses}</td><td>${t.wilcoxon_p}</td></tr>`).join("")}</table></div></div></div>
  <div class="grid g2" style="margin-top:16px">
    <div class="card"><div class="h"><h3>Per-scenario safe kg</h3></div><div class="scroll"><table><tr><th>Scen.</th><th>Supply</th><th>Vans</th><th>Donated</th>${pols.map(p=>`<th>${p}</th>`).join("")}</tr>${e.scenarios.map(s=>`<tr><td>${s.name}</td><td>${s.supply_ratio}</td><td>${s.cold_vans}+${s.ambient_vans}</td><td>${s.donated_kg}</td>${pols.map(p=>`<td>${s.policies[p].delivered_safe_kg}</td>`).join("")}</tr>`).join("")}</table></div></div>
    <div class="card"><div class="h"><h3>Fault injection</h3></div><div class="scroll"><table><tr><th>Case</th><th>Seed</th><th>Status</th><th>Recovered from</th><th>Safe kg</th><th>Viol.</th></tr>${e.faults.map(f=>`<tr><td class="mono">${f.case}</td><td>${f.seed}</td><td>${sp(f.status)}</td><td class="small">${esc(f.failed_steps.join(", ")||"–")}</td><td>${f.delivered_safe_kg}</td><td>${f.final_violations}</td></tr>`).join("")}</table></div></div></div>`;
}
async function rerunEval(){ const b = $("#evalBtn"); b.disabled = true; b.innerHTML = '<span class="spin"></span> Running…'; try { await api("/api/eval/run", {method:"POST"}); await loadEval(); loadKpis(); } catch(e){ alert(e.message); } b.disabled = false; b.textContent = "Re-run evaluation"; }
async function loadRuns(){ const rs = await api("/api/runs");
  $("#runsTable").innerHTML = rs.length ? `<table><tr><th>Run</th><th>Scenario</th><th>Status</th><th>Created</th><th></th></tr>${rs.map(r=>`<tr><td class="mono">${r.id}</td><td>${esc(r.title)}</td><td>${sp(r.status)}</td><td class="small muted">${new Date(r.created*1000).toLocaleString()}</td><td><a href="#console/${r.id}" onclick="setTimeout(async()=>load(await api('/api/runs/${r.id}')),0)">Open →</a></td></tr>`).join("")}</table>` : '<div class="empty">No runs yet.</div>'; }
boot();
