@echo off
title Signature Redaction - web demo V2
rem Portable launcher (team copy). Code: _system\V2 source (commit a3d4550). Signature blacked out, printed names and titles kept visible.
rem Options pass through: --cpu  --port 8766  --no-browser
set "HERE=%~dp0"
set "REPO=%HERE%_system\V2 source"
call "%HERE%_system\find_env.bat" || (pause & exit /b 1)
set PORT=8765
if /i "%~1"=="--port" set PORT=%~2
echo ============================================================
echo  Automatic Signature Redaction - live web demo, VERSION V2
echo  Signature blacked out, printed names and titles kept visible.
echo  Code: commit a3d4550   Python: %PY%
echo  Page: http://127.0.0.1:%PORT%    Demo PDFs: %HERE%Demo PDFs
echo  Close this window or press Ctrl+C to stop.
echo ============================================================
for /f "tokens=5" %%p in ('netstat -ano ^| findstr /r /c:":%PORT% .*LISTENING"') do (
  tasklist /fi "PID eq %%p" /nh | findstr /i "python" >nul && taskkill /PID %%p /F >nul
)
if exist "%HERE%Demo PDFs" start "" explorer "%HERE%Demo PDFs"
cd /d "%REPO%"
"%PY%" -W ignore scripts\demo\demo_server.py %*
echo.
echo Demo server stopped.
pause
