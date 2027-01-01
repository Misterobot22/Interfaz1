# Experimento temporal: qué impide iniciar sesión.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
function Anotar($texto) { Write-Host ('{0:HH:mm:ss} {1}' -f (Get-Date), $texto) }
function Pantalla {  # lo que dicen las ventanas abiertas, para entender una falla
    Set-Content "$env:RUNNER_TEMP\pantalla.ps1" -Encoding UTF8 @'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$todo = [Windows.Automation.Condition]::TrueCondition
foreach ($ventana in [Windows.Automation.AutomationElement]::RootElement.FindAll('Children', $todo)) {
    $textos = $ventana.FindAll('Descendants', $todo) | ForEach-Object { $_.Current.Name } | Where-Object { $_ } | Select-Object -Unique -First 30
    "[$($ventana.Current.Name)] $($textos -join ' | ')"
}
'@
    & "$PSScriptRoot\como_usuario.ps1" "powershell -NoProfile -ExecutionPolicy Bypass -File `"$env:RUNNER_TEMP\pantalla.ps1`"" | ForEach-Object { Anotar "en pantalla: $_" }
}

$Clave = 'Aa1!' + [guid]::NewGuid().ToString('N').Substring(0, 16)
$ts = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server'
Set-ItemProperty $ts fDenyTSConnections 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" UserAuthentication 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" SecurityLayer 1
Start-Service TermService
New-Item 'HKCU:\Software\Microsoft\Terminal Server Client' -Force | Out-Null
Set-ItemProperty 'HKCU:\Software\Microsoft\Terminal Server Client' AuthenticationLevelOverride 0
Anotar "cortafuegos al partir: $((Get-NetFirewallProfile | ForEach-Object { "$($_.Name)=$($_.Enabled)/$($_.DefaultInboundAction)" }) -join ' ')"
$n = 0
foreach ($quien in 'persona', 'María Ñandú', 'Maria Nandu', 'MaríaÑandú') {
    New-LocalUser $quien -Password (ConvertTo-SecureString $Clave -AsPlainText -Force) -PasswordNeverExpires | Out-Null
    foreach ($grupo in 'S-1-5-32-545', 'S-1-5-32-555') { Add-LocalGroupMember -SID $grupo -Member $quien -ErrorAction SilentlyContinue }
}
foreach ($muro in $false, $true) {
    if ($muro) { Set-NetFirewallProfile -All -Enabled True -DefaultInboundAction Block }
    foreach ($quien in 'persona', 'María Ñandú', 'Maria Nandu', 'MaríaÑandú') {
        $n++; $cuenta = "$env:COMPUTERNAME\$quien"
        $r = cmdkey /generic:TERMSRV/127.0.0.2 "/user:$cuenta" "/pass:$Clave"
        $lista = (cmdkey /list) -match 'User|Usuario'
        & "$PSScriptRoot\como_usuario.ps1" 'start mstsc /v:127.0.0.2 /w:1024 /h:700' | Out-Null
        $suya = $null
        foreach ($i in 1..40) { $suya = Get-Process -IncludeUserName | Where-Object UserName -eq $cuenta | Select-Object -First 1; if ($suya) { break }; Start-Sleep -Milliseconds 500 }
        Anotar "$n. «$quien» con cortafuegos=$muro : entró=$([bool]$suya) | cmdkey: $("$r".Trim()) | $("$lista".Trim())"
        if (-not $suya) { Pantalla }
        if ($suya) { logoff $suya.SessionId; Start-Sleep 3 }
        Stop-Process -Name mstsc -Force -ErrorAction SilentlyContinue; Start-Sleep 1
    }
}
