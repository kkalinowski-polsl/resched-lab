#!/usr/bin/env bash
# Revision 1, part b: E5 (parameter sensitivity) and E7 (makespan-threshold trigger).
set -euo pipefail
cd "$(dirname "$0")/.."
PROCS=${PROCS:-8}
. .venv/bin/activate
python -m pytest -q tests
mkdir -p results_new
E2="python -m resched_lab.experiments e2 --levels low,medium,high --gammas 0.5 --procs $PROCS --workers 2"
$E2 --reps 1-6 --policies FUZZY-AB,CMAX-0.01,CMAX-0.02,CMAX-0.03,CMAX-0.05 --out results_new/e7_pilot.csv
python scripts/calibrate_cmax.py results_new/e7_pilot.csv results_new/cmax_alpha.txt
ALPHA=$(cat results_new/cmax_alpha.txt)
$E2 --reps 201-240 --policies "CMAX-0.2,CMAX-0.0989,CMAX-$ALPHA" --out results_new/e7_main.csv
python -m resched_lab.experiments e5 --levels medium,high --gammas 0.5 --reps 201-240 --configs all \
       --procs "$PROCS" --workers 2 --out results_new/e5_main.csv
echo "Done: results_new/"
