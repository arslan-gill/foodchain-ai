import pytest
from fastapi.testclient import TestClient

from fc.optimize import evaluate, make_jobs, match_greedy, match_lp, pair_info, route_direct, route_insertion, simulate
from fc.pipeline import GOAL, build_runtime, corrupt, t_screen
from fc.store import Store
from fc.world import generate


class Ctx:
    config = {}


def lots(seed=4, **kw):
    sc = generate(seed=seed, **kw)
    return sc, t_screen({"scenario": sc}, Ctx())["lots"]


def test_screening_rejects_expired_broken_and_corrupt():
    sc, L = lots(seed=4)
    bad = corrupt(sc)
    L2 = t_screen({"scenario": bad}, Ctx())["lots"]
    ids = {r["id"] for r in L2["rejected"]}
    assert {"D00", "D01"} <= ids
    for d in L["donations"]:
        assert d["safe_until_h"] > 0 and d["temp_log_ok"]


def test_lp_respects_supply_demand_capacity_and_safety():
    sc, L = lots()
    m = match_lp(L["donations"], L["ngos"])
    D = {d["id"]: d for d in L["donations"]}; N = {n["id"]: n for n in L["ngos"]}
    for x in m:
        assert pair_info(D[x["donation"]], N[x["ngo"]])[0] is not None
    for d in L["donations"]:
        assert sum(x["kg"] for x in m if x["donation"] == d["id"]) <= d["kg"]
    for n in L["ngos"]:
        assert sum(x["kg"] for x in m if x["ngo"] == n["id"]) <= n["capacity_kg"]


def test_chilled_food_only_to_cold_storage():
    sc, L = lots()
    N = {n["id"]: n for n in L["ngos"]}; D = {d["id"]: d for d in L["donations"]}
    for x in match_lp(L["donations"], L["ngos"]):
        if D[x["donation"]]["needs_cold"]:
            assert N[x["ngo"]]["cold_storage"]


def test_insertion_routes_are_feasible_and_naive_direct_is_not():
    sc, L = lots()
    jobs = make_jobs(match_lp(L["donations"], L["ngos"]), L["donations"], L["ngos"])
    r = route_insertion(jobs, L["vans"])
    for v in L["vans"]:
        ok, _, _, viol = simulate(v, r["routes"][v["id"]], jobs)
        assert ok, viol
    naive = route_direct(jobs, L["vans"])
    assert evaluate(sc, jobs, naive)["violations"] > 0
    checked = route_direct(jobs, L["vans"], safe=True)
    assert all(simulate(v, checked["routes"][v["id"]], jobs)[0] for v in L["vans"])


def test_simulate_detects_violations():
    van = {"id": "V", "cold": False, "cap_kg": 10, "shift_end_h": 6}
    j = {"id": "J", "kg": 20, "cold": True, "p": (1, 1), "d": (2, 2), "ready": 0, "open": 0, "deadline": 5, "safe_until": 5.25, "close": 5}
    ok, _, _, v = simulate(van, [["J", "D"], ["J", "P"]], [j])
    assert not ok and any("before pickup" in x for x in v) and any("non-refrigerated" in x for x in v)
    ok, _, _, v = simulate(van, [["J", "P"], ["J", "D"]], [j])
    assert any("overloaded" in x for x in v)
    late = dict(j, kg=5, cold=False, ready=5.2)
    ok, _, _, v = simulate(van, [["J", "P"], ["J", "D"]], [late])
    assert any("unsafe" in x or "closes" in x for x in v)


def test_lp_plan_beats_baseline():
    sc, L = lots(seed=7)
    base = evaluate(sc, j1 := make_jobs(match_greedy(L["donations"], L["ngos"], "nearest"), L["donations"], L["ngos"]), route_direct(j1, L["vans"]))
    j2 = make_jobs(match_lp(L["donations"], L["ngos"]), L["donations"], L["ngos"])
    ours = evaluate(sc, j2, route_insertion(j2, L["vans"]))
    assert ours["delivered_safe_kg"] > base["delivered_safe_kg"] and ours["violations"] == 0


def test_pipeline_recovers_and_gate_blocks():
    st = Store(); rt = build_runtime(st)
    run = rt.start(GOAL, {"scenario": corrupt(generate(seed=5))}, {"faults": ["solver_failure", "routing_failure", "cold_van_breakdown"]})
    assert run["status"] == "awaiting_approval" and {"match_lp", "route_insertion"} <= set(run["banned"])
    assert st.records(kind="route_sheet", run_id=run["id"]) == []
    run = rt.decide(run["id"], True, "coord")
    assert run["status"] == "completed" and run["state"]["impact"]["violations"] == 0
    assert len(st.records(kind="route_sheet", run_id=run["id"])) == len(run["state"]["dispatch"])


def test_api(tmp_path, monkeypatch):
    monkeypatch.setenv("FC_DB", str(tmp_path / "f.db"))
    import importlib, fc.server as srv
    importlib.reload(srv)
    c = TestClient(srv.app)
    r = c.post("/api/runs", json={"seed": 3}).json()
    assert r["status"] == "awaiting_approval"
    r = c.post(f"/api/runs/{r['id']}/decision", json={"approve": False, "by": "x"}).json()
    assert r["status"] == "rejected" and c.get(f"/api/runs/{r['id']}/records/route_sheet").json() == []
    assert c.post("/api/runs", json={"cold_vans": 0, "ambient_vans": 0}).status_code == 422
