# Prueba que el control se abra solo, y pronto, al iniciar sesión (lo corre .github/workflows/pruebas.yml).
# Inicia sesión de verdad: crea una cuenta común y entra por escritorio remoto a este mismo equipo.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$Quien = 'María Ñandú'
$Cuenta = "$env:COMPUTERNAME\$Quien"
$Clave = 'Aa1!' + [guid]::NewGuid().ToString('N').Substring(0, 16)
$Destino = "C:\Users\$Quien\ControlRemoto"
$Tarea = "Control remoto ($Quien)"
$Imagen = 'mcr.microsoft.com/windows/nanoserver:ltsc2025'
$script:fallas = 0

function Anotar($texto) { Write-Host ('{0:HH:mm:ss} {1}' -f (Get-Date), $texto) }
function Revisar($que, $bien, $detalle = '') {
    if (-not $bien) { $script:fallas++ }
    Anotar ('{0} {1}{2}' -f $(if ($bien) { 'OK   ' } else { 'FALLA' }), $que, $(if ("$detalle") { " ($detalle)" }))
}
function Responde {
    try { (Invoke-WebRequest http://127.0.0.1:8765/ping -UseBasicParsing -TimeoutSec 2).Content -match 'control-remoto' } catch { $false }
}
function Copias { @(Get-CimInstance Win32_Process -Filter "Name LIKE 'py%'" | Where-Object { $_.CommandLine -like "*$Destino\app\server.py*" }) }
function Sesion { Get-Process -IncludeUserName | Where-Object UserName -eq $Cuenta | Select-Object -First 1 -ExpandProperty SessionId }
function Entrar {
    & "$PSScriptRoot\como_usuario.ps1" 'start mstsc /v:127.0.0.2 /w:1024 /h:700' | Out-Null
    foreach ($i in 1..120) { if (Sesion) { break }; Start-Sleep -Milliseconds 500 }
    if (-not (Sesion)) { Pantalla; throw 'No se pudo iniciar sesión' }
    Get-CimInstance Win32_LogonSession | Where-Object LogonType -in 2, 10 | Sort-Object StartTime | Select-Object -Last 1 -ExpandProperty StartTime
}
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
function Salir {
    if ($id = Sesion) { logoff $id }
    foreach ($i in 1..60) { if (-not (Sesion)) { break }; Start-Sleep -Milliseconds 500 }
    Stop-Process -Name mstsc -Force -ErrorAction SilentlyContinue
}
function Demora($desde, $limite) {  # segundos desde que inició sesión hasta que el control atiende
    while (((Get-Date) - $desde).TotalSeconds -lt $limite) { if (Responde) { return [math]::Round(((Get-Date) - $desde).TotalSeconds, 1) }; Start-Sleep -Milliseconds 200 }
    return 999
}

# --- Una cuenta común, y escritorio remoto sin preguntas ------------------------------------------------
New-LocalUser $Quien -Password (ConvertTo-SecureString $Clave -AsPlainText -Force) -PasswordNeverExpires | Out-Null
foreach ($grupo in 'S-1-5-32-545', 'S-1-5-32-555') { Add-LocalGroupMember -SID $grupo -Member $Quien -ErrorAction SilentlyContinue }
foreach ($carpeta in $env:RUNNER_TEMP, $PWD) { icacls $carpeta /grant '*S-1-5-32-545:(OI)(CI)M' | Out-Null }
$ts = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server'
Set-ItemProperty $ts fDenyTSConnections 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" UserAuthentication 0
Set-ItemProperty "$ts\WinStations\RDP-Tcp" SecurityLayer 1
Start-Service TermService
$oobe = 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\OOBE'
New-Item $oobe -Force | Out-Null
Set-ItemProperty $oobe DisablePrivacyExperience 1
New-Item 'HKCU:\Software\Microsoft\Terminal Server Client' -Force | Out-Null
Set-ItemProperty 'HKCU:\Software\Microsoft\Terminal Server Client' AuthenticationLevelOverride 0
Set-NetFirewallProfile -All -Enabled True -DefaultInboundAction Block  # como en un PC de casa
# (cmdkey exige las comillas justo ahí cuando el nombre lleva un espacio, y PowerShell las movería)
Start-Process cmdkey -ArgumentList "/generic:TERMSRV/127.0.0.2 /user:`"$Cuenta`" /pass:$Clave" -Wait -WindowStyle Hidden

# --- Instalar. El permiso lo da otra cuenta, la de administrador -------------------------------------------
Entrar | Out-Null
foreach ($i in 1..60) { if (Get-Process explorer -IncludeUserName | Where-Object UserName -eq $Cuenta) { break }; Start-Sleep 1 }
$python = (python -c 'import sys; print(sys.executable)')
& app\instalar.ps1 -Paso dar-permisos -Persona $Cuenta -Destino $Destino -CarpetaPython (Split-Path $python) -SinVentana $python.Replace('python.exe', 'pythonw.exe')
$salida = & "$PSScriptRoot\como_usuario.ps1" 'call INSTALAR.bat' -Cuenta $Cuenta
$codigo = $LASTEXITCODE
Revisar 'una cuenta común instala, y no le pide de nuevo el permiso' ($codigo -eq 0 -and "$salida" -match 'Listo' -and "$salida" -notmatch 'preguntar|Sin ese') "código $codigo"
if ($script:fallas) { Anotar ($salida -join "`n") }
Revisar 'queda funcionando' (Responde)
Salir
Revisar 'al cerrar la sesión se cierra' (-not (Responde) -and -not (Copias))

# --- Prender el PC ----------------------------------------------------------------------------------------
# Recién prendido, Windows está ocupado, y retrasa lo que está en la carpeta Inicio
$carga = 1..([Environment]::ProcessorCount) | ForEach-Object { Start-Process python -ArgumentList '-c "while 1: pass"' -WindowStyle Hidden -PassThru }
$desde = Entrar
$demora = Demora $desde 120
Revisar 'al iniciar sesión se abre solo, aunque el PC esté ocupado' ($demora -lt 20) "$demora s"
Start-Sleep 5
$carga | Stop-Process -Force
Start-Sleep 25  # ahora Windows abre lo de la carpeta Inicio, y el control se encuentra con que ya estaba abierto
$copias = Copias
Revisar 'queda un solo vigilante y un solo servidor' ($copias.Count -eq 2 -and (Responde)) "$($copias.Count)"
Salir

Disable-ScheduledTask $Tarea | Out-Null
$demora = Demora (Entrar) 120
Revisar 'si la tarea falla, se abre igual desde la carpeta Inicio' ($demora -lt 60) "$demora s"

# --- El nombre del PC ------------------------------------------------------------------------------------------
# Otros equipos de la red son contenedores: un Android, un iPhone, y una impresora que también tiene nombre
Set-Content "$env:RUNNER_TEMP\nombre.py" -Encoding UTF8 @'
import socket, struct, sys, time
GROUP = "224.0.0.251"
def label(name): return bytes([len(name)]) + name.lower().encode() + b"\5local\0"
def listening():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("", 5353))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton("0.0.0.0"))
    return s
def ask(name, s, kind=1, group=GROUP):
    s.settimeout(1); question = struct.pack(">6H", 7, 0, 1, 0, 0, 0) + label(name) + struct.pack(">2H", kind, 1)
    start = time.time(); tries = 0
    while tries < 3:
        s.sendto(question, (group, 5353)); tries += 1
        try:
            while True:
                data, who = s.recvfrom(2000)
                if data[2] & 0x80: return f"{data[7]} respuesta: {'.'.join(map(str, data[-4:])) if data[7] else '-'} en {1000 * (time.time() - start):.0f} ms, intento {tries}"
        except OSError: pass
    return "nadie contesta"
udp = lambda family: socket.socket(family, socket.SOCK_DGRAM)
for _ in range(60):  # recién prendido, a un contenedor le puede faltar la red
    try: udp(socket.AF_INET).sendto(b"", (GROUP, 5353)); break
    except OSError: time.sleep(0.5)
if sys.argv[1] == "impresora":
    s = listening(); s.settimeout(60); me = socket.gethostbyname(socket.gethostname()); print("lista", flush=True)
    while True:
        data, who = s.recvfrom(2000)
        if data[2] & 0x80 or label("impresora") not in data.lower(): continue
        direct = who[1] != 5353 or data[-2] & 0x80
        s.sendto(struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + label("impresora") + struct.pack(">2HIH", 1, 0x8001, 120, 4) + socket.inet_aton(me), who if direct else (GROUP, 5353))
print("Android:", ask(sys.argv[2], udp(socket.AF_INET)))
try: print("Android, IPv6:", ask(sys.argv[2], udp(socket.AF_INET6), 28, "ff02::fb"))
except OSError as e: print("Android, IPv6: no hay", e)
print("iPhone:", ask(sys.argv[2], listening()))
'@
$ErrorActionPreference = 'Continue'
foreach ($i in 1..40) { Start-Service docker -ErrorAction SilentlyContinue; docker pull -q $Imagen 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 2 }
$ip = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'vEthernet (nat)').IPAddress
$equipo = '-v', "$(Split-Path $python):C:\py", '-v', "${env:RUNNER_TEMP}:C:\prueba", $Imagen, 'C:\py\python.exe', '-X', 'utf8', 'C:\prueba\nombre.py'
$r = docker run --rm @equipo preguntar $env:COMPUTERNAME 2>&1
foreach ($quien in 'Android', 'iPhone') {
    $dijo = "$r" -match "${quien}: (.*?intento \d|nadie contesta)"
    Revisar "el PC le contesta por su nombre a un $quien" ($dijo -and $Matches[1] -match "respuesta: $([regex]::Escape($ip)) ") $(if ($dijo) { $Matches[1] } else { "$r" })
}
Anotar "IPv6: $("$r" -replace '.*Android, IPv6: ' -replace 'iPhone.*')"
function Buscar-Impresora { Clear-DnsClientCache; (Resolve-DnsName impresora.local -Type A -ErrorAction SilentlyContinue | Where-Object IPAddress).IPAddress -join ' ' }
docker run -d --name impresora @equipo impresora | Out-Null
Start-Sleep 3
$suya = docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' impresora
$vista = Buscar-Impresora
Revisar 'el PC sigue encontrando a los otros equipos por su nombre' ($vista -and $vista -eq $suya) "es $suya, la ve en «$vista»"
if ($vista -ne $suya) { Salir; Anotar "  sin el control abierto la ve en «$(Buscar-Impresora)»; $(docker logs impresora 2>&1)" }
docker rm -f impresora | Out-Null
Salir
Anotar "$script:fallas fallas"
exit [int][bool]$script:fallas
