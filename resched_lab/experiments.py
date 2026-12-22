"""Experiment runner (register: M8, U9, N4). Every result row is produced from
(instance, σ0, scenario seed, policy, configuration) only, and written to CSV.

Usage (command line):
    python -m resched_lab.experiments e1  --out results/e1.csv
    python -m resched_lab.experiments e2  --levels low --gammas 0.5 --reps 1-10 \
                                          --policies all --procs 12 --out results/e2.csv
    python -m resched_lab.experiments e2  ... --policies e3 --out results/e3_main.csv
    python -m resched_lab.experiments e4  --levels low,medium,high --reps 201-240 \
                                          --errs 0.15,0.30 --policies e4 --out results/e4_main.csv

    python -m resched_lab.experiments e5  --levels medium,high --reps 201-240 --configs all \
                                          --out results/e5_main.csv
    python -m resched_lab.experiments e2  ... --policies CMAX-0.2,CMAX-0.02 --out results/e7.csv

Policy groups: 'all' – the ten policies of the article (unchanged); 'e3' – CRISP-R16 and
CRISP-AB (revision 1); 'e4' – ALWAYS-FR, CRISP, CRISP-R16, CRISP-AB, FUZZY-AB; 'e7' – CMAX-0.2
and CMAX-0.0989; CMAX-<α> – makespan-threshold trigger with any α.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed

from .instance import load_js5x10, load_gear_line, generate_order_attributes
from .schedule import Norm, Slot, metrics, validate
from .optimize import solve, list_schedule
from .simulate import (SimConfig, Static, Always, Crisp, CrispR16, CrispModule, Fuzzy, Oracle,
                       MakespanThreshold, simulate)
from .fuzzy import FuzzyParams
from .cases import e1_scenarios, e2_events, apply_repair_time_error

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(HERE, "data")
CACHE = os.path.join(HERE, "cache")

# fixed experimental constants (documented in the register)
E1 = dict(L_FR=20.0, tau=30.0, time_limit=10.0)                    # minutes; I4, U6, U9
E2 = dict(L_FR=3600.0, tau=8 * 3600.0, time_limit=1.0,             # seconds; I4, U6, U9 (pilot)
          instance_seed=2026, release_span=8 * 3600, sigma0_limit=4.0)
CRISP_THETA_MIN = (15.0, 45.0)      # I6: thresholds of the conference version [min] on Cmax0 = 455
CRISP_REL = (CRISP_THETA_MIN[0] / 455.0, CRISP_THETA_MIN[1] / 455.0)


def policies(names="all"):
    allp = {"STATIC": Static(), "ALWAYS-RS": Always("RS"), "ALWAYS-MU": Always("MU"),
            "ALWAYS-FR": Always("FR"), "CRISP": Crisp(*CRISP_REL), "FUZZY": Fuzzy(), "ORACLE": Oracle(),
            "FUZZY-A": Fuzzy(variant="A"), "FUZZY-B": Fuzzy(variant="B"),
            "FUZZY-AB": Fuzzy(variant="AB"),
            "CRISP-R16": CrispR16(*CRISP_REL), "CRISP-AB": CrispModule(variant="AB")}
    names = GROUPS[names] if names in GROUPS else names.split(",")
    # CMAX-<α>: makespan-threshold trigger of Zhang, Tao and Nee (2021) with threshold α
    return [MakespanThreshold(float(n[5:])) if n.startswith("CMAX-") else allp[n] for n in names]


GROUPS = {
    "all": ("STATIC", "ALWAYS-RS", "ALWAYS-MU", "ALWAYS-FR", "CRISP",
            "FUZZY", "FUZZY-A", "FUZZY-B", "FUZZY-AB", "ORACLE"),       # article, v1.0.0
    "e3": ("CRISP-R16", "CRISP-AB"),                                     # revision 1
    "e4": ("ALWAYS-FR", "CRISP", "CRISP-R16", "CRISP-AB", "FUZZY-AB"),   # STATIC is invariant
    # E7: α = 0.2 – value of the source; α = θ2 of CRISP (45/455) – the RESCHEDULE threshold of
    # CRISP applied to the makespan alone
    "e7": ("CMAX-0.2", f"CMAX-{CRISP_REL[1]:.4f}"),
}

# E5 – one-at-a-time sensitivity of FUZZY-AB to the a-priori parameters of the module.
# name -> (overrides of FuzzyParams, overrides of the feature scales in SimConfig)
_FP = FuzzyParams()


def _scaled(names, k):
    return {n: getattr(_FP, n) * k for n in names}


_IM = ("im_a", "im_b", "im_c", "im_d", "im_u")
_DR = ("cr_low_a", "cr_low_b", "cr_high_a", "cr_high_b")
_W = ("w_a", "w_b")
E5_CONFIGS = {
    "base": ({}, {}),
    "Im-20": (_scaled(_IM, 0.8), {}), "Im+20": (_scaled(_IM, 1.2), {}),
    "Dr-20": (_scaled(_DR, 0.8), {}), "Dr+20": (_scaled(_DR, 1.2), {}),
    "W-20": (_scaled(_W, 0.8), {}), "W+20": (_scaled(_W, 1.2), {}),
    "A-narrow": (dict(thr_ignore=0.30, thr_resched=0.70), {}),      # DEFER band 0.30–0.70
    "A-wide": (dict(thr_ignore=0.20, thr_resched=0.80), {}),        # DEFER band 0.20–0.80
    "S-narrow": (dict(thr_rs=1.6, thr_fr=2.4), {}),                 # MU band 1.6–2.4
    "S-wide": (dict(thr_rs=1.4, thr_fr=2.6), {}),                   # MU band 1.4–2.6
    "DrTol-20": ({}, dict(slack_tol_rel=0.016)), "DrTol+20": ({}, dict(slack_tol_rel=0.024)),
    "H-20": ({}, dict(hard_scale_rel=0.04)), "H+20": ({}, dict(hard_scale_rel=0.06)),
}


# ---------------------------------------------------------------------------
def _dump(sched, path):
    with open(path, "w") as f:
        json.dump([[o[0], o[1], s.machine, s.start, s.end] for o, s in sched.items()], f)


def _load(path):
    with open(path) as f:
        return {(a, b): Slot(m, s, e) for a, b, m, s, e in json.load(f)}


def e1_setup():
    inst = load_js5x10()
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, "sigma0_js5x10.json")
    if os.path.exists(path):
        s0 = _load(path)
    else:
        s0 = solve(inst, 0, {}, [], 0.0, Norm.from_instance(inst, inst.lower_bound_cmax()),
                   time_limit=E1["time_limit"]).sched
        _dump(s0, path)
    assert validate(inst, s0) == []
    return inst, s0, Norm.from_instance(inst, metrics(inst, s0)["cmax"])


def e2_setup():
    """Production instance (automated gear line) and its baseline σ0 (U1, I14)."""
    inst = load_gear_line(os.path.join(DATA, "zautomatyzowany2.csv"))
    generate_order_attributes(inst, seed=E2["instance_seed"], release_span=E2["release_span"])
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"sigma0_gear_{E2['instance_seed']}.json")
    if os.path.exists(path):
        s0 = _load(path)
    else:
        lb_norm = Norm.from_instance(inst, inst.lower_bound_cmax())
        hints = [list_schedule(inst, sorted(inst.jobs, key=key)) for key in (
            lambda j: (inst.jobs[j].due, j), lambda j: (inst.jobs[j].release, j))]
        best = min(hints, key=lambda h: (metrics(inst, h)["wt_hard"], metrics(inst, h)["cmax"]))
        s0 = solve(inst, 0, {}, [], 0.0, lb_norm, time_limit=E2["sigma0_limit"], hint=best).sched
        _dump(s0, path)
    assert validate(inst, s0) == []
    return inst, s0, Norm.from_instance(inst, metrics(inst, s0)["cmax"])


# ---------------------------------------------------------------------------
def _row(case, scen, rep, gamma, res, wall, n_events, extra=None):
    row = _row_base(case, scen, rep, gamma, res, wall, n_events)
    if extra:
        row.update(extra)
    return row


def _row_base(case, scen, rep, gamma, res, wall, n_events):
    m = res.metrics
    return dict(case=case, scenario=scen, rep=rep, gamma=gamma, policy=res.policy,
                wt_hard=m["wt_hard"], n_tardy_hard=m["n_tardy_hard"], wt_soft=m["wt_soft"],
                cmax=m["cmax"], delta=m["delta"], n_machine_changes=m["n_machine_changes"],
                f=res.f, n_interventions=res.n_interventions, cpu=round(res.cpu, 3),
                wall=round(wall, 2), n_events=n_events,
                decisions=";".join(f"{e['t']}:{e['event'][:2]}:{e['action'][:3]}"
                                   f"{':' + e['method'] if e.get('method') else ''}" for e in res.log))


def run_e1(gammas=(0.2, 0.5, 0.8), pol="all"):
    inst, s0, norm = e1_setup()
    rows = []
    for g in gammas:
        cfg = SimConfig(gamma=g, L_FR=E1["L_FR"], tau=E1["tau"], time_limit=E1["time_limit"])
        for name, evs in e1_scenarios().items():
            for p in policies(pol):
                t0 = time.perf_counter()
                r = simulate(inst, s0, evs, p, cfg, norm)
                rows.append(_row("E1", name, 0, g, r, time.perf_counter() - t0, len(evs)))
    return rows


def _e2_task(args):
    level, gamma, rep, pol, workers = args[:5]
    err, mode = args[5:] if len(args) == 7 else (None, None)
    mf = args[5] if len(args) == 6 else None
    inst, s0, norm = e2_setup()
    horizon = int(1.2 * norm.cmax0)
    evs = e2_events(inst, horizon, level, seed=rep)
    n_events, extra = len(evs), None
    if err is not None:                     # E4: the twin sees estimated repair times
        evs, n_over, n_early = apply_repair_time_error(evs, rep, err, mode)
        extra = dict(mttr_err=err, err_mode=mode, n_overrun=n_over, n_early=n_early)
    cfg = SimConfig(gamma=gamma, L_FR=E2["L_FR"], tau=E2["tau"], time_limit=E2["time_limit"],
                    workers=workers)
    p = policies(pol)[0]
    case = "E2" if err is None else "E4"
    if mf is not None:                      # E5: FUZZY-AB with perturbed a-priori parameters
        fp, feat = E5_CONFIGS[mf]
        p = Fuzzy(FuzzyParams(**fp), variant="AB")
        for k, v in feat.items():
            setattr(cfg, k, v)
        case, extra = "E5", dict(mf_config=mf)
    t0 = time.perf_counter()
    r = simulate(inst, s0, evs, p, cfg, norm)
    return _row(case, level, rep, gamma, r, time.perf_counter() - t0, n_events, extra)


def _done_keys(out):
    """Tasks already present in an existing CSV (resume after interruption)."""
    if not out or not os.path.exists(out):
        return set()
    with open(out, newline="") as f:
        return {(r["scenario"], float(r["gamma"]), int(r["rep"]), r["policy"])
                + ((float(r["mttr_err"]), r["err_mode"]) if "mttr_err" in r else ())
                + ((r["mf_config"],) if "mf_config" in r else ())
                for r in csv.DictReader(f)}


def run_e2(levels, gammas, reps, pols, procs=1, workers=2, out=None, errs=None, err_mode="uniform",
           configs=None):
    """errs=None: experiment E2 (exact repair times). errs=[0.15, 0.30, ...]: experiment E4 –
    every run is repeated for each level of the repair-time estimation error.
    configs=[names of E5_CONFIGS]: experiment E5 – FUZZY-AB with perturbed parameters."""
    names = [p.name for p in policies(pols)]
    done = _done_keys(out)
    if configs is not None:
        tasks = [(lv, g, rep, "FUZZY-AB", workers, c) for c in configs for lv in levels
                 for g in gammas for rep in reps if (lv, g, rep, "FUZZY-AB", c) not in done]
    elif errs is None:
        tasks = [(lv, g, rep, n, workers) for lv in levels for g in gammas for rep in reps
                 for n in names if (lv, g, rep, n) not in done]
    else:
        tasks = [(lv, g, rep, n, workers, e, err_mode) for e in errs for lv in levels
                 for g in gammas for rep in reps for n in names
                 if (lv, g, rep, n, float(e), err_mode) not in done]
    print(f"{'E5' if configs is not None else 'E2' if errs is None else 'E4'}: {len(tasks)} runs to do "
          f"({len(done)} already in {out})", flush=True)
    e2_setup()                              # build σ0 cache once before forking
    rows = []
    with ProcessPoolExecutor(max_workers=procs) as ex:
        futs = [ex.submit(_e2_task, t) for t in tasks]
        for fu in as_completed(futs):
            row = fu.result()
            rows.append(row)
            if out:
                write_rows([row], out, append=True)
            print(f"  done {len(rows)}/{len(tasks)}: {row['scenario']} rep {row['rep']} "
                  f"gamma {row['gamma']} {row['policy']}"
                  f"{' err ' + str(row['mttr_err']) if 'mttr_err' in row else ''}"
                  f"{' ' + row['mf_config'] if 'mf_config' in row else ''}"
                  f"  ({row['wall']} s)", flush=True)
    return rows


def write_rows(rows, path, append=False):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    new = not (append and os.path.exists(path))
    with open(path, "a" if append else "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        if new:
            w.writeheader()
        w.writerows(rows)


def _parse_reps(s):
    if "-" in s:
        a, b = s.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",")]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("exp", choices=["e1", "e2", "e4", "e5"])
    ap.add_argument("--levels", default="low")
    ap.add_argument("--gammas", default="0.5")
    ap.add_argument("--reps", default="1")
    ap.add_argument("--policies", default="all")
    ap.add_argument("--procs", type=int, default=1)
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--errs", default="0.15,0.30", help="e4: levels of the repair-time error")
    ap.add_argument("--err-mode", default="uniform", choices=["uniform", "under", "over"])
    ap.add_argument("--configs", default="all", help="e5: names of E5_CONFIGS or 'all'")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    gam = [float(x) for x in a.gammas.split(",")]
    if a.exp == "e1":
        write_rows(run_e1(gam, a.policies), a.out)
    elif a.exp == "e2":
        # resumable: runs already present in --out are skipped (delete the file to start over)
        run_e2(a.levels.split(","), gam, _parse_reps(a.reps), a.policies, a.procs, a.workers, a.out)
    elif a.exp == "e4":
        run_e2(a.levels.split(","), gam, _parse_reps(a.reps), a.policies, a.procs, a.workers, a.out,
               errs=[float(x) for x in a.errs.split(",")], err_mode=a.err_mode)
    else:
        cfgs = [c for c in E5_CONFIGS if c != "base"] if a.configs == "all" else a.configs.split(",")
        run_e2(a.levels.split(","), gam, _parse_reps(a.reps), "FUZZY-AB", a.procs, a.workers, a.out,
               configs=cfgs)
