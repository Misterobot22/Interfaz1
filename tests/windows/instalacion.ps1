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
$informe = New-Object Collections.Generic.List[string]
$script:fallas = 0

function Anotar($texto) { $informe.Add($texto); Write-Host $texto }
function Revisar($que, $bien, $detalle = '') {
    if (-not $bien) { $script:fallas++ }
    Anotar ("{0} {1}{2}" -f $(if ($bien) { 'OK   ' } else { 'FALLA' }), $que, $(if ("$detalle") { " ($detalle)" }))
}
function Terminar($titulo) {
    $texto = ($informe -join "`n").Replace('%', '%25').Replace("`r", '').Replace("`n", '%0A')
    Write-Host "::$(if ($script:fallas) { 'error' } else { 'notice' }) title=$titulo::$texto"
    exit [int][bool]$script:fallas
}
function Como-Persona($orden, $minutos = 5) {
    $salida = & powershell -NoProfile -ExecutionPolicy Bypass -File "$Aqui\como_usuario.ps1" -Orden $orden -Minutos $minutos
    $script:codigo = $LASTEXITCODE
    $salida -join "`n"
}
function Copias { @(Get-CimInstance Win32_Process -Filter "Name LIKE 'py%'" | Where-Object { $_.CommandLine -like "*$Destino\app\server.py*" }) }
function Desde-Otro-Equipo {
    # Un contenedor tiene su propia dirección: para el cortafuegos es otro aparato de la red
    $ip = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'vEthernet (nat)').IPAddress
    $r = docker run --rm $Imagen curl.exe -s -m 6 "http://${ip}:8765/ping" 2>$null
    if ("$r" -match 'control-remoto|version-anterior') { $Matches[0] } else { 'no llega' }
}

if ($Parte -eq 'instalar') {
    docker pull -q $Imagen | Out-Null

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

    $antes = @(Get-NetFirewallRule -Direction Inbound -Action Block | ForEach-Object Name)
    Como-Persona "start `"`" /d `"$viejo`" `"$pythonw`" server.py" | Out-Null
    Start-Sleep 6
    $creadas = @(Get-NetFirewallRule -Direction Inbound -Action Block | Where-Object { $antes -notcontains $_.Name })
    Anotar "INFO  al escuchar sin permiso, Windows creó $($creadas.Count) bloqueos: $(($creadas | ForEach-Object Name) -join '; ')"
    Anotar "INFO  avisos en pantalla: $((Get-Process rundll32 -ErrorAction SilentlyContinue | ForEach-Object MainWindowTitle) -join '; ')"
    Get-Process rundll32 -ErrorAction SilentlyContinue | Stop-Process -Force
    if (-not $creadas) {  # lo que queda al cerrar ese aviso sin aceptar
        foreach ($p in 'TCP', 'UDP') {
            New-NetFirewallRule -Name "$p Query User{$([guid]::NewGuid())}$pythonw" -DisplayName 'pythonw.exe' -Direction Inbound `
                -Action Block -Protocol $p -Program $pythonw -Profile Any | Out-Null
        }
    }
    Anotar "INFO  versión anterior, desde otro equipo, con Python bloqueado: $(Desde-Otro-Equipo)"
    New-NetFirewallRule -Name prueba -DisplayName prueba -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8765 | Out-Null
    Anotar "INFO  ídem, agregando un permiso sin quitar el bloqueo: $(Desde-Otro-Equipo)"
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
    $dueños = @(Get-NetTCPConnection -State Listen -LocalPort 8765 | ForEach-Object OwningProcess | Sort-Object -Unique)
    Revisar 'la versión anterior ya no ocupa el puerto' ($dueños.Count -eq 1 -and $copias.ProcessId -contains $dueños[0])
    Revisar 'ninguna ventana queda abierta' (-not ($copias | ForEach-Object { Get-Process -Id $_.ProcessId } | Where-Object { $_.MainWindowHandle -ne 0 }))
    $lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($Inicio)
    Revisar 'se abrirá solo con Windows' ($lnk.TargetPath -like '*pythonw.exe' -and $lnk.Arguments -eq "`"$Destino\app\server.py`"") "$($lnk.TargetPath) $($lnk.Arguments)"
    Revisar 'ícono en el escritorio' ((New-Object -ComObject WScript.Shell).CreateShortcut($Escritorio).Arguments -like '*--panel')
    Revisar 'aparece en la lista de programas' ((Get-ItemProperty $Ficha).DisplayName -eq 'Control remoto')
    $bloqueos = @(Get-NetFirewallRule -Direction Inbound -Action Block | Get-NetFirewallApplicationFilter | Where-Object { $_.Program -like '*pythonw.exe' })
    Revisar 'Python ya no está bloqueado' (-not $bloqueos)
    $desde = Desde-Otro-Equipo
    Revisar 'otro equipo de la red llega al control' ($desde -eq 'control-remoto') $desde
    $nuevas = @(Get-NetFirewallRule -Direction Inbound -Action Block | Where-Object { $antes -notcontains $_.Name })
    Revisar 'Windows no vuelve a preguntar por el cortafuegos' (-not $nuevas) (($nuevas | ForEach-Object Name) -join '; ')
    Revisar 'el control de videos quedó instalado' (Test-Path "$Destino\lib\winrt\windows\media\control")
    Anotar ('INFO  registro: ' + ((Get-Content "$Destino\registro.log" -Encoding UTF8) -join ' / '))
    Terminar 'Instalación'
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
        (Get-NetFirewallRule -Name 'ControlRemoto-8765' -ErrorAction SilentlyContinue)))

# Una persona con tildes en su nombre, y su Python también
$perfil = 'C:\José Ñandú'
python -m venv "$perfil\python"
New-Item -ItemType Directory -Force "$perfil\perfil" | Out-Null
$salida = Como-Persona "set `"USERPROFILE=$perfil\perfil`"& set `"PATH=$perfil\python\Scripts;%PATH%`"& call `"$Repo\INSTALAR.bat`""
Revisar 'instala con tildes en la carpeta de la persona' ($codigo -eq 0 -and (Test-Path "$perfil\perfil\ControlRemoto\app\server.py")) "código $codigo"
if ($codigo) { Anotar $salida }
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($Inicio)
Revisar 'los accesos directos quedan bien escritos' ($lnk.TargetPath -eq "$perfil\python\Scripts\pythonw.exe") $lnk.TargetPath
Terminar 'Reinstalar y desinstalar'
