# FoodChain AI architecture

```
 donated lots ─► Safety Agent ─► Matching Agent ─► Routing Agent ─► Impact Agent ─► [COORDINATOR] ─► Dispatch ─► Comms
                 screen          lp | greedy       insertion |       simulate plan     approve/reject   route sheets  outbox
                 (reject unsafe) (nearest: forced) direct(checked)
                      └──────── verifier after each step: error → rollback, ban tool, re-plan ────────┘
```

## Feasibility of a donor–NGO pair (`fc/optimize.py:pair_info`)

* The NGO accepts the category and has demand for it.
* Chilled food (dairy) requires cold storage at the NGO.
* `earliest_arrival = max(ready, t(hub→donor)) + service + t(donor→NGO)`, then waiting for opening time if needed; this must be ≤ `min(safe_until, close) − 15 min`.

## Matching LP

Variables are `x_dn ≥ 0` (kg) for feasible pairs. Objective: `Σ (w_priority(n) · nutrition(cat) − 0.05 · t_dn) · x_dn`, with priority weights 1 / 1.6 / 2.5 and nutrition weights per category from 0.6 to 1.0. Constraints: donor kg, NGO per-category demand, NGO total capacity. Solved with HiGHS (`scipy.optimize.linprog`), then floored to whole kg; lots under 3 kg are dropped.

## Routing (PDPTW cheapest insertion)

Jobs are matched flows, split at 300 kg. In order of tight deadline first, then value, each job's pickup and delivery are inserted at every pair of positions in every compatible van. Each candidate route is fully simulated (travel, waiting for ready and opening times, service 6 min, load, cold chain, safe-until, closing, margin, return before shift end), and the feasible insertion with the smallest added distance is kept. Jobs with no feasible insertion are reported as unrouted and are never silently dropped.

## Scoring

`evaluate()` re-simulates every van with `strict=False` and counts only deliveries that arrive before safe-until and closing time with an intact cold chain. Metrics: safe kg, priority-weighted kg, perishable rescue rate, high-priority fulfilment, km, kg/km, Gini of NGO fulfilment ratios, and violation count.
