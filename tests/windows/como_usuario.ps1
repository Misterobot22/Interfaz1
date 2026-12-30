# Corre una orden igual que un doble clic: en el escritorio de la persona y sin permisos de
# administrador (los pasos de GitHub Actions sí los tienen, y esconderían problemas).
param([Parameter(Mandatory)][string]$Orden, [int]$Minutos = 5)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$base = Join-Path $env:RUNNER_TEMP ([guid]::NewGuid().ToString('N'))
[IO.File]::WriteAllText("$base.cmd", (@(
    '@echo off', 'chcp 65001 >nul', "cd /d `"$PWD`"", "set `"PATH=$env:PATH`"", 'set PYTHONUTF8=1',
    "$Orden <nul >`"$base.txt`" 2>&1", "echo %errorlevel% >`"$base.fin`""
) -join "`r`n"))
$accion = New-ScheduledTaskAction -Execute cmd.exe -Argument "/c `"$base.cmd`""
$persona = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
$ajustes = New-ScheduledTaskSettingsSet -Priority 4 -AllowStartIfOnBatteries
$tarea = Split-Path $base -Leaf
Register-ScheduledTask $tarea -Action $accion -Principal $persona -Settings $ajustes | Out-Null
Start-ScheduledTask $tarea
$limite = (Get-Date).AddMinutes($Minutos)
while (-not (Test-Path "$base.fin") -and (Get-Date) -lt $limite) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 300
if (Test-Path "$base.txt") { Get-Content "$base.txt" -Encoding UTF8 }
if (-not (Test-Path "$base.fin")) {
    "NO TERMINÓ en $Minutos minutos. Tarea: $((Get-ScheduledTaskInfo $tarea).LastTaskResult)"
    exit 99
}
exit [int](Get-Content "$base.fin")
