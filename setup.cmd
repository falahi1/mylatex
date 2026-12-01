@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating the Python environment...
    python -m venv .venv
    if errorlevel 1 goto :fail_python
)

echo Installing Python dependencies...
".venv\Scripts\python.exe" scripts\install_deps.py --dev
if errorlevel 1 goto :fail_deps

rem Registers the "mylatex" command in this environment (the dependencies are already installed).
".venv\Scripts\python.exe" -m pip install -e . --no-deps
if %errorlevel% neq 0 goto :fail_deps

rem Outside a ( ) block so %errorlevel% is read after each step. npm can exit with
rem a negative code (-4077 on a dropped download), which "if errorlevel 1" misses.
if not exist "frontend\package.json" goto :frontend_done
echo Building the frontend...
pushd frontend
call npm ci
if %errorlevel% neq 0 popd & goto :fail_npm
call npm run build
if %errorlevel% neq 0 popd & goto :fail_npm
popd
:frontend_done

echo.
echo Setup finished. Start MyLaTeX with ".venv\Scripts\mylatex" in a project folder, or double-click "Start Studio.cmd".
exit /b 0

:fail_python
echo.
echo SETUP FAILED: could not create the Python environment. Is Python installed and on PATH?
exit /b 1

:fail_deps
echo.
echo SETUP FAILED: installing the Python dependencies failed. See the messages above.
exit /b 1

:fail_npm
echo.
echo SETUP FAILED: the frontend build failed. Is Node.js installed? See the messages above.
exit /b 1
