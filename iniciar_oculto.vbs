' Inicia el control remoto sin ventana (en segundo plano).
Set sh = CreateObject("WScript.Shell")
sh.CurrentDirectory = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
' Instala lo necesario solo si falta (ventana oculta, espera a que termine)
sh.Run "cmd /c python -c ""import pynput, pywebostv"" 2>nul || python -m pip install -r requirements.txt --quiet", 0, True
' Arranca el servidor sin consola
sh.Run "pythonw server.py", 0, False
