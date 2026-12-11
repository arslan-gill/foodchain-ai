"""
FoodChain AI evaluation harness (all numbers in eval/results/ come from here).

  python -m eval.run_eval

E1  4 policies x 12 synthetic evening scenarios (supply/demand ratio x fleet size x seed):
      baseline        nearest-NGO matching + one-job-at-a-time dispatch (no checks)
      greedy+ins      priority greedy matching + PDPTW insertion routing
      lp+direct       LP matching + checked one-job dispatch       (routing ablation)
      lp+ins          LP matching + PDPTW insertion routing        (FoodChain AI)
    Every plan is scored by simulating it: food arriving after its safe-until time,
    after the NGO closes, or without cold chain counts as NOT delivered.
E2  Fault injection through the agent runtime.
"""
from __future__ import annotations

import itertools
import json
import statistics as st
import sys
import time
from pathlib import Path

from scipy.stats import wilcoxon

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fc.optimize import evaluate, make_jobs, match_greedy, match_lp, route_direct, route_insertion  # noqa: E402
from fc.pipeline import GOAL, build_runtime, corrupt, t_screen  # noqa: E402
from fc.store import Store  # noqa: E402
from fc.world import generate  # noqa: E402

OUT = ROOT / "eval" / "results"
SCEN = [{"name": f"F{k + 1:02d}", "seed": 300 + k, "supply_ratio": s, "cold_vans": f[0], "ambient_vans": f[1]}
        for k, (s, f, _) in enumerate(itertools.product([0.7, 1.0, 1.4], [(1, 1), (2, 2)], [0, 1]))]
POLICIES = ["baseline", "greedy+ins", "lp+direct", "lp+ins"]
KEYS = ["delivered_safe_kg", "priority_weighted_kg", "perishable_rescue_rate", "high_priority_fulfilment", "km", "kg_per_km",
        "fulfilment_gini", "violations", "unsafe_or_late_kg"]


class _Ctx:
    config = {}


def screened(sc):
    return t_screen({"scenario": sc}, _Ctx())["lots"]


def run_policy(pol, sc, lots):
    t0 = time.perf_counter()
    dons, ngos, vans = lots["donations"], lots["ngos"], lots["vans"]
    if pol == "baseline":
        m = match_greedy(dons, ngos, "nearest")
    elif pol == "greedy+ins":
        m = match_greedy(dons, ngos, "priority")
    else:
        m = match_lp(dons, ngos)
    jobs = make_jobs(m, dons, ngos)
    r = route_insertion(jobs, vans) if pol.endswith("ins") else route_direct(jobs, vans, safe=(pol != "baseline"))
    res = evaluate(sc, jobs, r)
    res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return res


def e1():
    rows = []
    for s in SCEN:
        sc = generate(seed=s["seed"], supply_ratio=s["supply_ratio"], cold_vans=s["cold_vans"], ambient_vans=s["ambient_vans"])
        lots = screened(sc)
        row = {**s, "donated_kg": sum(d["kg"] for d in sc["donations"]), "accepted_kg": sum(d["kg"] for d in lots["donations"]),
               "policies": {p: run_policy(p, sc, lots) for p in POLICIES}}
        rows.append(row)
        print(f"  {s['name']} supply={s['supply_ratio']} vans={s['cold_vans'] + s['ambient_vans']}: " +
              ", ".join(f"{p}={row['policies'][p]['delivered_safe_kg']}kg/{row['policies'][p]['violations']}v" for p in POLICIES))
    return rows


def summarize(rows):
    S = {"policies": {p: {k: {"mean": round(st.mean(r["policies"][p][k] for r in rows), 4),
                              "std": round(st.pstdev(r["policies"][p][k] for r in rows), 4)} for k in KEYS + ["ms"]} for p in POLICIES},
         "tests": {}}
    for base in ["baseline", "greedy+ins", "lp+direct"]:
        for k in ["delivered_safe_kg", "priority_weighted_kg", "perishable_rescue_rate", "km"]:
            a = [r["policies"]["lp+ins"][k] for r in rows]; b = [r["policies"][base][k] for r in rows]
            d = [x - y for x, y in zip(a, b)]
            try:
                p = float(wilcoxon(a, b, zero_method="zsplit").pvalue) if any(abs(x) > 1e-9 for x in d) else 1.0
            except ValueError:
                p = 1.0
            S["tests"][f"lp+ins_vs_{base}:{k}"] = {"mean_diff": round(st.mean(d), 3), "wins": sum(x > 1e-9 for x in d),
                                                   "ties": sum(abs(x) <= 1e-9 for x in d), "losses": sum(x < -1e-9 for x in d), "wilcoxon_p": round(p, 5)}
    S["by_supply"] = {str(sr): {p: round(st.mean(r["policies"][p]["delivered_safe_kg"] for r in rows if r["supply_ratio"] == sr), 1)
                                for p in POLICIES} for sr in sorted({r["supply_ratio"] for r in rows})}
    S["by_fleet"] = {str(v): {p: round(st.mean(r["policies"][p]["delivered_safe_kg"] for r in rows if r["cold_vans"] + r["ambient_vans"] == v), 1)
                              for p in POLICIES} for v in sorted({r["cold_vans"] + r["ambient_vans"] for r in rows})}
    return S


def e2():
    cases = [("solver_failure", {"faults": ["solver_failure"]}, False), ("routing_failure", {"faults": ["routing_failure"]}, False),
             ("solver+routing_failure", {"faults": ["solver_failure", "routing_failure"]}, False),
             ("cold_van_breakdown", {"faults": ["cold_van_breakdown"]}, False), ("corrupt_donation_records", {}, True),
             ("forced_nearest_matcher", {"matcher": "nearest"}, False)]
    out = []
    for (name, cfg, bad), seed in itertools.product(cases, [401, 402]):
        sc = generate(seed=seed)
        if bad:
            sc = corrupt(sc)
        rt = build_runtime(Store())
        run = rt.start(GOAL, {"scenario": sc}, cfg)
        if run["status"] == "awaiting_approval":
            run = rt.decide(run["id"], True, by="eval-harness (auto-approve)")
        imp = run["state"].get("impact", {})
        out.append({"case": name, "seed": seed, "status": run["status"], "recoveries": run["recoveries"],
                    "failed_steps": [f"{x['tool']}:{x['status']}" for x in run["steps"] if x["status"] != "ok"],
                    "delivered_safe_kg": imp.get("delivered_safe_kg"), "final_violations": imp.get("violations"),
                    "rejected_lots": len(run["state"]["lots"]["rejected"]) if "lots" in run["state"] else None})
    return out


def write_md(R):
    S = R["summary"]
    lab = {"baseline": "Nearest NGO + direct dispatch (baseline)", "greedy+ins": "Priority greedy + insertion routing",
           "lp+direct": "LP + checked direct dispatch (ablation)", "lp+ins": "LP + insertion routing (FoodChain AI)"}
    L = ["# FoodChain AI — Evaluation results", "", f"Generated by `python -m eval.run_eval` on {R['generated_at']}. Synthetic scenarios.", "",
         "## E1 · Policies on 12 scenarios (plans scored by simulation)", "",
         "| Policy | Safe kg delivered | Priority-weighted kg | Perishable rescue rate | High-priority NGO fulfilment | km | kg/km | Gini | Violations | Unsafe/late kg |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for p in POLICIES:
        v = S["policies"][p]
        L.append(f"| {lab[p]} | {v['delivered_safe_kg']['mean']:.1f} ± {v['delivered_safe_kg']['std']:.1f} | {v['priority_weighted_kg']['mean']:.1f} | "
                 f"{v['perishable_rescue_rate']['mean']:.3f} | {v['high_priority_fulfilment']['mean']:.3f} | {v['km']['mean']:.1f} | {v['kg_per_km']['mean']:.2f} | "
                 f"{v['fulfilment_gini']['mean']:.3f} | {v['violations']['mean']:.1f} | {v['unsafe_or_late_kg']['mean']:.1f} |")
    L += ["", "### Paired tests (LP + insertion vs others)", "", "| Comparison | Mean diff | W/T/L | Wilcoxon p |", "|---|---|---|---|"]
    for k, t in S["tests"].items():
        L.append(f"| {k} | {t['mean_diff']:+.3f} | {t['wins']}/{t['ties']}/{t['losses']} | {t['wilcoxon_p']} |")
    L += ["", "### Safe kg by supply/demand ratio", "", "| Supply/demand | " + " | ".join(POLICIES) + " |", "|---|---|---|---|---|"]
    for k, v in S["by_supply"].items():
        L.append(f"| {k} | " + " | ".join(f"{v[p]:.1f}" for p in POLICIES) + " |")
    L += ["", "### Safe kg by fleet size", "", "| Vans | " + " | ".join(POLICIES) + " |", "|---|---|---|---|---|"]
    for k, v in S["by_fleet"].items():
        L.append(f"| {k} | " + " | ".join(f"{v[p]:.1f}" for p in POLICIES) + " |")
    L += ["", "## E2 · Fault injection", "", "| Case | Seed | Status | Recoveries | Failed / rejected steps | Safe kg | Final violations |", "|---|---|---|---|---|---|---|"]
    for f in R["faults"]:
        L.append(f"| {f['case']} | {f['seed']} | {f['status']} | {f['recoveries']} | {', '.join(f['failed_steps']) or '–'} | {f['delivered_safe_kg']} | {f['final_violations']} |")
    (OUT / "RESULTS.md").write_text("\n".join(L) + "\n")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    print("E1 policies…"); rows = e1()
    print("E2 faults…"); fl = e2()
    R = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"), "runtime_s": round(time.time() - t0, 1), "scenarios": rows,
         "summary": summarize(rows), "faults": fl}
    (OUT / "results.json").write_text(json.dumps(R, indent=2))
    write_md(R)
    print((OUT / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
