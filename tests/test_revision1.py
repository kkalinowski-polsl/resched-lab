"""Verification of the revision-1 extensions: crisp counterparts of the decision module
(E3) and repair-time estimation error (E4)."""
import copy
import os
import pytest

from resched_lab.instance import Instance, Job, Op
from resched_lab.schedule import Slot, validate
from resched_lab.execution import (Plan, State, commit_until, project, apply_event, Breakdown,
                                   RepairEnd)
from resched_lab.features import Features
from resched_lab.fuzzy import (FuzzyParams, fis1, fis2, crisp_set, crisp_fis1, crisp_fis2,
                               mf_im, mf_cr, mf_w, mf_g)
from resched_lab.repair import repair
from resched_lab.simulate import SimConfig, Static, Crisp, CrispR16, CrispModule, simulate
from resched_lab.cases import e1_scenarios, e2_events, apply_repair_time_error, rush_shaft
from resched_lab.experiments import e1_setup, e2_setup, policies, CRISP_REL, E1, GROUPS


def feats(**kw):
    base = dict(Im=0.2, Cr=0.5, W=0.0, W_rel=1.0, d_cmax=0, d_wt=0, n_affected_jobs=0,
                n_unfinished=1, Dr=0.5, H=0.0)
    base.update(kw)
    return Features(**base)


# ---- E3: crisp sets = crossover points of the membership functions ----------------
def test_crisp_set_boundaries():
    p = FuzzyParams()
    lo_med, med_hi = 0.26 / 7, 0.096          # Im: LOW/MED and MED/HIGH crossovers
    assert crisp_set(mf_im(lo_med - 1e-6, p)) == "LOW" and crisp_set(mf_im(lo_med + 1e-6, p)) == "MED"
    assert crisp_set(mf_im(med_hi - 1e-6, p)) == "MED" and crisp_set(mf_im(med_hi + 1e-6, p)) == "HIGH"
    assert crisp_set(mf_cr(2.9 / 7 - 1e-6, p)) == "LOW" and crisp_set(mf_cr(2.9 / 7 + 1e-6, p)) == "HIGH"
    assert crisp_set(mf_w(1.49, p)) == "SHORT" and crisp_set(mf_w(1.51, p)) == "LONG"
    assert crisp_set(mf_g(0.49, p)) == "LOW" and crisp_set(mf_g(0.5, p)) == "HIGH"   # tie -> HIGH


def test_crisp_module_equals_fuzzy_where_one_rule_fires():
    """With all membership degrees 0 or 1 a single rule fires in the fuzzy module, and
    the crisp counterpart must select the same action and method (same rule bases)."""
    p = FuzzyParams()
    for Im in (0.01, 0.06, 0.2):
        for x in (0.1, 0.8):
            assert crisp_fis1(Im, x, p)[0] == fis1(Im, x, p).action
        for W in (0.5, 3.0):
            for g in (0.2, 0.8):
                for H in (None, 0.0, 0.3, 0.6, 1.0):
                    assert crisp_fis2(Im, W, g, p, H)[0] == fis2(Im, W, g, p, H).method, (Im, W, g, H)


def test_crisp_r16_method():
    ctx_b = dict(gamma=0.5, events=[Breakdown(0, "M1", 10)], t=0)
    ctx_r = dict(gamma=0.5, events=[rush_shaft(0, 200)], t=0)
    c, r = Crisp(*CRISP_REL), CrispR16(*CRISP_REL)
    for H, exp in ((0.0, "MU"), (0.49, "MU"), (0.5, "FR"), (1.0, "FR")):
        assert r.method(feats(H=H), None, ctx_b)[0] == exp
        assert c.method(feats(H=H), None, ctx_b)[0] == "MU"           # CRISP ignores H
        assert r.method(feats(H=H), None, ctx_r)[0] == "FR"
    for Im in (0.0, 0.02, 0.05, 0.2):                                  # same whether-decision
        assert r.action(feats(Im=Im), None, ctx_b) == c.action(feats(Im=Im), None, ctx_b)


def test_policy_groups():
    assert [p.name for p in policies("all")] == list(GROUPS["all"]) and len(GROUPS["all"]) == 10
    assert [p.name for p in policies("e3")] == ["CRISP-R16", "CRISP-AB"]


def test_e3_policies_on_e1():
    inst, s0, norm = e1_setup()
    cfg = SimConfig(gamma=0.5, L_FR=E1["L_FR"], tau=E1["tau"], time_limit=E1["time_limit"])
    for name, evs in e1_scenarios().items():
        ref = simulate(inst, s0, evs, policies("CRISP")[0], cfg, norm)
        r16 = simulate(inst, s0, evs, policies("CRISP-R16")[0], cfg, norm)
        cab = simulate(inst, s0, evs, policies("CRISP-AB")[0], cfg, norm)
        # in E1 no breakdown threatens a hard due date (H = 0), so R16 changes nothing
        assert r16.metrics["wt_hard"] == ref.metrics["wt_hard"] and r16.f == pytest.approx(ref.f)
        assert cab.metrics["wt_hard"] == 0


# ---- E4: repair-time estimation error ----------------------------------------------
def tiny():
    inst = Instance("t", ["A"])
    inst.jobs["J"] = Job("J", [Op("J", 0, ("A",), 10)])
    inst.jobs["K"] = Job("K", [Op("K", 0, ("A",), 5)])
    plan = Plan.from_schedule(inst, {("J", 0): Slot("A", 0, 10), ("K", 0): Slot("A", 10, 15)})
    return inst, plan


def test_repair_end_releases_machine_but_published_plan_is_not_advanced():
    inst, plan = tiny()
    st, _ = commit_until(inst, plan, State(), 4)
    plan, st = apply_event(inst, plan, st, Breakdown(4, "A", 6))          # estimate 6, true 3
    assert project(inst, plan, st)[("K", 0)] == Slot("A", 16, 21)
    # (a) plan not republished: K follows J as soon as the machine is free
    st_a, _ = commit_until(inst, plan, st, 7)
    plan_a, st_a = apply_event(inst, plan, st_a, RepairEnd(7, "A", 4, 10))
    P = project(inst, plan_a, st_a)
    assert P[("J", 0)] == Slot("A", 0, 13) and P[("K", 0)] == Slot("A", 13, 18)
    assert validate(inst, P, st_a.downtimes) == []
    # (b) right-shifted plan published at the breakdown: K keeps its published start 16
    plan_b = Plan.from_schedule(inst, project(inst, plan, st))
    st_b, _ = commit_until(inst, plan_b, st, 7)
    plan_b, st_b = apply_event(inst, plan_b, st_b, RepairEnd(7, "A", 4, 10))
    P = project(inst, plan_b, st_b)
    assert P[("J", 0)] == Slot("A", 0, 13) and P[("K", 0)] == Slot("A", 16, 21)


def test_overrun_equals_exact_breakdown_without_rescheduling():
    inst, plan = tiny()
    st, _ = commit_until(inst, plan, State(), 4)
    p1, s1 = apply_event(inst, plan, st, Breakdown(4, "A", 9))            # exact
    p2, s2 = apply_event(inst, plan, st, Breakdown(4, "A", 6))            # estimate 6, true 9
    s2, _ = commit_until(inst, p2, s2, 10)
    p2, s2 = apply_event(inst, p2, s2, Breakdown(10, "A", 3, overrun=True))
    assert project(inst, p1, s1) == project(inst, p2, s2) == {("J", 0): Slot("A", 0, 19),
                                                              ("K", 0): Slot("A", 19, 24)}


def test_error_stream_structure():
    inst, s0, norm = e2_setup()
    evs = e2_events(inst, int(1.2 * norm.cmax0), "high", seed=201)
    bd = [e for e in evs if e.kind == "breakdown"]
    same, n_o, n_e = apply_repair_time_error(evs, 201, 0.0)
    assert (n_o, n_e) == (0, 0) and [(e.t, e.kind, getattr(e, "duration", None)) for e in same] == \
        [(e.t, e.kind, getattr(e, "duration", None)) for e in evs]
    for mode, err in (("uniform", 0.15), ("uniform", 0.30), ("under", 0.30), ("over", 0.30)):
        out, n_o, n_e = apply_repair_time_error(evs, 201, err, mode)
        first = [e for e in out if e.kind == "breakdown" and not e.overrun]
        assert len(first) == len(bd) and [e.t for e in first] == [e.t for e in bd]
        assert all(abs(a.duration - b.duration) <= err * b.duration + 0.5 for a, b in zip(first, bd))
        total = {}
        for e in out:
            if e.kind == "breakdown":
                total[e.machine] = total.get(e.machine, 0) + e.duration
        ends = sum(e.est_end - e.t for e in out if e.kind == "repair_end")
        assert sum(total.values()) - ends == sum(e.duration for e in bd)     # true downtime kept
        assert n_o == sum(1 for e in out if getattr(e, "overrun", False))
        assert n_e == sum(1 for e in out if e.kind == "repair_end")
        if mode == "under":
            assert n_o == len(bd) and n_e == 0
        if mode == "over":
            assert n_e == len(bd) and n_o == 0
    # nested error levels: the same draw scaled by the level
    a = [e.duration for e in apply_repair_time_error(evs, 201, 0.15)[0] if e.kind == "breakdown" and not e.overrun]
    b = [e.duration for e in apply_repair_time_error(evs, 201, 0.30)[0] if e.kind == "breakdown" and not e.overrun]
    assert all((x - d.duration) * (y - d.duration) >= 0 and abs(y - d.duration) >= abs(x - d.duration) - 1
               for x, y, d in zip(a, b, bd))


@pytest.mark.parametrize("level,seed", [("low", 201), ("high", 202)])
def test_static_is_invariant_to_estimation_error(level, seed):
    """Without rescheduling the realised schedule depends on the true downtimes only, so
    STATIC must give the same schedule for every error level and mode."""
    from resched_lab.experiments import E2
    inst, s0, norm = e2_setup()
    evs = e2_events(inst, int(1.2 * norm.cmax0), level, seed=seed)
    cfg = SimConfig(gamma=0.5, L_FR=E2["L_FR"], tau=E2["tau"], time_limit=E2["time_limit"])
    exact = simulate(inst, s0, evs, Static(), cfg, norm)
    for mode, err in (("uniform", 0.15), ("uniform", 0.30), ("under", 0.30), ("over", 0.30)):
        noisy, _, _ = apply_repair_time_error(evs, seed, err, mode)
        r = simulate(inst, s0, noisy, Static(), cfg, norm)
        assert r.realised == exact.realised, (mode, err)


# ---- E5: parameters of the module -----------------------------------------------------
def test_e5_configs_valid_and_base_is_default():
    from resched_lab.experiments import E5_CONFIGS
    assert E5_CONFIGS["base"] == ({}, {}) and len(E5_CONFIGS) == 15
    for name, (fp, feat) in E5_CONFIGS.items():
        assert FuzzyParams(**fp).check()
        assert set(feat) <= {"slack_tol_rel", "hard_scale_rel"}
    cfg = SimConfig()
    assert (cfg.slack_tol_rel, cfg.hard_scale_rel) == (0.02, 0.05)        # values of the article
    p = FuzzyParams()
    assert (p.thr_rs, p.thr_fr, p.thr_ignore, p.thr_resched) == (1.5, 2.5, 0.25, 0.75)


def test_method_thresholds_are_parameters():
    S = fis2(0.08, 5.0, 0.5, FuzzyParams()).S                              # 2.12 -> MU
    assert fis2(0.08, 5.0, 0.5, FuzzyParams()).method == "MU"
    assert fis2(0.08, 5.0, 0.5, FuzzyParams(thr_rs=1.4, thr_fr=2.1)).method == "FR"
    assert fis2(0.08, 5.0, 0.5, FuzzyParams(thr_rs=2.2, thr_fr=2.6)).method == "RS"
    assert fis2(0.08, 5.0, 0.5, FuzzyParams(thr_rs=1.4, thr_fr=2.1)).S == S


def test_feature_scales_reach_the_features():
    from resched_lab.features import compute_features
    inst, s0, norm = e1_setup()
    ev = e1_scenarios()["S3"][1]                                           # due-date change of J10
    i = copy.deepcopy(inst); plan = Plan.from_schedule(i, s0)
    st, _ = commit_until(i, plan, State(), ev.t)
    ir, Pr = copy.deepcopy(i), project(i, plan, st)
    plan2, st2 = apply_event(i, plan, st, ev)
    Pd = project(i, plan2, st2)
    args = (ir, Pr, i, Pd, ev.t, norm.cmax0, 20.0, inst.mean_weight())
    f0 = compute_features(*args)
    f1 = compute_features(*args, hard_scale_rel=10.0)
    assert f0.H == 1.0 and 0 < f1.H < f0.H
    assert f0.cmax_dis == max(sl.end for sl in Pd.values())


# ---- E7: makespan-threshold trigger (Zhang, Tao and Nee 2021) -------------------------
def test_makespan_threshold_trigger():
    from resched_lab.simulate import MakespanThreshold
    p = MakespanThreshold(0.2)
    assert p.name == "CMAX-0.2" and [q.name for q in policies("e7")] == ["CMAX-0.2", "CMAX-0.0989"]
    ctx = dict(gamma=0.5, events=[], t=0, cmax_plan=100.0)
    assert p.action(feats(cmax_dis=119.9), None, ctx)[0] == "IGNORE"
    assert p.action(feats(cmax_dis=120.0), None, ctx)[0] == "RESCHEDULE"
    assert p.method(feats(), None, ctx)[0] == "FR"


def test_makespan_threshold_on_e1():
    """E1: no scenario extends the makespan by 20 % (S2: +40 of 455 min), so CMAX-0.2 never
    reschedules and equals STATIC; with α = 0.02 the breakdown of S1 (+10 min) triggers FR."""
    from resched_lab.simulate import MakespanThreshold
    inst, s0, norm = e1_setup()
    cfg = SimConfig(gamma=0.5, L_FR=E1["L_FR"], tau=E1["tau"], time_limit=E1["time_limit"])
    for name, evs in e1_scenarios().items():
        st = simulate(inst, s0, evs, Static(), cfg, norm)
        r = simulate(inst, s0, evs, MakespanThreshold(0.2), cfg, norm)
        assert r.n_interventions == 0 and r.realised == st.realised, name
    r = simulate(inst, s0, e1_scenarios()["S1"], MakespanThreshold(0.02), cfg, norm)
    assert r.n_interventions == 1 and r.log[0]["method"] == "FR"
