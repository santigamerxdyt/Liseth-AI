@echo off
setlocal
cd /d "%~dp0"
py -3.14 -I -B tools\liseth_setup.py
if errorlevel 1 (
  echo Comprueba Python 3.14 x64 con Tcl/Tk y la integridad del paquete.
  pause
  exit /b 1
)
