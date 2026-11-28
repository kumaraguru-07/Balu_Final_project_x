@echo off
setlocal
cd /d "%~dp0"
echo Rebuilding the project's Python environment (.venv). This needs internet and takes a few minutes.
set "PY="
py -3.13 -c "import sys" >nul 2>&1 && set "PY=py -3.13"
if not defined PY py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY (
  echo No working Python found. Install Python 3.13 from https://www.python.org/downloads/ and run this again.
  pause
  exit /b 1
)
echo Using: %PY%
%PY% --version
if exist ".venv" (
  if exist ".venv-broken" (
    echo Removing the incomplete .venv from the previous attempt ...
    rmdir /s /q ".venv"
  ) else (
    echo Moving the old .venv to .venv-broken ...
    ren ".venv" ".venv-broken"
  )
)
%PY% -m venv .venv || goto fail
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto fail
set "REQ=requirements-tested.txt"
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] < (3,14))" && set "REQ=requirements-py314.txt"
echo Installing packages from %REQ% ...
".venv\Scripts\python.exe" -m pip install -r %REQ% || goto fail
echo.
echo Checking the project ...
".venv\Scripts\python.exe" -m pytest -q
echo.
echo Done. Double-click "Start dashboard.cmd" to open the dashboard.
pause
exit /b 0
:fail
echo.
echo The rebuild failed. Copy the messages above and share them for help.
pause
exit /b 1
