# Corre una orden igual que un doble clic: en el escritorio de la persona.
# Con -Limitado, además, sin permisos de administrador, como cualquier programa en un PC de casa.
# (Los equipos de GitHub tienen apagado el control de cuentas, y ahí todo corre como administrador.)
# Con -Cuenta, en el escritorio de otra persona que ya inició sesión.
param([Parameter(Mandatory)][string]$Orden, [int]$Minutos = 5, [switch]$Limitado, [string]$Cuenta = "$env:USERDOMAIN\$env:USERNAME")
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$base = Join-Path $env:RUNNER_TEMP ([guid]::NewGuid().ToString('N'))
[IO.File]::WriteAllText("$base.cmd", (@(
    '@echo off', 'chcp 65001 >nul', "cd /d `"$PWD`"", "set `"PATH=$env:PATH`"", 'set PYTHONUTF8=1',
    "($Orden) <nul >`"$base.txt`" 2>&1", "echo %errorlevel% >`"$base.fin`""
) -join "`r`n"))
$accion = New-ScheduledTaskAction -Execute cmd.exe -Argument "/c `"$base.cmd`""
if ($Limitado) {
    # Windows arranca un programa marcado con nivel «medio» en ese nivel, y sus hijos lo heredan
    $medio = Join-Path $env:RUNNER_TEMP 'cmd-medio.exe'
    if (-not (Test-Path $medio)) { Copy-Item "$env:SystemRoot\System32\cmd.exe" $medio; icacls $medio /setintegritylevel M | Out-Null }
    $accion = New-ScheduledTaskAction -Execute conhost.exe -Argument "--headless `"$medio`" /c `"$base.cmd`""
}
$persona = New-ScheduledTaskPrincipal -UserId $Cuenta -LogonType Interactive -RunLevel Limited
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
