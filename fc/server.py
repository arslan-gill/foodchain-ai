"""FoodChain AI FastAPI server.  Run:  uvicorn fc.server:app --port 8003"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .pipeline import GOAL, build_runtime, corrupt
from .store import Store
from .world import generate

ROOT = Path(__file__).resolve().parents[1]
STATIC = Path(__file__).parent / "static"
store = Store(os.environ.get("FC_DB", str(ROOT / "foodchain.db")))
runtime = build_runtime(store)
app = FastAPI(title="FoodChain AI", version="1.0.0")


class RunReq(BaseModel):
    seed: int = 4
    supply_ratio: float = Field(1.0, ge=0.3, le=2.0)
    cold_vans: int = Field(2, ge=0, le=6)
    ambient_vans: int = Field(2, ge=0, le=6)
    matcher: str = Field("auto", pattern="^(auto|greedy|nearest)$")
    faults: list[str] = []
    corrupt_records: bool = False


class Decision(BaseModel):
    approve: bool
    by: str = Field("dispatch coordinator", min_length=1, max_length=60)
    note: str = Field("", max_length=300)


def public(run):
    s = run["state"]
    out = {k: run.get(k) for k in ("id", "title", "status", "config", "banned", "approvals", "pending", "plan", "steps", "recoveries", "created", "error")}
    out["scenario"] = s.get("scenario")
    for k in ("lots", "matches", "routes", "impact", "dispatch"):
        if k in s:
            out[k] = s[k]
    return out


@app.get("/api/meta")
def meta():
    return {"tools": [{"name": t.name, "agent": t.agent, "consequential": t.consequential, "description": t.description} for t in runtime.tools.values()]}


@app.post("/api/runs")
def create(r: RunReq):
    if r.cold_vans + r.ambient_vans == 0:
        raise HTTPException(422, "need at least one van")
    sc = generate(seed=r.seed, supply_ratio=r.supply_ratio, cold_vans=r.cold_vans, ambient_vans=r.ambient_vans)
    if r.corrupt_records:
        sc = corrupt(sc)
    cfg = {"faults": [f for f in r.faults if f in ("solver_failure", "routing_failure", "cold_van_breakdown")]}
    if r.matcher != "auto":
        cfg["matcher"] = r.matcher
    title = f"Evening run · seed {r.seed} · supply {int(r.supply_ratio * 100)}% · {r.cold_vans}+{r.ambient_vans} vans"
    return public(runtime.start(GOAL, {"scenario": sc}, cfg, title=title))


@app.get("/api/runs")
def runs():
    return store.list_runs()


@app.get("/api/runs/{rid}")
def get(rid: str):
    r = store.get_run(rid)
    if not r:
        raise HTTPException(404, "run not found")
    return public(r)


@app.get("/api/runs/{rid}/events")
def events(rid: str):
    return store.events(rid)


@app.post("/api/runs/{rid}/decision")
def decide(rid: str, d: Decision):
    try:
        return public(runtime.decide(rid, d.approve, d.by, d.note))
    except KeyError:
        raise HTTPException(404, "run not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/runs/{rid}/records/{kind}")
def records(rid: str, kind: str):
    if kind not in ("route_sheet", "outbox"):
        raise HTTPException(400, "bad kind")
    return [x["body"] for x in store.records(kind=kind, run_id=rid)][::-1]


@app.get("/api/eval")
def get_eval():
    p = ROOT / "eval" / "results" / "results.json"
    return {"available": True, **json.loads(p.read_text())} if p.exists() else {"available": False}


@app.post("/api/eval/run")
def run_eval():
    r = subprocess.run([sys.executable, "-m", "eval.run_eval"], cwd=ROOT, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise HTTPException(500, r.stderr[-2000:])
    return get_eval()


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")
