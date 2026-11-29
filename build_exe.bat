@echo off
setlocal
REM Builds dist\IndAS_Workings.exe. Run this on Windows. Needs Python 3.10 to 3.13 (3.12 recommended).
cd /d "%~dp0"
set LOG=build_exe.log
echo Build started %date% %time% > %LOG%

REM Optional: build_exe.bat "C:\full\path\to\python.exe" uses that Python.
REM 1. Find a suitable Python (the "py" launcher first, then plain python)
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
echo Using: %PY%
echo Using: %PY% >> %LOG%

REM 2. Clean virtual environment so the EXE only contains what the app needs
if exist .buildenv rmdir /s /q .buildenv
%PY% -m venv .buildenv >> %LOG% 2>&1 || (echo ERROR: could not create the virtual environment. See %LOG%. & pause & exit /b 1)
call .buildenv\Scripts\activate.bat
python -m pip install --upgrade pip >> %LOG% 2>&1
python -m pip install -r requirements.txt pyinstaller >> %LOG% 2>&1 || (echo ERROR: package install failed. See %LOG%. & pause & exit /b 1)

REM 3. Build
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
python -m PyInstaller --noconfirm --clean --onefile --name IndAS_Workings ^
  --collect-all streamlit --copy-metadata streamlit ^
  --collect-all pymupdf --collect-all docx --collect-all openpyxl ^
  --hidden-import pandas --hidden-import openpyxl --hidden-import docx ^
  --exclude-module pkg_resources --exclude-module setuptools --exclude-module tkinter --exclude-module matplotlib --exclude-module IPython --exclude-module pytest ^
  --add-data "streamlit_app.py;." ^
  run_app.py >> %LOG% 2>&1 || (echo ERROR: PyInstaller failed. Send me %LOG%. & pause & exit /b 1)

REM 4. Check the EXE before declaring success
dist\IndAS_Workings.exe --selftest
if errorlevel 1 (echo ERROR: the EXE was built but its self-test failed. Send me %LOG%. & pause & exit /b 1)

echo.
echo Done. Double-click dist\IndAS_Workings.exe to start the app in your browser.
echo The first start takes 20 to 60 seconds. Windows may warn about an unknown publisher: choose More info, then Run anyway.
pause
