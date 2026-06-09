@echo off
REM ScrollSnap Desktop launcher (Windows). Creates the venv on first run, then launches.
setlocal
cd /d "%~dp0"

set "PYTHON=python"
set "VENV=.venv"

if not exist "%VENV%\Scripts\python.exe" (
  echo Creating virtualenv (.venv)...
  "%PYTHON%" -m venv "%VENV%"
  "%VENV%\Scripts\python.exe" -m pip install --upgrade pip
  "%VENV%\Scripts\python.exe" -m pip install -r requirements.txt
)

"%VENV%\Scripts\python.exe" -m scrollsnap
endlocal
