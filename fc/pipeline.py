"""
FoodChain AI agents, tools and verifiers.

  Safety Agent     screen_donations                    -> lots (+ rejected with reasons)
  Matching Agent   match_lp | match_greedy             -> matches
  Routing Agent    route_insertion | route_direct      -> routes
  Impact Agent     impact_estimate                     -> impact
  Dispatch Agent   dispatch_routes  [HUMAN APPROVAL]   -> dispatch
  Comms Agent      notify_partners                     -> notifications
"""
from __future__ import annotations

import copy

from .agentcore import Check, Runtime, Tool, ToolError
from .optimize import evaluate, make_jobs, match_greedy, match_lp, pair_info, route_direct, route_insertion, simulate
from .world import CATS, HORIZON

GOAL = ["notifications", "impact"]


def faults(ctx):
    return set(ctx.config.get("faults", []))


def _vans(state, ctx):
    vans = state["scenario"]["vans"]
    if "cold_van_breakdown" in faults(ctx):
        vans = [v for v in vans if not v["cold"]][:] + [v for v in vans if v["cold"]][1:]
    return vans


def t_screen(state, ctx):
    sc = state["scenario"]
    ok, rej = [], []
    for d in sc["donations"]:
        why = []
        if not isinstance(d.get("kg"), (int, float)) or d["kg"] <= 0:
            why.append(f"invalid quantity {d.get('kg')}")
        if d.get("category") not in CATS:
            why.append(f"unknown category {d.get('category')}")
        if d.get("safe_until_h", -1) <= 0:
            why.append("already past safe-until time")
        if not d.get("temp_log_ok", True):
            why.append("temperature log broken (cold/hot-holding not assured)")
        if d.get("category") in CATS and d.get("needs_cold") != CATS[d["category"]][2]:
            why.append("cold-chain flag inconsistent with category; corrected")
            d = dict(d, needs_cold=CATS[d["category"]][2])
            why = why[:-1] if len(why) == 1 else why
        reach = [n["id"] for n in sc["ngos"] if pair_info(d, n)[0]] if not why else []
        if not why and not reach:
            why.append("no NGO can receive it safely in time (category / cold storage / deadline)")
        if why:
            rej.append({"id": d["id"], "donor": d.get("donor"), "category": d.get("category"), "kg": d.get("kg"), "reasons": why})
        else:
            ok.append(d)
    vans = _vans(state, ctx)
    return {"lots": {"donations": ok, "rejected": rej, "vans": vans, "ngos": sc["ngos"]},
            "_log": [f"{len(ok)} lots accepted ({sum(d['kg'] for d in ok)} kg), {len(rej)} rejected"] +
                    [f"Rejected {r['id']} ({r['donor']}): {'; '.join(r['reasons'])}" for r in rej[:5]] +
                    ([f"Fleet: {len(vans)} vans available ({sum(v['cold'] for v in vans)} refrigerated)"]),
            "_metrics": {"accepted": len(ok), "rejected": len(rej)}}


def _match(kind):
    def fn(state, ctx):
        if kind == "lp" and "solver_failure" in faults(ctx):
            raise ToolError("LP solver unavailable (injected fault)")
        L = state["lots"]
        m = match_lp(L["donations"], L["ngos"]) if kind == "lp" else match_greedy(L["donations"], L["ngos"], kind)
        return {"matches": m, "_log": [f"{kind.upper()} matched {sum(x['kg'] for x in m)} kg in {len(m)} flows to "
                                       f"{len({x['ngo'] for x in m})} NGOs"], "_metrics": {"flows": len(m), "kg": sum(x["kg"] for x in m)}}
    return fn


def _route(kind):
    def fn(state, ctx):
        if kind == "insertion" and "routing_failure" in faults(ctx):
            raise ToolError("route optimiser crashed (injected fault)")
        L = state["lots"]
        jobs = make_jobs(state["matches"], L["donations"], L["ngos"])
        r = route_insertion(jobs, L["vans"]) if kind == "insertion" else route_direct(jobs, L["vans"], safe=True)
        r["jobs"] = jobs
        km = sum(simulate(v, r["routes"][v["id"]], jobs, strict=False)[1] for v in L["vans"])
        return {"routes": r, "_log": [f"{r['method']}: {len(jobs) - len(r['unrouted'])}/{len(jobs)} jobs routed on "
                                      f"{sum(1 for s in r['routes'].values() if s)} vans, {km:.1f} km"] +
                                     ([f"{len(r['unrouted'])} job(s) could not be routed safely: {', '.join(r['unrouted'][:6])}"] if r["unrouted"] else []),
                "_metrics": {"jobs": len(jobs), "unrouted": len(r["unrouted"]), "km": round(km, 1)}}
    return fn


def t_impact(state, ctx):
    sc = dict(state["scenario"]); sc["vans"] = state["lots"]["vans"]
    m = evaluate(sc, state["routes"]["jobs"], state["routes"])
    m["assumptions"] = "meals = kg / category portion weight (0.4–0.6 kg); estimates, not measured outcomes"
    return {"impact": m, "_log": [f"Plan delivers {m['delivered_safe_kg']} kg safely (~{m['meals_est']} meals), "
                                  f"perishable rescue {m['perishable_rescue_rate'] * 100:.0f}%, {m['km']} km"]}


def approval_summary(state):
    r, imp = state["routes"], state.get("impact", {})
    return {"routing": r["method"], "vans_used": [v for v, s in r["routes"].items() if s],
            "stops": sum(len(s) for s in r["routes"].values()), "kg": imp.get("delivered_safe_kg"), "km": imp.get("km"),
            "unrouted_jobs": len(r["unrouted"]), "rejected_lots": len(state["lots"]["rejected"]),
            "ngos_served": len({j["ngo"] for j in r["jobs"] if j["id"] not in r["unrouted"]})}


def _clock(h):
    m = round((18 + h) * 60) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def t_dispatch(state, ctx):
    r = state["routes"]; J = {j["id"]: j for j in r["jobs"]}
    V = {v["id"]: v for v in state["lots"]["vans"]}
    ap = ctx.run["approvals"].get("dispatch_routes", {})
    sheets = []
    for vid, st in r["routes"].items():
        if not st:
            continue
        _, km, tl, _ = simulate(V[vid], st, r["jobs"])
        sheet = {"van": vid, "refrigerated": V[vid]["cold"], "km": km, "approved_by": ap.get("by"),
                 "stops": [{"time": _clock(s["t"]), "action": "pick up" if s["kind"] == "P" else "deliver",
                            "job": s["job"], "where": J[s["job"]]["donation"] if s["kind"] == "P" else J[s["job"]]["ngo"],
                            "kg": J[s["job"]]["kg"], "category": J[s["job"]]["category"], "load_after": s["load"]} for s in tl]}
        ctx.runtime.store.add_record(ctx.run["id"], "route_sheet", sheet)
        sheets.append(sheet)
    return {"dispatch": sheets, "_log": [f"Issued {len(sheets)} route sheets (approved by {ap.get('by')})"]}


def t_notify(state, ctx):
    out = []
    D = {d["id"]: d for d in state["lots"]["donations"]}
    N = {n["id"]: n for n in state["lots"]["ngos"]}
    for sh in state["dispatch"]:
        for s in sh["stops"]:
            if s["action"] == "pick up":
                msg = {"to": D[s["where"]]["donor"], "text": f"FoodChain: van {sh['van']} will collect {s['kg']} kg {s['category'].replace('_', ' ')} at ~{s['time']}."}
            else:
                msg = {"to": N[s["where"]]["name"], "text": f"FoodChain: {s['kg']} kg {s['category'].replace('_', ' ')} arriving ~{s['time']} by van {sh['van']}."}
            msg["status"] = "queued — no messaging gateway configured"
            ctx.runtime.store.add_record(ctx.run["id"], "outbox", msg); out.append(msg)
    for r in state["lots"]["rejected"]:
        msg = {"to": r["donor"], "text": f"FoodChain: thank you — we could not accept {r['id']} today ({r['reasons'][0]}).",
               "status": "queued — no messaging gateway configured"}
        ctx.runtime.store.add_record(ctx.run["id"], "outbox", msg); out.append(msg)
    return {"notifications": out, "_log": [f"Queued {len(out)} messages to donors and NGOs (not sent)"]}


# ------------------------------------------------------------------ verifiers
def c_match_feasible(state):
    L = state["lots"]; D = {d["id"]: d for d in L["donations"]}; N = {n["id"]: n for n in L["ngos"]}
    v, used_d, used_nc, used_n = [], {}, {}, {}
    for m in state["matches"]:
        d, n = D[m["donation"]], N[m["ngo"]]
        info, why = pair_info(d, n)
        if not info:
            v.append(f"{m['donation']}→{m['ngo']}: {why}")
        used_d[d["id"]] = used_d.get(d["id"], 0) + m["kg"]
        used_nc[(n["id"], d["category"])] = used_nc.get((n["id"], d["category"]), 0) + m["kg"]
        used_n[n["id"]] = used_n.get(n["id"], 0) + m["kg"]
    v += [f"{k} over-allocated" for k, q in used_d.items() if q > D[k]["kg"]]
    v += [f"{n} receives {q} kg {c} > demand" for (n, c), q in used_nc.items() if q > N[n]["demand_kg"].get(c, 0)]
    v += [f"{n} over capacity" for n, q in used_n.items() if q > N[n]["capacity_kg"]]
    return v


def c_routes_safe(state):
    r = state["routes"]; v = []
    for van in state["lots"]["vans"]:
        _, _, _, vv = simulate(van, r["routes"][van["id"]], r["jobs"])
        v += vv
    return v


def c_complete(state):
    r = state["routes"]
    seen = {}
    for st in r["routes"].values():
        for jid, k in st:
            seen.setdefault(jid, set()).add(k)
    return [f"{j} incomplete (needs both pickup and delivery)" for j, ks in seen.items() if ks != {"P", "D"}]


def c_unrouted(state):
    r = state["routes"]
    return [f"{len(r['unrouted'])} matched job(s) not routable: {sum(j['kg'] for j in r['jobs'] if j['id'] in r['unrouted'])} kg will not move"] if r["unrouted"] else []


def c_fairness(state):
    i = state["impact"]
    return [f"fulfilment inequality across NGOs is high (Gini {i['fulfilment_gini']})"] if i["fulfilment_gini"] > 0.5 else []


def build_runtime(store) -> Runtime:
    tools = [
        Tool("screen_donations", "Safety Agent", ("scenario",), ("lots",), t_screen, "Food-safety & data screening of donated lots"),
        Tool("match_lp", "Matching Agent", ("lots",), ("matches",), _match("lp"), "Priority-weighted LP over safe donor–NGO pairs", preference=0,
             available=lambda c: (c.get("matcher") not in ("greedy", "nearest"), "operator chose another matcher")),
        Tool("match_nearest", "Matching Agent", ("lots",), ("matches",), _match("nearest"), "Baseline: nearest NGO (only if forced)", preference=-1,
             available=lambda c: (c.get("matcher") == "nearest", "not requested")),
        Tool("match_greedy", "Matching Agent", ("lots",), ("matches",), _match("priority"), "Priority/deadline greedy (fallback)", preference=1),
        Tool("route_insertion", "Routing Agent", ("matches", "lots"), ("routes",), _route("insertion"),
             "Pickup-and-delivery cheapest insertion with time windows, capacity, cold chain", preference=0),
        Tool("route_direct", "Routing Agent", ("matches", "lots"), ("routes",), _route("direct"), "One-job-at-a-time dispatch with safety checks (fallback)", preference=1),
        Tool("impact_estimate", "Impact Agent", ("routes",), ("impact",), t_impact, "Simulate the plan: safe kg, waste, km, fairness"),
        Tool("dispatch_routes", "Dispatch Agent", ("routes", "impact"), ("dispatch",), t_dispatch, "Issue route sheets to drivers",
             consequential=True, approval_summary=approval_summary),
        Tool("notify_partners", "Comms Agent", ("dispatch",), ("notifications",), t_notify, "Queue donor/NGO messages (outbox)"),
    ]
    checks = [
        Check("match_feasibility", "matches", c_match_feasible),
        Check("route_food_safety", "routes", c_routes_safe),
        Check("route_completeness", "routes", c_complete),
        Check("unrouted_food", "routes", c_unrouted, "warning"),
        Check("fairness", "impact", c_fairness, "warning"),
    ]
    return Runtime(tools, checks, store)


def corrupt(sc):
    sc = copy.deepcopy(sc)
    sc["donations"][0]["kg"] = -20
    sc["donations"][1]["category"] = "mystery_box"
    return sc
