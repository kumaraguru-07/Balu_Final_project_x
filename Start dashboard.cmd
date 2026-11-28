@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto broken
".venv\Scripts\python.exe" -c "import streamlit, sklearn, shap, altair" >nul 2>&1
if errorlevel 1 goto broken
echo Opening Failure-aware CI at http://127.0.0.1:8501
echo Keep this window open. Press Ctrl+C to stop the dashboard.
".venv\Scripts\python.exe" -m streamlit run app.py --server.headless false --server.address 127.0.0.1 --server.port 8501
if errorlevel 1 pause
exit /b

:broken
echo.
echo  The project's Python environment (.venv) is not working.
echo  Usually the Python it was built from has been removed or damaged.
echo.
echo  Fix:
echo    1. Install or repair Python 3.13 from https://www.python.org/downloads/
echo       (tick "Add python.exe to PATH" during install)
echo    2. Double-click "Repair environment.cmd" in this folder.
echo    3. Double-click "Start dashboard.cmd" again.
echo.
pause
exit /b 1
