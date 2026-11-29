@echo off
setlocal
REM Starts the app from source (no EXE). Keeps its own packages in .venv so nothing else on this PC is touched.
cd /d "%~dp0"
set PY=
if not "%~1"=="" (
  if not exist "%~1" (echo ERROR: "%~1" does not exist. Give the full path to python.exe. & pause & exit /b 1)
  "%~1" -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" || (echo ERROR: that Python is not version 3.10 to 3.13. & pause & exit /b 1)
  set PY="%~1"
)
for %%V in (3.12 3.13 3.11 3.10) do (
  if not defined PY (py -%%V -c "import sys" >nul 2>&1 && set PY=py -%%V)
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3,10)<=sys.version_info[:2]<=(3,13) else 1)" >nul 2>&1 && set PY=python
)
if not defined PY (
  echo ERROR: Python 3.10 to 3.13 was not found. Install Python 3.12 from python.org, tick "Add python.exe to PATH", then run this again. What this PC reports:
  py --list 2>&1
  python --version 2>&1
  pause & exit /b 1
)
if not exist .venv\Scripts\python.exe (
  echo First run: setting up packages, this takes a few minutes...
  %PY% -m venv .venv || (echo ERROR: could not create .venv & pause & exit /b 1)
)
call .venv\Scripts\activate.bat
python -m pip install -q -r requirements.txt || (echo ERROR: package install failed. Check your internet connection. & pause & exit /b 1)
python run_app.py
pause
