# Prueba el instalador en un Windows de verdad (lo corre .github/workflows/pruebas.yml).
# Parte de un PC como el de alguien que ya usaba la versión anterior.
param([ValidateSet('instalar', 'desinstalar')][string]$Parte = 'instalar')
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$Aqui = $PSScriptRoot
$Repo = Resolve-Path "$Aqui\..\.."
$Destino = "$env:USERPROFILE\ControlRemoto"
$Inicio = Join-Path ([Environment]::GetFolderPath('Startup')) 'Control remoto.lnk'
$Escritorio = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Control remoto.lnk'
$Ficha = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ControlRemoto'
$Imagen = 'mcr.microsoft.com/windows/nanoserver:ltsc2025'
$script:fallas = 0

function Anotar($texto) { Write-Host $texto }
function Revisar($que, $bien, $detalle = '') {
    if (-not $bien) { $script:fallas++ }
    Anotar ("{0} {1}{2}" -f $(if ($bien) { 'OK   ' } else { 'FALLA' }), $que, $(if ("$detalle") { " ($detalle)" }))
}
function Terminar {
    Anotar "$script:fallas fallas"
    exit [int][bool]$script:fallas
}
function Como-Persona($orden, $minutos = 5) {
    $salida = & "$Aqui\como_usuario.ps1" -Orden $orden -Minutos $minutos
    $script:codigo = $LASTEXITCODE
    $salida -join "`n"
}
function Bloqueos { @(Get-NetFirewallRule -Direction Inbound -Action Block -ErrorAction SilentlyContinue) }
function Copias { @(Get-CimInstance Win32_Process -Filter "Name LIKE 'py%'" | Where-Object { $_.CommandLine -like "*$Destino\app\server.py*" }) }
function Preparar-Otro-Equipo {
    $ErrorActionPreference = 'Continue'
    foreach ($i in 1..40) {  # a veces los contenedores todavía no arrancan
        Start-Service docker -ErrorAction SilentlyContinue
        docker pull -q $Imagen 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return }
        Start-Sleep 2
    }
    throw 'No arrancaron los contenedores'
}
function Desde-Otro-Equipo {
    # Un contenedor tiene su propia dirección: para el cortafuegos es otro aparato de la red
    $ip = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'vEthernet (nat)').IPAddress
    $r = docker run --rm $Imagen curl.exe -s -m 6 "http://${ip}:8765/ping" 2>$null
    if ("$r" -match 'control-remoto|version-anterior') { $Matches[0] } else { 'no llega' }
}

if ($Parte -eq 'instalar') {
    Preparar-Otro-Equipo

    # Avisos de permisos: se responden solos con "Sí". Cortafuegos como en un PC de casa.
    $politica = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
    Set-ItemProperty $politica ConsentPromptBehaviorAdmin 0
    Set-NetFirewallProfile -All -Enabled True -DefaultInboundAction Block -NotifyOnListen True

    # La versión anterior, funcionando y con acceso directo de inicio
    $viejo = 'C:\version anterior'
    New-Item -ItemType Directory -Force $viejo | Out-Null
    Set-Content "$viejo\iniciar_oculto.vbs" "' versión anterior"
    Set-Content "$viejo\server.py" @'
import http.server
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"version-anterior")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("0.0.0.0", 8765), H).serve_forever()
'@
    $acceso = (New-Object -ComObject WScript.Shell).CreateShortcut($Inicio)
    $acceso.TargetPath = "$viejo\iniciar_oculto.vbs"; $acceso.WorkingDirectory = $viejo; $acceso.WindowStyle = 7; $acceso.Save()
    $pythonw = Join-Path (Split-Path (python -c 'import sys; print(sys.executable)')) 'pythonw.exe'

    $antes = @(Bloqueos | ForEach-Object Name)
    # ¿Windows también bloquea a un programa que solo pregunta algo en la red, como al buscar la tele?
    $otro = Join-Path (Split-Path $pythonw) 'pythonw-prueba.exe'
    Copy-Item $pythonw $otro
    $ip = (Get-NetIPConfiguration | Where-Object IPv4DefaultGateway)[0].IPv4Address.IPAddress
    Como-Persona "start `"`" /wait `"$otro`" -c `"import socket; s = socket.socket(2, 2); s.bind(('$ip', 0)); s.settimeout(3); s.sendto(b'x', ('239.255.255.250', 1900)); s.recvfrom(9)`"" | Out-Null
    $creadas = @(Bloqueos | Where-Object { $antes -notcontains $_.Name })
    Anotar "INFO  al preguntar en la red desde un puerto cualquiera, Windows creó $($creadas.Count) bloqueos"
    $creadas | Remove-NetFirewallRule
    Como-Persona "start `"`" /d `"$viejo`" `"$pythonw`" server.py" | Out-Null
    Start-Sleep 5
    $creadas = @(Bloqueos | Where-Object { $antes -notcontains $_.Name })
    Anotar "INFO  al escuchar sin permiso, Windows creó $($creadas.Count) bloqueos: $(($creadas | ForEach-Object Name) -join '; ')"
    Anotar "INFO  ventanas a la vista:`n$(Como-Persona 'python tests\windows\test_control.py mirar')"
    $creadas | Remove-NetFirewallRule
    Anotar "INFO  versión anterior desde otro equipo, sin permiso: $(Desde-Otro-Equipo)"
    New-NetFirewallRule -Name prueba -DisplayName prueba -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 | Out-Null
    Anotar "INFO  con permiso para el puerto: $(Desde-Otro-Equipo)"
    foreach ($p in 'TCP', 'UDP') {  # lo que deja Windows si se cierra su aviso sin aceptar
        New-NetFirewallRule -Name "$p Query User{$([guid]::NewGuid())}$pythonw" -DisplayName 'pythonw.exe' -Direction Inbound `
            -Action Block -Protocol $p -Program $pythonw -Profile Any | Out-Null
    }
    Anotar "INFO  con permiso, pero con Python bloqueado: $(Desde-Otro-Equipo)"
    Remove-NetFirewallRule -Name prueba

    # La descarga, en una carpeta con espacios y tildes, marcada como venida de internet
    $descarga = "$env:USERPROFILE\Downloads\Interfaz1 ñandú (1)"
    New-Item -ItemType Directory -Force $descarga | Out-Null
    Copy-Item "$Repo\INSTALAR.bat", "$Repo\README.md", "$Repo\app" $descarga -Recurse
    Get-ChildItem $descarga -Recurse -File | ForEach-Object { Set-Content $_.FullName -Stream Zone.Identifier "[ZoneTransfer]`r`nZoneId=3" }

    $reloj = [Diagnostics.Stopwatch]::StartNew()
    $salida = Como-Persona "call `"$descarga\INSTALAR.bat`""
    Anotar ($salida -replace '(?m)^', '      | ')
    Revisar 'el instalador termina bien' ($codigo -eq 0 -and $salida -match 'Listo\.') "$([int]$reloj.Elapsed.TotalSeconds) s, código $codigo"
    Revisar 'no reclama por los paquetes ni por el permiso' ($salida -notmatch 'No se pudo|Sin ese permiso')

    $copias = Copias
    Revisar 'queda funcionando un vigilante y un servidor' ($copias.Count -eq 2) "$($copias.Count)"
    $dueños = @(Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue | ForEach-Object OwningProcess | Sort-Object -Unique)
    Revisar 'la versión anterior ya no ocupa el puerto' ($dueños.Count -eq 1 -and $copias.ProcessId -contains $dueños[0])
    Revisar 'ninguna ventana queda abierta' (-not ($copias | ForEach-Object { Get-Process -Id $_.ProcessId } | Where-Object { $_.MainWindowHandle -ne 0 }))
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($Inicio)
    Revisar 'se abrirá solo con Windows' ($lnk.TargetPath -like '*pythonw.exe' -and $lnk.Arguments -eq "`"$Destino\app\server.py`"") "$($lnk.TargetPath) $($lnk.Arguments)"
    Revisar 'ícono en el escritorio' ((New-Object -ComObject WScript.Shell).CreateShortcut($Escritorio).Arguments -like '*--panel')
    Revisar 'aparece en la lista de programas' ((Get-ItemProperty $Ficha).DisplayName -eq 'Control remoto')
    $bloqueos = @(Bloqueos | Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like '*pythonw.exe' })
    Revisar 'Python ya no está bloqueado' (-not $bloqueos)
    $desde = Desde-Otro-Equipo
    Revisar 'otro equipo de la red llega al control' ($desde -eq 'control-remoto') $desde
    $nuevas = @(Bloqueos | Where-Object { $antes -notcontains $_.Name })
    Revisar 'Windows no vuelve a preguntar por el cortafuegos' (-not $nuevas) (($nuevas | ForEach-Object Name) -join '; ')
    # ¿Y si la persona recién ahora cierra el aviso que dejó la versión anterior?
    Anotar (Como-Persona 'python tests\windows\test_control.py cerrar_aviso')
    Start-Sleep 2
    $nuevas = @(Bloqueos | Where-Object { $antes -notcontains $_.Name })
    Revisar 'cerrar un aviso viejo del cortafuegos no vuelve a bloquear' (-not $nuevas) (($nuevas | ForEach-Object Name) -join '; ')
    $desde = Desde-Otro-Equipo
    Revisar 'otro equipo sigue llegando' ($desde -eq 'control-remoto') $desde

    # Buscar la tele no puede despertar el aviso del cortafuegos: dejaría afuera al celular
    Anotar (Como-Persona 'python tests\windows\test_control.py tele')
    $nuevas = @(Bloqueos | Where-Object { $antes -notcontains $_.Name })
    $desde = Desde-Otro-Equipo
    Revisar 'después de buscar la tele, el celular sigue llegando' (-not $nuevas -and $desde -eq 'control-remoto') "$desde $(($nuevas | ForEach-Object Name) -join '; ')"
    Revisar 'el control de videos quedó instalado' (Test-Path "$Destino\lib\winrt\windows\media\control")
    Anotar ('INFO  registro: ' + ((Get-Content "$Destino\registro.log" -Encoding UTF8) -join ' / '))
    Terminar
}

# --- Volver a instalar conserva los celulares; desinstalar no deja nada -------------------------
$clave = (Get-Content "$Destino\config.json" -Raw | ConvertFrom-Json).key
Set-Content "$Destino\algo mio.txt" 'un archivo de la persona'
$reloj = [Diagnostics.Stopwatch]::StartNew()
$salida = Como-Persona "call `"$Repo\INSTALAR.bat`""
Revisar 'instalar de nuevo encima' ($codigo -eq 0) "$([int]$reloj.Elapsed.TotalSeconds) s, código $codigo"
if ($codigo) { Anotar $salida }
Revisar 'conserva los celulares vinculados' ((Get-Content "$Destino\config.json" -Raw | ConvertFrom-Json).key -eq $clave)
Revisar 'no pide permisos otra vez' ($salida -notmatch 'responde')

# Al prender el PC solo se abre el acceso directo de Inicio
Copias | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
Start-Sleep 1
Como-Persona "start `"`" `"$Inicio`"" | Out-Null
$responde = $false
foreach ($i in 1..40) { try { $responde = (Invoke-WebRequest http://127.0.0.1:8765/ping -UseBasicParsing -TimeoutSec 2).Content -match 'control-remoto'; if ($responde) { break } } catch { Start-Sleep -Milliseconds 250 } }
Revisar 'arranca solo con el acceso directo de Inicio' $responde

$quitar = (Get-ItemProperty $Ficha).UninstallString
$salida = Como-Persona $quitar
Revisar 'desinstala' ($codigo -eq 0 -and $salida -match 'se quitó') "código $codigo"
if ($codigo) { Anotar $salida }
$quedan = @(Get-ChildItem $Destino -Force | ForEach-Object Name)
Revisar 'deja solo los archivos de la persona' ("$quedan" -eq 'algo mio.txt') "$quedan"
Revisar 'quita accesos, ficha, permiso y procesos' (-not ((Test-Path $Inicio) -or (Test-Path $Escritorio) -or (Test-Path $Ficha) -or (Copias) -or
        (Get-NetFirewallRule -Name 'ControlRemoto*' -ErrorAction SilentlyContinue)))

# Una persona con tildes en su nombre, y su Python también
$perfil = 'C:\José Ñandú'
python -m venv "$perfil\python"
New-Item -ItemType Directory -Force "$perfil\perfil" | Out-Null
$salida = Como-Persona "set `"USERPROFILE=$perfil\perfil`"& set `"PATH=$perfil\python\Scripts;%PATH%`"& call `"$Repo\INSTALAR.bat`""
Revisar 'instala con tildes en la carpeta de la persona' ($codigo -eq 0 -and (Test-Path "$perfil\perfil\ControlRemoto\app\server.py")) "código $codigo"
if ($codigo) { Anotar $salida }
$accesos = @(Get-ChildItem "$perfil\perfil" -Recurse -Filter 'Control remoto.lnk' | ForEach-Object { (New-Object -ComObject WScript.Shell).CreateShortcut($_.FullName).TargetPath })
Revisar 'los accesos directos quedan bien escritos' ("$accesos" -eq "$perfil\python\Scripts\pythonw.exe $perfil\python\Scripts\pythonw.exe") "$accesos"
Terminar
