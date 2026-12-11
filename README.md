# FoodChain AI

Safety-verified planning for surplus food redistribution.

FoodChain AI plans an evening of food rescue. Agents screen donated lots for food safety and match them to NGOs with a priority-weighted linear program. Only donor-NGO pairs that can physically arrive before the food's safe-until time and the NGO's closing time are allowed. Van routes are built with a pickup-and-delivery heuristic under time-window, capacity, cold-chain and shift constraints. A verifier re-simulates every route, and a coordinator approves the plan before drivers receive route sheets.

**Status:** research prototype on synthetic data (city, donors, NGOs and fleet). Meal counts are estimates based on assumed portion weights. No real-world impact is claimed.

![Dispatch console](docs/screenshots/console.png)

## Motivation

Surplus food from wedding halls, restaurants and markets appears in the evening and stays safe for hours, not days. Coordination is usually ad hoc: the nearest volunteer is sent to the nearest NGO, one pickup at a time. Food is lost to late arrivals, NGOs serving the most food-insecure people are not prioritised, and chilled food ends up in unrefrigerated vehicles.

## Research question

How much more food reaches NGOs safely, especially high-priority ones, when matching is safety-aware and priority-weighted and routing consolidates pickups? Which component accounts for the gain?

- **H1.** LP matching with insertion routing delivers more safe kilograms than nearest-NGO matching with one-job-at-a-time dispatch.
- **H2.** Routing (consolidation) contributes more than the matching method. This is tested with two ablations: greedy matching with insertion routing, and LP matching with direct dispatch.

## Results

12 synthetic evenings: supply at 70, 100 or 140% of NGO demand, 2 or 4 vans, 2 seeds each. Every plan is scored by simulation. Food that arrives after its safe-until time, after the NGO closes, or without the required cold chain counts as not delivered. Full tables are in [`eval/results/RESULTS.md`](eval/results/RESULTS.md).

| Policy | Safe kg per evening | High-priority NGO fulfilment | Perishable rescue rate | km | Safety violations per plan |
|---|---|---|---|---|---|
| Nearest NGO, direct dispatch (baseline) | 252 ± 115 | 0.145 | 0.194 | 936 | 45.2 |
| LP, checked direct dispatch (ablation) | 328 ± 122 | 0.282 | 0.265 | 233 | 0 |
| Priority greedy, insertion routing (ablation) | 572 ± 209 | 0.564 | 0.406 | 241 | 0 |
| LP, insertion routing (FoodChain AI) | **620 ± 228** | **0.652** | **0.433** | 241 | **0** |

- **H1 is supported.** FoodChain AI delivered more safe food than the baseline in all 12 scenarios (+368 kg on average, Wilcoxon p = 0.0005), with no safety violations against 45 per baseline plan. The baseline's distance is inflated by naive chaining, and most of its plans are infeasible.
- **H2 is supported.** Replacing direct dispatch with insertion routing adds 292 kg (12 of 12 scenarios, p = 0.0005). Replacing greedy matching with the LP adds 47 kg (10 wins, 2 losses, p = 0.033); differences in priority-weighted kilograms and perishable rescue rate against greedy are not significant (p = 0.08 and 0.23). Route consolidation is the main lever, and the matching method is secondary.
- **Fault injection (12 runs).** LP failure, route-optimiser crash, both together, refrigerated-van breakdown, corrupted records and a forced nearest-NGO matcher all completed with zero violations in the final plan. Degraded modes deliver less, as expected (369 to 632 kg with both components down).

![Evaluation](docs/screenshots/evaluation.png)

## Architecture

FoodChain AI uses a contract-based agent runtime (`fc/agentcore.py`): a goal-regression planner, a verifier after every step, rollback, ban and re-plan on failure, and human approval for consequential tools.

| Agent | Tools (preferred, then fallback) | Verified by |
|---|---|---|
| Safety | `screen_donations` | Rejects expired lots, broken temperature logs, invalid or unknown records, and lots no NGO can receive safely |
| Matching | `match_lp`, `match_greedy` (`match_nearest` only when forced) | Pair feasibility re-check; supply, demand and capacity (error) |
| Routing | `route_insertion`, `route_direct` (checked) | Full route simulation: safe-until, closing time, 15-minute margin, cold chain, capacity, precedence, shift (error); unrouted food (warning) |
| Impact | `impact_estimate` | Fairness warning (Gini coefficient of fulfilment) |
| Dispatch | `dispatch_routes` (human approval) | - |
| Comms | `notify_partners` | Outbox only; no messaging gateway |

**Matching.** The LP maximises `Σ (priority_w · nutrition − 0.05·t) x_dn` subject to donor supply, per-category NGO demand and NGO capacity, solved with SciPy/HiGHS.

**Routing.** Each pickup-delivery pair is inserted at the cheapest feasible position across all vans, and only fully feasible routes are kept.

Details are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Getting started

Requires Python 3.10 or later. No API keys, GPU or internet connection is needed.

```bash
git clone https://github.com/arslan-gill/foodchain-ai.git
cd foodchain-ai
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

pytest -q                        # 8 tests
python -m eval.run_eval          # about 15 s, writes eval/results/
uvicorn fc.server:app --port 8003
```

Then open http://127.0.0.1:8003.

## Demo walkthrough

1. **Dispatch console.** Tick *Corrupted donation records* and click **Run agents**. The Safety agent rejects the bad lots (see the **Donated lots** tab).
2. Inspect the map (coloured van routes, priority stars on NGOs), the **Matches** tab (earliest arrival against must-arrive-by time) and the verifier panel.
3. Click **Approve & dispatch** to produce per-van route sheets with times and loads, plus queued messages to donors and NGOs.
4. Run again with *LP solver fails* and *Route optimiser crashes* ticked, and compare the kilograms delivered in degraded mode.

## Failure analysis

- **Matching is not fleet-aware.** The LP can commit more food than the vans can move, so 9 to 20 matched jobs per evening remained unrouted in the inspected runs. A joint or iterative match-and-route loop is the most promising fix.
- **Insertion is greedy.** Job order affects the result, and there is no local search (2-opt, relocate) or comparison with an exact solver on small instances.
- **The LP sometimes loses to greedy** (2 of 12 scenarios on safe kilograms). Its objective maximises priority-weighted value rather than raw weight, and fleet limits break the link between matched and delivered food.

## Limitations

- The city is synthetic, with Euclidean distances scaled by 1.3 and a constant speed. There is no traffic or real street network.
- Shelf-life values are simplified category ranges, not a food-safety standard. Deployment would require local regulations and donor attestations.
- One evening is planned at a time; there is no real-time re-planning as new donations arrive.
- Meal estimates assume portion weights of 0.4 to 0.6 kg.

## Future work

1. Fleet-aware matching (column generation or match-route iteration) and benchmarking against an exact PDPTW solver on small instances.
2. Rolling-horizon re-optimisation as donations arrive, with donor reliability learned from history.
3. Fairness-constrained allocation (a minimum share for high-priority NGOs) and its cost in kilograms.
4. A pilot using a food bank's anonymised records.

## Repository layout

```
fc/
  agentcore.py   agent runtime
  pipeline.py    agents, tools and verifiers
  optimize.py    LP matching, greedy and nearest baselines, insertion and direct routing
  world.py       synthetic city, donors, NGOs and fleet
  store.py       SQLite runs, events and records
  server.py      FastAPI application
  static/        web UI
eval/            evaluation harness and results
tests/           pytest suite
docs/            architecture notes and screenshots
```

## Author

Arslan Gill · [github.com/arslan-gill](https://github.com/arslan-gill) · [linkedin.com/in/arslan-gill](https://www.linkedin.com/in/arslan-gill)
