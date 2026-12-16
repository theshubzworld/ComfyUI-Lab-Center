@echo off
title ComfyUI Lab Control Center
setlocal EnableExtensions

cd /d "%~dp0"

set "PY_EXE="
if exist "%~dp0App\python_embeded\python.exe" (
    set "PY_EXE=%~dp0App\python_embeded\python.exe"
) else if exist "%~dp0python_embeded\python.exe" (
    set "PY_EXE=%~dp0python_embeded\python.exe"
) else if exist "%~dp0ComfyUI_windows_portable\python_embeded\python.exe" (
    set "PY_EXE=%~dp0ComfyUI_windows_portable\python_embeded\python.exe"
) else if exist "%~dp0..\App\python_embeded\python.exe" (
    set "PY_EXE=%~dp0..\App\python_embeded\python.exe"
) else if exist "%~dp0..\python_embeded\python.exe" (
    set "PY_EXE=%~dp0..\python_embeded\python.exe"
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "PY_EXE=%~dp0.venv\Scripts\python.exe"
) else if exist "%~dp0venv\Scripts\python.exe" (
    set "PY_EXE=%~dp0venv\Scripts\python.exe"
) else if exist "%~dp0ComfyUI\.venv\Scripts\python.exe" (
    set "PY_EXE=%~dp0ComfyUI\.venv\Scripts\python.exe"
) else if exist "%~dp0..\.venv\Scripts\python.exe" (
    set "PY_EXE=%~dp0..\.venv\Scripts\python.exe"
) else (
    set "PY_EXE=python"
)

set "SERVER_PY="
if exist "%~dp0LabCenter\server.py" (
    set "SERVER_PY=%~dp0LabCenter\server.py"
) else if exist "%~dp0ComfyUI-Lab-Center\LabCenter\server.py" (
    set "SERVER_PY=%~dp0ComfyUI-Lab-Center\LabCenter\server.py"
) else if exist "%~dp0server.py" (
    set "SERVER_PY=%~dp0server.py"
) else (
    echo ERROR: LabCenter\server.py not found next to %~nx0
    pause
    exit /b 1
)

echo Launching ComfyUI Lab Control Center...
"%PY_EXE%" "%SERVER_PY%"

if errorlevel 1 (
    echo.
    echo Server exited with an error.
    pause
)
