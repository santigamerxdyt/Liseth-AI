@echo off
setlocal
cd /d "%~dp0"
title Liseth - Aplicacion de Escritorio

if exist ".venv\Scripts\python.exe" set "PATH=%~dp0.venv\Scripts;%PATH%"

:: 1. Verificacion de Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] No se encontro Python en el sistema o en el PATH.
    echo Por favor instala Python 3.10+ o marcalo en el PATH de Windows.
    pause
    exit /b 1
)


echo [*] Iniciando Liseth (Modo Escritorio)...
python run.py --desktop
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Liseth se cerro inesperadamente (Codigo de salida: %errorlevel%).
    echo Revisa los mensajes anteriores para identificar el motivo.
    pause
)
endlocal
