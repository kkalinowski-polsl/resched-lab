@echo off
rem Revision 1: platform check, E3 (CRISP-R16, CRISP-AB) and E4 (repair-time estimation error).
rem Output: results_new\ (published results in results\ are not overwritten).
rem Run on the platform of the study (Python 3.11, OR-Tools 9.15.6755). Re-running resumes.
setlocal
cd /d "%~dp0\.."
set "PROCS=8"
if not exist ".venv\Scripts\python.exe" py -3.11 -m venv .venv || goto :err
set "VPY=.venv\Scripts\python.exe"
"%VPY%" -m pip install -r requirements.txt || goto :err
"%VPY%" -m pytest -q tests || goto :err
if not exist results_new mkdir results_new
if exist results_new\platform_check.csv del results_new\platform_check.csv
"%VPY%" -m resched_lab.experiments e2 --levels medium --gammas 0.5 --reps 201 --policies CRISP,FUZZY-AB,ALWAYS-FR --procs 3 --workers 2 --out results_new\platform_check.csv || goto :err
"%VPY%" scripts\check_platform.py results_new\platform_check.csv results\e2_main.csv || goto :err
rem --- E3
"%VPY%" -m resched_lab.experiments e2 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies e3 --procs %PROCS% --workers 2 --out results_new\e3_main.csv || goto :err
"%VPY%" -m resched_lab.experiments e2 --levels medium --gammas 0.2,0.8 --reps 201-240 --policies e3 --procs %PROCS% --workers 2 --out results_new\e3_gamma.csv || goto :err
rem --- E4: unbiased error within +-15 %% and +-30 %%, then systematic error of 30 %%
"%VPY%" -m resched_lab.experiments e4 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies e4 --errs 0.15,0.30 --err-mode uniform --procs %PROCS% --workers 2 --out results_new\e4_main.csv || goto :err
"%VPY%" -m resched_lab.experiments e4 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies e4 --errs 0.30 --err-mode under --procs %PROCS% --workers 2 --out results_new\e4_bias.csv || goto :err
"%VPY%" -m resched_lab.experiments e4 --levels low,medium,high --gammas 0.5 --reps 201-240 --policies e4 --errs 0.30 --err-mode over --procs %PROCS% --workers 2 --out results_new\e4_bias.csv || goto :err
echo Done: results_new\e3_main.csv, e3_gamma.csv, e4_main.csv, e4_bias.csv
pause
exit /b 0
:err
echo A step failed. Re-running this script resumes the experiments.
pause
exit /b 1
