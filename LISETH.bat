@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Abre INSTALAR_LISETH.bat en el paquete completo.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -I -B tools\liseth_admin.py wizard
