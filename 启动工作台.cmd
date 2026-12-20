@echo off
rem Copyright (C) 2026 Yu Junzhan
rem Additional attribution term under AGPL-3.0 section 7(b): see NOTICE.
rem SPDX-License-Identifier: AGPL-3.0-only
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  py -3.12 -m venv .venv
  if errorlevel 1 goto fail
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)
"%PY%" -c "import reportlab,openpyxl" >nul 2>&1
if errorlevel 1 (
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
)
"%PY%" launch.py
if not errorlevel 1 exit /b 0
:fail
echo Please check Python 3.12 and requirements.txt.
pause
