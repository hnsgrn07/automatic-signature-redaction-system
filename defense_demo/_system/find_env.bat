@echo off
rem Finds the pipeline Python environment and the DocTR model folder on THIS laptop.
rem Order: SR_PYTHON (set it yourself) -> Geron (D:\doctr-env) -> Ben (C:\Users\Angelo\Thesis\iter2-env)
rem        -> %USERPROFILE%\Thesis\iter2-env. Sets PY, DOCTR_CACHE_DIR, THESIS_ROOT (package-local).
set PY=
if defined SR_PYTHON if exist "%SR_PYTHON%" set "PY=%SR_PYTHON%"
if not defined PY if exist "D:\doctr-env\Scripts\python.exe" set "PY=D:\doctr-env\Scripts\python.exe"
if not defined PY if exist "C:\Users\Angelo\Thesis\iter2-env\Scripts\python.exe" set "PY=C:\Users\Angelo\Thesis\iter2-env\Scripts\python.exe"
if not defined PY if exist "%USERPROFILE%\Thesis\iter2-env\Scripts\python.exe" set "PY=%USERPROFILE%\Thesis\iter2-env\Scripts\python.exe"
if exist "D:\doctr-cache" set "DOCTR_CACHE_DIR=D:\doctr-cache"
if not exist "D:\doctr-cache" if exist "C:\Users\Angelo\Thesis\doctr-cache" set "DOCTR_CACHE_DIR=C:\Users\Angelo\Thesis\doctr-cache"
if not defined DOCTR_CACHE_DIR if exist "%USERPROFILE%\Thesis\doctr-cache" set "DOCTR_CACHE_DIR=%USERPROFILE%\Thesis\doctr-cache"
set "THESIS_ROOT=%~dp0work"
set PYTHONWARNINGS=ignore
if defined PY exit /b 0
echo.
echo  No pipeline Python environment was found on this laptop.
echo  - For the web demo, install SignatureRedaction_Setup_2026-12-01.exe (shared with this zip)
echo    and start "Signature Redaction" from the Start menu.
echo  - Or, if you have an environment elsewhere, run:  set SR_PYTHON=C:\path\to\python.exe
echo    in a command window and start this launcher from that window.
echo.
exit /b 1
