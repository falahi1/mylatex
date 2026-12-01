@echo off
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
    powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Run setup.cmd first.','MyLaTeX')"
    exit /b 1
)
set PYTHONPATH=%~dp0backend
start "" "%~dp0.venv\Scripts\pythonw.exe" -m studio --open --root "%~dp0."
