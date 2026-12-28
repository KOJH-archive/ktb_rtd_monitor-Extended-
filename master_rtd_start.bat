@echo off
cd /d "%~dp0"
if exist ".venv32\Scripts\python.exe" (
  ".venv32\Scripts\python.exe" -m curve_lab.master_dashboard
  if errorlevel 1 goto fail
  exit /b 0
)
if not exist ".master-venv\Scripts\python.exe" (
  py -3 -m venv .master-venv
  if errorlevel 1 goto fail
)
.master-venv\Scripts\python -m pip show xlwings >nul 2>&1
if errorlevel 1 (
  .master-venv\Scripts\python -m pip install xlwings pywin32
  if errorlevel 1 goto fail
)
.master-venv\Scripts\python -m curve_lab.master_dashboard
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check Windows desktop Excel, Python, xlwings and CheckExpert RTD login.
pause
exit /b 1
