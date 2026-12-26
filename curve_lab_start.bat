@echo off
cd /d "%~dp0"
if not exist ".curve-venv\Scripts\python.exe" (
  py -3 -m venv .curve-venv
  if errorlevel 1 goto fail
  .curve-venv\Scripts\python -m pip install -r curve_lab\requirements.txt
  if errorlevel 1 goto fail
)
.curve-venv\Scripts\python -m curve_lab.dashboard
if errorlevel 1 goto fail
exit /b 0
:fail
echo Installation or startup failed. Check Python 3.10+ 64-bit and NumPy.
pause
exit /b 1
