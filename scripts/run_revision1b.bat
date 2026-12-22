@echo off
rem Revision 1, part b: E5 (sensitivity of FUZZY-AB to the a-priori parameters) and
rem E7 (makespan-threshold trigger of Zhang, Tao and Nee 2021, policies CMAX-<alpha>).
rem Output: results_new\. Run on the platform of the study after run_revision1.bat.
setlocal
cd /d "%~dp0\.."
set "PROCS=8"
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" (echo Run scripts\run_revision1.bat first. & goto :err)
"%VPY%" -m pytest -q tests || goto :err
if not exist results_new mkdir results_new
rem --- E7 pilot (seeds 1-6, not used in the main experiment): calibration of alpha
"%VPY%" -m resched_lab.experiments e2 --levels low,medium,high --gammas 0.5 --reps 1-6 --policies FUZZY-AB,CMAX-0.01,CMAX-0.02,CMAX-0.03,CMAX-0.05 --procs %PROCS% --workers 2 --out results_new\e7_pilot.csv || goto :err
"%VPY%" scripts\calibrate_cmax.py results_new\e7_pilot.csv results_new\cmax_alpha.txt || goto :err
set /p ALPHA=<results_new\cmax_alpha.txt
rem --- E7 main: alpha of the source (0.2), theta2 of CRISP (0.0989), calibrated alpha
"%VPY%" -m resched_lab.experiments e2 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies CMAX-0.2,CMAX-0.0989,CMAX-%ALPHA% --procs %PROCS% --workers 2 --out results_new\e7_main.csv || goto :err
rem --- E5: 14 one-at-a-time configurations, medium and high level
"%VPY%" -m resched_lab.experiments e5 --levels medium,high --gammas 0.5 --reps 201-240 --configs all --procs %PROCS% --workers 2 --out results_new\e5_main.csv || goto :err
echo Done: results_new\e7_pilot.csv, cmax_alpha.txt, e7_main.csv, e5_main.csv
pause
exit /b 0
:err
echo A step failed. Re-running this script resumes the experiments.
pause
exit /b 1
