@echo off
title ChromaCore - Universal RGB & Hardware Monitor
cd /d "%~dp0"

if exist "%~dp0ChromaCore.exe" (
    "%~dp0ChromaCore.exe" %*
    goto :end
)

if exist "%~dp0dist\ChromaCore\ChromaCore.exe" (
    "%~dp0dist\ChromaCore\ChromaCore.exe" %*
    goto :end
)

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0run_app.py" %*
    goto :end
)

if exist "%~dp0venv\Scripts\python.exe" (
    "%~dp0venv\Scripts\python.exe" "%~dp0run_app.py" %*
    goto :end
)

python "%~dp0run_app.py" %*

:end
if errorlevel 1 pause
