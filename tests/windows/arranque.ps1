# Experimento: cuánto demora cada forma de abrirse sola en un inicio de sesión de verdad.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$clave = 'Prueba-' + [guid]::NewGuid().ToString('N').Substring(0, 12) + '!'
$quien = 'persona'
$dir = 'C:\arranque'
function Anotar($t) { Write-Host ("{0:HH:mm:ss} {1}" -f (Get-Date), $t) }

New-Item -ItemType Directory -Force $dir | Out-Null
icacls $dir /grant '*S-1-5-32-545:(OI)(CI)M' | Out-Null
New-LocalUser $quien -Password (ConvertTo-SecureString $clave -AsPlainText -Force) -PasswordNeverExpires | Out-Null
Add-LocalGroupMember -SID S-1-5-32-545 -Member $quien -ErrorAction SilentlyContinue
Add-LocalGroupMember -SID S-1-5-32-555 -Member $quien
$ts = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server'
Set-ItemProperty $ts fDenyTSConnections 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" UserAuthentication 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" SecurityLayer 1
Start-Service TermService
New-Item 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE' -Force | Out-Null
Set-ItemProperty 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE' DisablePrivacyExperience 1
New-Item 'HKCU:\Software\Microsoft\Terminal Server Client' -Force | Out-Null
Set-ItemProperty 'HKCU:\Software\Microsoft\Terminal Server Client' AuthenticationLevelOverride 0
cmdkey /generic:TERMSRV/127.0.0.2 /user:"$env:COMPUTERNAME\$quien" /pass:$clave | Out-Null

function Sesion { (quser 2>$null) -match "^\s*>?$quien\s" | Select-Object -First 1 }
function Entrar {
    & "$PSScriptRoot\como_usuario.ps1" -Orden 'start mstsc /v:127.0.0.2 /w:1024 /h:700' | Out-Null
    foreach ($i in 1..60) { if (Sesion) { return $true }; Start-Sleep 1 }
    return $false
}
function Salir {
    $s = Sesion
    if ($s) { $id = ([regex]'\s(\d+)\s+(Active|Disc)').Match($s).Groups[1].Value; logoff $id; foreach ($i in 1..40) { if (-not (Sesion)) { break }; Start-Sleep 1 } }
    Stop-Process -Name mstsc -Force -ErrorAction SilentlyContinue
}
function Foto($nombre) {
    & "$PSScriptRoot\como_usuario.ps1" -Orden "powershell -NoProfile -Command `"Add-Type -AssemblyName System.Windows.Forms, System.Drawing; `$b = [Windows.Forms.Screen]::PrimaryScreen.Bounds; `$i = New-Object Drawing.Bitmap `$b.Width, `$b.Height; [Drawing.Graphics]::FromImage(`$i).CopyFromScreen(0, 0, 0, 0, `$i.Size); `$i.Save('$dir\$nombre.png')`"" | Out-Null
}

Anotar "Windows $([Environment]::OSVersion.Version); entro por primera vez"
if (-not (Entrar)) { Foto 'no-entro'; Anotar 'NO ENTRÓ'; quser; exit 1 }
Anotar (Sesion)
foreach ($i in 1..90) { if (Get-Process explorer -IncludeUserName -ErrorAction SilentlyContinue | Where-Object UserName -like "*\$quien") { break }; Start-Sleep 1 }
Anotar 'explorador abierto'
Start-Sleep 20
Foto 'adentro'
Salir
Anotar "salió: $(-not (Sesion))"

# Cuatro formas de abrirse sola. Cada una anota a qué hora la abrieron.
$inicio = "C:\Users\$quien\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"
Anotar "carpeta Inicio: $(Test-Path $inicio)"
foreach ($n in 'carpeta', 'run', 'tarea') { Set-Content "$dir\$n.cmd" "@powershell -NoProfile -Command `"[DateTime]::UtcNow.ToString('o')`" >> $dir\$n.txt" }
$a = (New-Object -ComObject WScript.Shell).CreateShortcut("$inicio\prueba.lnk"); $a.TargetPath = "$dir\carpeta.cmd"; $a.Save()
reg load HKU\persona "C:\Users\$quien\NTUSER.DAT" | Out-Null
reg add 'HKU\persona\Software\Microsoft\Windows\CurrentVersion\Run' /v prueba /d "$dir\run.cmd" /f | Out-Null
[gc]::Collect(); reg unload HKU\persona | Out-Null
$yo = New-ScheduledTaskPrincipal -UserId "$env:COMPUTERNAME\$quien" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask prueba-tarea -Principal $yo -Trigger (New-ScheduledTaskTrigger -AtLogOn -User "$env:COMPUTERNAME\$quien") `
    -Action (New-ScheduledTaskAction "$dir\tarea.cmd") -Settings (New-ScheduledTaskSettingsSet -Priority 4 -AllowStartIfOnBatteries) | Out-Null


# --- ¿Contesta Windows por su nombre a como pregunta un Android? -----------------------------------
Set-Content "$dir\nombre.py" @"
import socket, struct, subprocess, sys
name = socket.gethostname()
ips = [i[4][0] for i in socket.getaddrinfo(name, None, socket.AF_INET)]
q = b''.join(bytes([len(p)]) + p.encode() for p in (name.lower(), 'local')) + b'\0'
for ip in ips:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((ip, 0)); s.settimeout(3)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
    s.sendto(struct.pack('>6H', 0x1234, 0, 1, 0, 0, 0) + q + struct.pack('>2H', 1, 1), ('224.0.0.251', 5353))
    try:
        data, who = s.recvfrom(2000)
        n = struct.unpack('>6H', data[:12]); found = []
        for i in range(12, len(data) - 14):
            if data[i:i + 4] in (b'\0\1\0\1', b'\0\1\x80\1') and data[i + 8:i + 10] == b'\0\4': found.append(socket.inet_ntoa(data[i + 10:i + 14]))
        print('por', ip, 'contesta', who, 'id', hex(n[0]), 'respuestas', n[3], found)
    except OSError as e: print('por', ip, 'NO CONTESTA', e)
"@
python "$dir\nombre.py" | ForEach-Object { Anotar "nombre: $_" }
Get-NetFirewallRule -DisplayName 'mDNS*' -ErrorAction SilentlyContinue | ForEach-Object { Anotar "regla: $($_.DisplayName) | $($_.Direction) | perfil $($_.Profile) | $($_.Enabled) | $($_.Action)" }
$imagen = if ([Environment]::OSVersion.Version.Build -gt 26000) { 'ltsc2025' } else { 'ltsc2022' }
$ErrorActionPreference = 'Continue'
foreach ($i in 1..15) { Start-Service docker -ErrorAction SilentlyContinue; docker pull -q "mcr.microsoft.com/windows/nanoserver:$imagen" 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 2 }
Anotar "desde un contenedor: $((docker run --rm "mcr.microsoft.com/windows/nanoserver:$imagen" cmd /c "ping -4 -n 1 $env:COMPUTERNAME.local" 2>&1) -join ' ')"
$ErrorActionPreference = 'Stop'

# --- ¿Cuánto demora con el PC ocupado, como recién prendido? -----------------------------------------
foreach ($vuelta in 'desocupado', 'ocupado', 'ocupado otra vez') {
    Remove-Item "$dir\*.txt" -ErrorAction SilentlyContinue
    $carga = @()
    if ($vuelta -ne 'desocupado') { $carga = 1..([Environment]::ProcessorCount) | ForEach-Object { Start-Process python -ArgumentList '-c "while 1: pass"' -WindowStyle Hidden -PassThru } }
    if (-not (Entrar)) { Foto "no-entro"; Anotar 'no entró'; break }
    foreach ($i in 1..240) { if ((Test-Path "$dir\carpeta.txt") -and (Test-Path "$dir\run.txt") -and (Test-Path "$dir\tarea.txt")) { break }; Start-Sleep 1 }
    Start-Sleep 1
    $sesion = Get-CimInstance Win32_LogonSession | Where-Object LogonType -in 2, 10 | Sort-Object StartTime | Select-Object -Last 1
    $t0 = $sesion.StartTime.ToUniversalTime()
    foreach ($n in 'tarea', 'run', 'carpeta') {
        $f = "$dir\$n.txt"
        $s = if (Test-Path $f) { '{0:0.0} s' -f ([DateTime]::Parse((Get-Content $f | Select-Object -First 1), $null, 'RoundtripKind') - $t0).TotalSeconds } else { 'NO SE ABRIÓ en 4 minutos' }
        Anotar "$vuelta, $n : $s después de iniciar sesión"
    }
    $carga | Stop-Process -Force
    Salir
}
