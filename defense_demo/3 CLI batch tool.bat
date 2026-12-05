@echo off
title Signature Redaction - batch tool (CLI) demo
rem Portable launcher (team copy). Double-click = the PDFs in "CLI input". Drag a PDF or folder onto this file
rem to run on it. Extra options after the folder go to the tool (--no-keep-names, --no-marks, --cpu).
rem Sealed TEST documents are refused (SHA-256 check) before anything runs.
set "HERE=%~dp0"
set "REPO=%HERE%_system\V2 source"
call "%HERE%_system\find_env.bat" || (pause & exit /b 1)
set "INPUT=%HERE%CLI input"
if not "%~1"=="" set "INPUT=%~1"
set EXTRA=
shift
:args
if "%~1"=="" goto argsdone
set EXTRA=%EXTRA% %1
shift
goto args
:argsdone
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd_HHmmss"') do set TS=%%t
set "OUT=%HERE%CLI output\run_%TS%"
echo ============================================================
echo  Automatic Signature Redaction - batch tool (command line)
echo  Code:   commit a3d4550, printed names kept    Python: %PY%
echo  Input:  %INPUT%
echo  Output: %OUT%
echo ============================================================
"%PY%" -W ignore "%HERE%_system\cli_guard.py" "%INPUT%"
if errorlevel 1 (
  echo.
  echo Nothing was run.
  pause
  exit /b 1
)
cd /d "%REPO%"
"%PY%" -W ignore scripts\pipeline\redact_cli.py "%INPUT%" --out "%OUT%"%EXTRA%
echo.
if exist "%OUT%\redacted" start "" explorer "%OUT%\redacted"
if exist "%OUT%" start "" explorer "%OUT%"
echo Results: %OUT%
pause
