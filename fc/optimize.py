"""
Matching (donation lots -> NGOs) and routing (pickup-and-delivery with time windows).

Matching
  lp       — linear program (scipy.optimize.linprog / HiGHS), splittable kg:
             max Σ v_dn x_dn,  v_dn = priority_w(n) · nutrition(cat d) − 0.05 · t(d,n)
             s.t. Σ_n x_dn ≤ kg_d;  Σ_{d∈cat c} x_dn ≤ demand_{n,c};  Σ_d x_dn ≤ capacity_n;  x ≥ 0
             pairs exist only if category accepted, cold chain possible, and the
             earliest possible arrival beats min(safe-until, closing) − 15 min.
  greedy   — priority/deadline-ordered greedy on the same feasible pairs (fallback)
  nearest  — baseline: nearest accepting NGO with remaining demand; ignores time,
             priority and cold storage (how ad-hoc WhatsApp coordination behaves)

Routing
  insertion — cheapest-insertion heuristic for the pickup-and-delivery problem
              with time windows, capacity, cold-chain and shift constraints
  direct    — baseline: one job at a time, earliest-free van, no feasibility checks
"""
from __future__ import annotations

import math
import time

import numpy as np

from .world import CATS, HUB, PRIORITY_W, tt, dist

MARGIN = 0.25
SERVICE = 0.1
MIN_LOT = 3


def P(o):
    return (o["x"], o["y"])


def pair_info(d, n, hub=HUB):
    if d["category"] not in n["accepts"] or n["demand_kg"].get(d["category"], 0) <= 0:
        return None, "category not accepted"
    if d["needs_cold"] and not n["cold_storage"]:
        return None, "needs cold storage"
    pick = max(d["ready_h"], tt(hub, P(d)))
    arr = max(pick + SERVICE + tt(P(d), P(n)), n["open_h"])
    deadline = min(d["safe_until_h"], n["close_h"]) - MARGIN
    if arr > deadline:
        return None, "cannot arrive in time"
    return {"t": tt(P(d), P(n)), "earliest_arrival": round(arr, 3), "deadline": round(deadline, 3)}, ""


def value(d, n):
    return PRIORITY_W[n["priority"]] * CATS[d["category"]][3]


def _feasible_pairs(dons, ngos):
    out = []
    for d in dons:
        for n in ngos:
            info, _ = pair_info(d, n)
            if info:
                out.append((d, n, info))
    return out


def match_lp(dons, ngos):
    from scipy.optimize import linprog
    pairs = _feasible_pairs(dons, ngos)
    if not pairs:
        return []
    c = -np.array([value(d, n) - 0.05 * info["t"] for d, n, info in pairs])
    rows, ub = [], []
    for d in dons:
        r = [1.0 if p[0] is d else 0.0 for p in pairs]
        if any(r): rows.append(r); ub.append(d["kg"])
    for n in ngos:
        for cat in CATS:
            r = [1.0 if (p[1] is n and p[0]["category"] == cat) else 0.0 for p in pairs]
            if any(r): rows.append(r); ub.append(n["demand_kg"].get(cat, 0))
        r = [1.0 if p[1] is n else 0.0 for p in pairs]
        if any(r): rows.append(r); ub.append(n["capacity_kg"])
    res = linprog(c, A_ub=np.array(rows), b_ub=np.array(ub), bounds=(0, None), method="highs")
    if res.status != 0:
        raise RuntimeError(f"LP failed: {res.message}")
    out = []
    for (d, n, info), x in zip(pairs, res.x):
        kg = int(math.floor(x + 1e-6))
        if kg >= MIN_LOT:
            out.append({"donation": d["id"], "ngo": n["id"], "kg": kg, "category": d["category"], **info,
                        "value_per_kg": round(value(d, n), 3)})
    return out


def match_greedy(dons, ngos, order="priority"):
    rem_d = {d["id"]: d["kg"] for d in dons}
    rem_n = {n["id"]: dict(n["demand_kg"]) for n in ngos}
    cap_n = {n["id"]: n["capacity_kg"] for n in ngos}
    if order == "nearest":
        out = []
        for d in sorted(dons, key=lambda d: d["ready_h"]):
            for n in sorted(ngos, key=lambda n: dist(P(d), P(n))):
                if d["category"] not in n["accepts"]:
                    continue
                q = min(rem_d[d["id"]], rem_n[n["id"]].get(d["category"], 0), cap_n[n["id"]])
                if q >= MIN_LOT:
                    rem_d[d["id"]] -= q; rem_n[n["id"]][d["category"]] -= q; cap_n[n["id"]] -= q
                    out.append({"donation": d["id"], "ngo": n["id"], "kg": q, "category": d["category"], "t": round(tt(P(d), P(n)), 3),
                                "earliest_arrival": None, "deadline": round(min(d["safe_until_h"], n["close_h"]) - MARGIN, 3),
                                "value_per_kg": round(value(d, n), 3)})
                if rem_d[d["id"]] < MIN_LOT:
                    break
        return out
    pairs = sorted(_feasible_pairs(dons, ngos), key=lambda p: (-value(p[0], p[1]), p[2]["deadline"], p[2]["t"]))
    out = []
    for d, n, info in pairs:
        q = min(rem_d[d["id"]], rem_n[n["id"]].get(d["category"], 0), cap_n[n["id"]])
        if q >= MIN_LOT:
            rem_d[d["id"]] -= q; rem_n[n["id"]][d["category"]] -= q; cap_n[n["id"]] -= q
            out.append({"donation": d["id"], "ngo": n["id"], "kg": q, "category": d["category"], **info, "value_per_kg": round(value(d, n), 3)})
    return out


# ------------------------------------------------------------------ routing
def make_jobs(matches, dons, ngos, max_kg=300):
    D = {d["id"]: d for d in dons}; N = {n["id"]: n for n in ngos}
    jobs = []
    for m in matches:
        d, n = D[m["donation"]], N[m["ngo"]]
        left = m["kg"]
        while left > 0:
            q = min(left, max_kg)
            jobs.append({"id": f"J{len(jobs):03d}", "donation": d["id"], "ngo": n["id"], "kg": q, "cold": d["needs_cold"],
                         "category": d["category"], "p": P(d), "d": P(n), "ready": d["ready_h"], "open": n["open_h"],
                         "deadline": min(d["safe_until_h"], n["close_h"]) - MARGIN, "safe_until": d["safe_until_h"],
                         "close": n["close_h"], "value": q * value(d, n)})
            left -= q
    return jobs


def simulate(van, stops, jobs, strict=True):
    """stops: list of [job_id, 'P'|'D']. Returns (ok, km, timeline, violations)."""
    J = {j["id"]: j for j in jobs}
    t, load, pos, km = 0.0, 0, HUB, 0.0
    tl, viol, picked = [], [], set()
    for jid, kind in stops:
        j = J[jid]
        nxt = j["p"] if kind == "P" else j["d"]
        km += dist(pos, nxt); t += tt(pos, nxt); pos = nxt
        if kind == "P":
            t = max(t, j["ready"]); load += j["kg"]; picked.add(jid)
            if j["cold"] and not van["cold"]:
                viol.append(f"{jid}: chilled food in non-refrigerated van {van['id']}")
            if load > van["cap_kg"]:
                viol.append(f"{van['id']} overloaded: {load} > {van['cap_kg']} kg")
        else:
            if jid not in picked:
                viol.append(f"{jid}: delivery before pickup")
            t = max(t, j["open"]); load -= j["kg"]
            if t > j["safe_until"]:
                viol.append(f"{jid}: arrives {t:.2f}h after safe-until {j['safe_until']:.2f}h (unsafe)")
            elif t > j["close"]:
                viol.append(f"{jid}: arrives {t:.2f}h after NGO closes {j['close']:.2f}h")
            elif t > j["deadline"] + 1e-9 and strict:
                viol.append(f"{jid}: misses 15-min safety margin")
        tl.append({"job": jid, "kind": kind, "t": round(t, 3), "load": load})
        t += SERVICE
    km += dist(pos, HUB); t += tt(pos, HUB)
    if t > van["shift_end_h"] + 1e-9:
        viol.append(f"{van['id']} returns {t:.2f}h after shift end")
    return (not viol), round(km, 2), tl, viol


def route_insertion(jobs, vans):
    t0 = time.perf_counter()
    routes = {v["id"]: [] for v in vans}
    V = {v["id"]: v for v in vans}
    km = {v["id"]: 0.0 for v in vans}
    unrouted = []
    for j in sorted(jobs, key=lambda j: (j["deadline"] - j["ready"] > 2, -j["value"], j["deadline"])):
        best = None
        for vid, st in routes.items():
            v = V[vid]
            if j["cold"] and not v["cold"]:
                continue
            for i in range(len(st) + 1):
                for k in range(i + 1, len(st) + 2):
                    cand = st[:i] + [[j["id"], "P"]] + st[i:]
                    cand = cand[:k] + [[j["id"], "D"]] + cand[k:]
                    ok, kmc, _, _ = simulate(v, cand, jobs)
                    if ok:
                        delta = kmc - km[vid]
                        if best is None or delta < best[0]:
                            best = (delta, vid, cand, kmc)
        if best:
            _, vid, cand, kmc = best
            routes[vid] = cand; km[vid] = kmc
        else:
            unrouted.append(j["id"])
    return {"method": "pdptw_cheapest_insertion", "routes": routes, "unrouted": unrouted,
            "ms": round((time.perf_counter() - t0) * 1000, 1)}


def route_direct(jobs, vans, safe=False):
    """One job at a time (pickup then delivery) on the earliest-free compatible van.
    safe=False: naive baseline, no feasibility checks (violations are counted by the scorer).
    safe=True : runtime fallback; skips jobs whose trip would break safety/cold/shift rules."""
    V = {v["id"]: v for v in vans}
    routes = {v["id"]: [] for v in vans}
    free = {v["id"]: 0.0 for v in vans}
    unrouted = []
    for j in sorted(jobs, key=lambda j: j["deadline"]) if safe else jobs:
        cands = [vid for vid in free if (not safe) or (not j["cold"] or V[vid]["cold"])]
        placed = False
        for vid in sorted(cands, key=free.get):
            cand = routes[vid] + [[j["id"], "P"], [j["id"], "D"]]
            if safe and not simulate(V[vid], cand, jobs)[0]:
                continue
            routes[vid] = cand
            _, _, tl, _ = simulate(V[vid], cand, jobs, strict=False)
            free[vid] = tl[-1]["t"]
            placed = True
            break
        if not placed:
            unrouted.append(j["id"])
    return {"method": "direct_single_job" + ("_checked" if safe else ""), "routes": routes, "unrouted": unrouted, "ms": 0.0}


def evaluate(sc, jobs, routing):
    """Score a plan: what actually arrives safely, waste, distance, fairness."""
    D = {d["id"]: d for d in sc["donations"]}
    N = {n["id"]: n for n in sc["ngos"]}
    V = {v["id"]: v for v in sc["vans"]}
    J = {j["id"]: j for j in jobs}
    safe_kg, late_kg, km, viol = {}, 0, 0.0, []
    for vid, st in routing["routes"].items():
        ok, k, tl, vv = simulate(V[vid], st, jobs, strict=False)
        km += k; viol += vv
        for s in tl:
            if s["kind"] != "D":
                continue
            j = J[s["job"]]
            cold_ok = (not j["cold"]) or V[vid]["cold"]
            if s["t"] <= j["safe_until"] and s["t"] <= j["close"] and cold_ok and (not j["cold"] or N[j["ngo"]]["cold_storage"]):
                safe_kg[j["ngo"]] = safe_kg.get(j["ngo"], 0) + j["kg"]
                safe_kg.setdefault("_by_don", {}).setdefault(j["donation"], 0)
                safe_kg["_by_don"][j["donation"]] += j["kg"]
            else:
                late_kg += j["kg"]
    by_don = safe_kg.pop("_by_don", {})
    delivered = sum(safe_kg.values())
    valid = [d for d in sc["donations"] if d.get("category") in CATS and isinstance(d.get("kg"), (int, float)) and d["kg"] > 0 and d["safe_until_h"] > 0 and d["temp_log_ok"]]
    perishable = [d for d in valid if d["safe_until_h"] < 24]
    per_kg = sum(d["kg"] for d in perishable)
    per_saved = sum(by_don.get(d["id"], 0) for d in perishable)
    wsum = sum(PRIORITY_W[N[n]["priority"]] * kg for n, kg in safe_kg.items())
    fr = [min(1.0, safe_kg.get(n["id"], 0) / max(1, sum(n["demand_kg"].values()))) for n in sc["ngos"]]
    gini = (sum(abs(a - b) for a in fr for b in fr) / (2 * len(fr) ** 2 * max(1e-9, sum(fr) / len(fr)))) if sum(fr) else 0.0
    meals = sum(by_don.get(d["id"], 0) / CATS[d["category"]][4] for d in valid)
    hi = [n for n in sc["ngos"] if n["priority"] == 3]
    return {"delivered_safe_kg": delivered, "unsafe_or_late_kg": late_kg,
            "perishable_rescue_rate": round(per_saved / max(1, per_kg), 4),
            "perishable_wasted_kg": per_kg - per_saved, "priority_weighted_kg": round(wsum, 1),
            "meals_est": int(meals), "km": round(km, 1), "kg_per_km": round(delivered / max(1, km), 2),
            "fulfilment_gini": round(gini, 4),
            "high_priority_fulfilment": round(sum(min(1, safe_kg.get(n["id"], 0) / max(1, sum(n["demand_kg"].values()))) for n in hi) / max(1, len(hi)), 4),
            "violations": len(viol), "unrouted_jobs": len(routing["unrouted"])}
