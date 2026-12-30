@echo off
title Control remoto
if not exist "%~dp0app\instalar.ps1" (
  echo.
  echo   Falta un paso: primero hay que descomprimir el archivo ZIP.
  echo   Clic derecho sobre el ZIP, "Extraer todo", y abre INSTALAR desde la carpeta nueva.
  echo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0app\instalar.ps1" %*
