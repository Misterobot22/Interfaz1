@echo off
cd /d "%~dp0"
if exist acceso.txt (start notepad acceso.txt) else (echo Aun no existe acceso.txt. Inicia el programa primero. & pause)
