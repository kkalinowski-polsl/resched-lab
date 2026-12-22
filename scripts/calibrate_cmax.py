"""E7: calibration of the threshold α of the makespan-threshold policy (CMAX-α) on the
pilot seeds. Rule (fixed before the main experiment): among the candidate values, α* is
the one whose mean number of interventions per run, pooled over the intensity levels, is
closest to that of the reference policy (FUZZY-AB); ties go to the larger α.

    python scripts/calibrate_cmax.py results_new/e7_pilot.csv results_new/cmax_alpha.txt
"""
import csv
import sys
from collections import defaultdict


def main(pilot_csv, out_txt, ref="FUZZY-AB"):
    n = defaultdict(list)
    with open(pilot_csv, newline="") as f:
        for r in csv.DictReader(f):
            n[r["policy"]].append(float(r["n_interventions"]))
    mean = {p: sum(v) / len(v) for p, v in n.items()}
    if ref not in mean:
        print(f"reference policy {ref} missing in {pilot_csv}")
        return 1
    cands = sorted((p for p in mean if p.startswith("CMAX-")), key=lambda p: -float(p[5:]))
    if not cands:
        print("no CMAX-<alpha> policies in the pilot file")
        return 1
    for p in [ref] + cands:
        print(f"{p:12s} runs {len(n[p]):3d}  mean interventions {mean[p]:6.2f}")
    best = min(cands, key=lambda p: abs(mean[p] - mean[ref]))
    with open(out_txt, "w") as f:
        f.write(best[5:] + "\n")
    print(f"alpha* = {best[5:]}  (written to {out_txt})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
