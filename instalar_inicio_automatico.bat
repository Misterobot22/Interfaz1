@echo off
set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%STARTUP%\Control remoto.lnk'); $s.TargetPath='%~dp0iniciar_oculto.vbs'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"
if exist "%STARTUP%\Control remoto.lnk" (
  echo Listo. El control remoto se abrira solo al encender el PC.
  echo No muevas ni borres esta carpeta.
) else (
  echo No se pudo crear el acceso directo.
)
pause
