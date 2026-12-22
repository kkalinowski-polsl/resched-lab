#!/usr/bin/env bash
# Revision 1: platform check, E3 (CRISP-R16, CRISP-AB) and E4 (repair-time estimation error).
# Output: results_new/. Re-running resumes interrupted runs.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
PROCS=${PROCS:-8}
[ -d .venv ] || "$PY" -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt
python -m pytest -q tests
mkdir -p results_new
rm -f results_new/platform_check.csv
python -m resched_lab.experiments e2 --levels medium --gammas 0.5 --reps 201 \
       --policies CRISP,FUZZY-AB,ALWAYS-FR --procs 3 --workers 2 --out results_new/platform_check.csv
python scripts/check_platform.py results_new/platform_check.csv results/e2_main.csv
E2="python -m resched_lab.experiments e2 --reps 201-240 --procs $PROCS --workers 2"
E4="python -m resched_lab.experiments e4 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies e4 --procs $PROCS --workers 2"
$E2 --levels low,medium,high --gammas 0.5 --policies e3 --out results_new/e3_main.csv
$E2 --levels medium --gammas 0.2,0.8 --policies e3 --out results_new/e3_gamma.csv
$E4 --errs 0.15,0.30 --err-mode uniform --out results_new/e4_main.csv
$E4 --errs 0.30 --err-mode under --out results_new/e4_bias.csv
$E4 --errs 0.30 --err-mode over --out results_new/e4_bias.csv
echo "Done: results_new/"
