@echo off
rem Opens the code (V2, commit a3d4550) in VS Code at redact_cli.py line 141 and writes run configurations
rem for this laptop: Run and Debug (Ctrl+Shift+D) -> pick one -> F5. Code files are read-only in the editor.
set "HERE=%~dp0"
set "REPO=%HERE%_system\V2 source"
call "%HERE%_system\find_env.bat"
set "CODE="
for /f "delims=" %%c in ('where code.cmd 2^>nul') do if not defined CODE set "CODE=%%c"
if not defined CODE if exist "%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd" set "CODE=%LOCALAPPDATA%\Programs\Microsoft VS Code\bin\code.cmd"
if not defined CODE if exist "C:\Program Files\Microsoft VS Code\bin\code.cmd" set "CODE=C:\Program Files\Microsoft VS Code\bin\code.cmd"
if not defined CODE (
  echo VS Code was not found on this laptop. Open "%REPO%\scripts\pipeline\redact_cli.py" in any editor.
  pause
  exit /b 1
)
if defined PY "%PY%" "%HERE%_system\write_vscode.py" "%REPO%" "%PY%" "%DOCTR_CACHE_DIR%" "%THESIS_ROOT%" "%HERE%_system\cli_guard.py"
call "%CODE%" "%REPO%" --goto "%REPO%\scripts\pipeline\redact_cli.py:141"
