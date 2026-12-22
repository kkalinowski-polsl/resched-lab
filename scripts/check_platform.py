"""Platform check before new experiments: compares freshly computed runs with the
published rows (all columns except computation times). CP-SAT repairs within a
deterministic time limit are reproducible only on the platform of the study, so new
policies may be compared with the published ones only if this check passes.

    python scripts/check_platform.py results_new/platform_check.csv results/e2_main.csv
"""
import csv
import sys

SKIP = {"cpu", "wall"}


def main(new_path, pub_path):
    with open(pub_path, newline="") as f:
        pub = {(r["scenario"], r["rep"], float(r["gamma"]), r["policy"]): r for r in csv.DictReader(f)}
    with open(new_path, newline="") as f:
        new = list(csv.DictReader(f))
    bad = 0
    for r in new:
        p = pub.get((r["scenario"], r["rep"], float(r["gamma"]), r["policy"]))
        diff = ["(no published row)"] if p is None else [c for c in r if c not in SKIP and r[c] != p[c]]
        print(f"{r['scenario']:7s} rep {r['rep']} {r['policy']:10s} "
              f"{'identical' if not diff else 'DIFFERENT: ' + ', '.join(diff)}")
        bad += bool(diff)
    if bad or not new:
        print("PLATFORM CHECK FAILED - do not mix new runs with the published results.")
        return 1
    print(f"Platform check passed ({len(new)} runs identical to the published results).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
