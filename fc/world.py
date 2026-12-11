"""
Synthetic evening food-rescue scenario for a mid-sized city (all invented).

Time is in hours after 18:00 ("now"); the operating horizon ends at 24:00 (h=6).
Distances are Euclidean x 1.3 (street-network detour factor); vans drive 22 km/h.
"""
from __future__ import annotations

import math
import random

CATS = {
    # category: (kg range, shelf-life hours range, needs_cold, nutrition weight, kg per meal)
    "cooked_meals": ((10, 80), (3.0, 5.0), False, 1.0, 0.45),
    "dairy": ((5, 40), (4.0, 8.0), True, 1.0, 0.5),
    "produce": ((10, 60), (12, 36), False, 0.8, 0.6),
    "bakery": ((5, 40), (10, 24), False, 0.6, 0.4),
    "packaged": ((10, 70), (72, 400), False, 0.7, 0.5),
}
CAT_MIX = [("cooked_meals", .4), ("bakery", .2), ("produce", .15), ("dairy", .1), ("packaged", .15)]
DONOR_TYPES = {"cooked_meals": ["Wedding hall", "Restaurant", "Hotel kitchen"], "bakery": ["Bakery"],
               "produce": ["Sabzi mandi stall", "Supermarket"], "dairy": ["Dairy shop", "Supermarket"],
               "packaged": ["Supermarket", "Wholesaler"]}
SPEED = 22.0
DETOUR = 1.3
HORIZON = 6.0
PRIORITY_W = {1: 1.0, 2: 1.6, 3: 2.5}
HUB = (10.0, 7.5)


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1]) * DETOUR


def tt(a, b):
    return dist(a, b) / SPEED


def generate(seed=1, n_donations=26, n_ngos=10, supply_ratio=1.0, cold_vans=2, ambient_vans=2,
             bad_rate=0.08):
    rng = random.Random(seed)
    ngos = []
    names = ["Shelter Home Gulshan", "Edhi-style Langar Point", "Community Kitchen Shadman", "Orphanage Dar-ul-Aman",
             "Women's Shelter Model Town", "Madrassa Kitchen Kot", "Street Children Centre", "Old People's Home",
             "Flood-displaced Camp", "Labour Colony Dastarkhwan", "Refugee Families Hall", "Hospital Attendants Langar"]
    for i in range(n_ngos):
        cold = rng.random() < 0.45
        accepts = ["cooked_meals", "bakery", "packaged"] + (["produce"] if rng.random() < .6 else []) + (["dairy"] if cold else [])
        ben = rng.choice([40, 60, 80, 120, 150, 200, 300])
        open_h = rng.choice([0.0, 0.5, 1.0, 1.5])
        demand = {c: (int(ben * rng.uniform(.15, .35)) if c in accepts else 0) for c in CATS}
        ngos.append({"id": f"N{i:02d}", "name": names[i % len(names)], "x": round(rng.uniform(1, 19), 2), "y": round(rng.uniform(1, 14), 2),
                     "priority": rng.choices([1, 2, 3], [.4, .35, .25])[0], "beneficiaries": ben, "cold_storage": cold,
                     "accepts": accepts, "demand_kg": demand, "capacity_kg": int(sum(demand.values()) * 1.1),
                     "open_h": open_h, "close_h": rng.choice([4.0, 4.5, 5.0, 5.5])})
    total_demand = sum(sum(n["demand_kg"].values()) for n in ngos)
    dons, kg_sum = [], 0
    target = total_demand * supply_ratio
    i = 0
    while kg_sum < target and i < n_donations * 3:
        cat = rng.choices([c for c, _ in CAT_MIX], [w for _, w in CAT_MIX])[0]
        (lo, hi), (slo, shi), cold, _, _ = CATS[cat]
        kg = int(rng.uniform(lo, hi))
        ready = round(rng.choice([0, 0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0]), 2)
        shelf = rng.uniform(slo, shi)
        d = {"id": f"D{i:02d}", "donor": f"{rng.choice(DONOR_TYPES[cat])} #{i + 1}", "category": cat, "kg": kg,
             "x": round(rng.uniform(0.5, 19.5), 2), "y": round(rng.uniform(0.5, 14.5), 2), "ready_h": ready,
             "safe_until_h": round(ready + shelf, 2), "needs_cold": cold, "temp_log_ok": True}
        if rng.random() < bad_rate:
            bad = rng.choice(["temp", "expired"])
            if bad == "temp" and cat in ("cooked_meals", "dairy"):
                d["temp_log_ok"] = False
            else:
                d["safe_until_h"] = -0.5
        dons.append(d); kg_sum += kg; i += 1
        if len(dons) >= n_donations and kg_sum >= target:
            break
    vans = [{"id": f"V{k}", "cold": True, "cap_kg": 300, "shift_end_h": HORIZON} for k in range(cold_vans)] + \
           [{"id": f"V{cold_vans + k}", "cold": False, "cap_kg": 400, "shift_end_h": HORIZON} for k in range(ambient_vans)]
    return {"seed": seed, "params": {"n_donations": len(dons), "n_ngos": n_ngos, "supply_ratio": supply_ratio,
                                     "cold_vans": cold_vans, "ambient_vans": ambient_vans},
            "hub": {"x": HUB[0], "y": HUB[1]}, "donations": dons, "ngos": ngos, "vans": vans}
