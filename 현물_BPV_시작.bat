@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv32\Scripts\python.exe" (
    echo Python environment missing. Install requirements first.
    pause
    exit /b 1
)
echo Open Excel workbook with the mapped BenchmarkRTD sheet before starting.
".venv32\Scripts\python.exe" basis_rtd_collector.py --auto-benchmarks
pause
