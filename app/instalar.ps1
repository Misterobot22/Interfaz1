# Instala el control remoto para este usuario, o lo quita con -Paso quitar.
# Se abre con INSTALAR.bat. Para quitarlo: Configuración > Aplicaciones > Control remoto.
# Los otros pasos los corre el propio instalador, con permiso de administrador.
param(
    [ValidateSet('instalar', 'quitar', 'dar-permisos', 'quitar-permisos')][string]$Paso = 'instalar',
    [string]$Persona = [Security.Principal.WindowsIdentity]::GetCurrent().Name,
    [string]$Destino = (Join-Path $env:USERPROFILE 'ControlRemoto'),
    [string]$SinVentana, [string]$CarpetaPython
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Nombre = 'Control remoto'
$Puerto = 8765
$Regla = "ControlRemoto-$Puerto"
$Tarea = "$Nombre ($(Split-Path $Persona -Leaf))"
$Programa = "$Destino\app\server.py"
$AccesoInicio = Join-Path ([Environment]::GetFolderPath('Startup', 'Create')) "$Nombre.lnk"
$AccesoEscritorio = Join-Path ([Environment]::GetFolderPath('Desktop', 'Create')) "$Nombre.lnk"
$Ficha = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ControlRemoto'

function Decir($texto) { Write-Host "  $texto" }

function Ejecutar([string]$exe, [string[]]$argumentos) {
    # Devuelve lo que escribió el programa, o nada si falló
    $ErrorActionPreference = 'Continue'
    try { $salida = & $exe @argumentos 2>$null } catch { return }
    if ($LASTEXITCODE -eq 0) { $salida }
}

# --- Python --------------------------------------------------------------------------
function Buscar-Python {
    # Se prueba de verdad, porque "python" puede ser un acceso falso que solo abre la tienda.
    # Las rutas vienen escapadas para que las tildes no se rompan en el camino.
    $codigo = 'import sys, ctypes; b = ctypes.create_unicode_buffer(999); ' +
        'ctypes.windll.kernel32.GetModuleFileNameW(None, b, 999); ' +
        "print(*[t.encode('unicode_escape').decode() for t in (sys.executable, b.value)], sep='\n'); " +
        'sys.exit(sys.version_info < (3, 9))'
    foreach ($orden in 'python', 'py -3') {
        $exe, $opciones = $orden -split ' '
        $rutas = @(Ejecutar $exe (@($opciones) + '-c', $codigo | Where-Object { $_ }) | ForEach-Object { [regex]::Unescape($_) })
        if ($rutas.Count -eq 2) {
            $sinVentana = Join-Path (Split-Path $rutas[0]) 'pythonw.exe'
            if (-not (Test-Path $sinVentana)) { $sinVentana = $rutas[0] }
            return @{ Exe = $rutas[0]; SinVentana = $sinVentana; Carpeta = Split-Path $rutas[1] }
        }
    }
}

function Detener-Copias {
    # Las de esta versión, y las de la anterior (server.py atendiendo en el mismo puerto)
    foreach ($vuelta in 1..8) {
        $escuchan = @(Get-NetTCPConnection -State Listen -LocalPort $Puerto -ErrorAction SilentlyContinue | ForEach-Object OwningProcess)
        $copias = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'py%'" | Where-Object {
            $_.CommandLine -like "*$Programa*" -or ($escuchan -contains $_.ProcessId -and $_.CommandLine -like '*server.py*')
        })
        if (-not $copias) { return }
        $copias | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Start-Sleep -Milliseconds 400
    }
}

# --- Cortafuegos ------------------------------------------------------------------------
function Buscar-Bloqueos($carpeta) {
    # Si alguna vez se cerró el aviso del cortafuegos sin aceptar, Windows dejó bloqueado a
    # Python, y un bloqueo le gana a cualquier permiso.
    if (-not $carpeta) { return }
    $reglas = Get-Item 'HKLM:\SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules'
    foreach ($id in $reglas.GetValueNames()) {
        $texto = [string]$reglas.GetValue($id)
        if ($texto -match '\|Action=Block\|' -and $texto -match '\|Dir=In\|' -and $texto -match '\|App=([^|]+)\|') {
            if ((Split-Path ([Environment]::ExpandEnvironmentVariables($Matches[1]))) -eq $carpeta) { $id }
        }
    }
}

function Falta-Cortafuegos($carpeta) {
    @(Get-NetFirewallRule -Name "$Regla*" -ErrorAction SilentlyContinue).Count -lt 3 -or [bool](Buscar-Bloqueos $carpeta)
}

function Abrir-Cortafuegos($carpeta) {
    Cerrar-Cortafuegos
    # Para el celular, para buscar la tele, y para que el celular encuentre al PC por su nombre
    foreach ($r in @('TCP', 'TCP', $Puerto), @('UDP', 'UDP', $Puerto), @('Nombre', 'UDP', 5353)) {
        New-NetFirewallRule -Name "$Regla-$($r[0])" -DisplayName $Nombre -Direction Inbound -Action Allow -Protocol $r[1] `
            -LocalPort $r[2] -RemoteAddress LocalSubnet -Profile Any -Description 'Solo desde la red de la casa.' | Out-Null
    }
    $bloqueos = @(Buscar-Bloqueos $carpeta)
    Get-NetFirewallRule -Direction Inbound -Action Block -ErrorAction SilentlyContinue |
        Where-Object { $bloqueos -contains $_.Name } | Remove-NetFirewallRule
}

function Cerrar-Cortafuegos {
    Get-NetFirewallRule -Name "$Regla*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
}

# --- Que se abra solo ---------------------------------------------------------------------
# Windows 11 retrasa a propósito lo que está en la carpeta Inicio, a veces varios minutos. Una
# tarea parte apenas se inicia la sesión, pero solo un administrador puede crear una así.
function Falta-Tarea($sinVentana) {
    $t = Get-ScheduledTask -TaskName $Tarea -ErrorAction SilentlyContinue
    -not $t -or "$($t.State)" -eq 'Disabled' -or $t.Actions[0].Execute -ne $sinVentana -or $t.Actions[0].Arguments -ne "`"$Programa`""
}

function Crear-Tarea($sinVentana) {
    $opciones = @{
        Action = New-ScheduledTaskAction -Execute $sinVentana -Argument "`"$Programa`"" -WorkingDirectory $Destino
        Trigger = New-ScheduledTaskTrigger -AtLogOn -User $Persona
        Principal = New-ScheduledTaskPrincipal -UserId $Persona -LogonType Interactive -RunLevel Limited
        Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 4 `
            -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
        Description = 'Abre el control remoto al iniciar sesión.'
    }
    Register-ScheduledTask $Tarea @opciones -Force | Out-Null
    Start-ScheduledTask $Tarea
}

# --- Permiso de administrador ---------------------------------------------------------------
function Como-Administrador([string]$accion, $python) {
    # Aquí Windows muestra su aviso de permisos. Puede responderlo otra persona, con otra cuenta:
    # por eso se le pasa todo lo que depende de quién está instalando.
    $datos = "-Persona `"$Persona`" -Destino `"$Destino`""
    if ($python) { $datos += " -SinVentana `"$($python.SinVentana)`" -CarpetaPython `"$($python.Carpeta)`"" }
    Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList (
        "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Paso $accion $datos")
}

# --- Instalar -----------------------------------------------------------------------------
function Poner-Carpeta($nueva, $nombre) {
    # Cambia la carpeta anterior por la recién preparada. Reintenta porque el antivirus puede
    # tener tomado un archivo por un instante.
    foreach ($intento in 1..10) {
        try {
            if (Test-Path "$Destino\$nombre") { Remove-Item "$Destino\$nombre" -Recurse -Force }
            Rename-Item $nueva $nombre
            return
        } catch {
            if ($intento -eq 10) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Copiar-Programa {
    New-Item -ItemType Directory -Force $Destino | Out-Null
    if ($PSScriptRoot -eq "$Destino\app") { return }
    if ((Test-Path "$Destino\app") -and -not (Test-Path "$Destino\app\instalar.ps1")) {
        throw "La carpeta $Destino\app ya existe y no es de este programa. Cámbiale el nombre y abre INSTALAR otra vez."
    }
    if (Test-Path "$Destino\app.nuevo") { Remove-Item "$Destino\app.nuevo" -Recurse -Force }
    Copy-Item $PSScriptRoot "$Destino\app.nuevo" -Recurse
    Poner-Carpeta "$Destino\app.nuevo" 'app'
}

function Descargar-Paquetes($python) {
    # Control directo del reproductor. Devuelve si quedó funcionando.
    $sirve = 'import sys; sys.path.insert(0, sys.argv[1]); import winrt.windows.media.control; print(1)'
    if (Ejecutar $python.Exe '-c', $sirve, "$Destino\lib") { return $true }
    if (Test-Path "$Destino\lib.nuevo") { Remove-Item "$Destino\lib.nuevo" -Recurse -Force }
    Ejecutar $python.Exe '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '--only-binary=:all:',
        '--target', "$Destino\lib.nuevo", '-r', "$Destino\app\requisitos.txt" | Out-Null
    if (-not (Ejecutar $python.Exe '-c', $sirve, "$Destino\lib.nuevo")) { return $false }
    Poner-Carpeta "$Destino\lib.nuevo" 'lib'
    return $true
}

function Crear-Acceso($ruta, $exe, $argumentos) {
    $acceso = (New-Object -ComObject WScript.Shell).CreateShortcut($ruta)
    $acceso.TargetPath = $exe
    $acceso.Arguments = $argumentos
    $acceso.WorkingDirectory = $Destino
    $acceso.IconLocation = "$Destino\app\static\icon.ico"
    $acceso.Description = 'Maneja este PC desde el celular'
    $acceso.WindowStyle = 1
    $acceso.Save()
}

function Responde {
    try {
        $web = New-Object Net.WebClient
        $web.Proxy = $null
        $web.DownloadString("http://127.0.0.1:$Puerto/ping") -match 'control-remoto'
    } catch { $false }
}

function Instalar {
    Decir "Buscando Python..."
    $python = Buscar-Python
    if (-not $python) {
        Start-Process 'https://www.python.org/downloads/'
        throw "No encontré Python 3.9 o más nuevo. Se abrió la página para descargarlo: instálalo y abre INSTALAR otra vez."
    }
    Decir "Copiando el programa..."
    Detener-Copias
    Copiar-Programa

    Decir "Preparando el control de videos (puede tardar un minuto)..."
    if (-not (Descargar-Paquetes $python)) {
        Decir "  No se pudo descargar una parte. Funciona igual, usando las teclas multimedia."
    }

    if ((Falta-Cortafuegos $python.Carpeta) -or (Falta-Tarea $python.SinVentana)) {
        Decir "Windows va a preguntar si permites cambios: responde Sí. Es para que el celular se conecte"
        Decir "y para que el control se abra apenas prendes el PC."
        try { Como-Administrador 'dar-permisos' $python } catch { }
        if (Falta-Cortafuegos $python.Carpeta) {
            Decir "  Sin ese permiso puede que el celular no se conecte. Para darlo, abre INSTALAR otra vez."
        } elseif (Falta-Tarea $python.SinVentana) {
            Decir "  Sin ese permiso, al prender el PC el control puede demorar unos minutos en abrirse."
        }
    }

    Decir "Dejándolo listo para que se abra solo con Windows..."
    # También en la carpeta Inicio, por si la tarea falla. Si ya está abierto, no se abre de nuevo.
    Crear-Acceso $AccesoInicio $python.SinVentana "`"$Programa`""
    Remove-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\StartupFolder' "$Nombre.lnk" -ErrorAction SilentlyContinue
    Crear-Acceso $AccesoEscritorio $python.SinVentana "`"$Programa`" --panel"
    New-Item $Ficha -Force | Out-Null
    @{
        DisplayName = $Nombre; DisplayIcon = "$Destino\app\static\icon.ico"; InstallLocation = $Destino
        UninstallString = "powershell -NoProfile -ExecutionPolicy Bypass -File `"$Destino\app\instalar.ps1`" -Paso quitar"
    }.GetEnumerator() | ForEach-Object { Set-ItemProperty $Ficha $_.Key $_.Value }
    foreach ($n in 'NoModify', 'NoRepair') { Set-ItemProperty $Ficha $n 1 -Type DWord }

    Start-Process $python.SinVentana -ArgumentList "`"$Programa`" --panel" -WorkingDirectory $Destino
    foreach ($i in 1..60) { if (Responde) { break }; Start-Sleep -Milliseconds 500 }
    if (-not (Responde)) {
        $registro = Get-Content "$Destino\registro.log", "$Destino\vigilante.log" -Tail 12 -Encoding UTF8 -ErrorAction SilentlyContinue
        throw "Quedó instalado pero no arrancó. Manda una foto de esto:`n`n$($registro -join "`n")"
    }
    Write-Host
    Write-Host "  Listo." -ForegroundColor Green
    Decir "Se abrió una página con un código: escanéalo con la cámara del celular."
    Decir "Desde ahora funciona solo cada vez que prendes el PC, sin ventanas."
}

function Quitar {
    Set-Location $env:SystemRoot  # Windows no borra una carpeta en la que alguien está parado
    Detener-Copias
    if ((Get-NetFirewallRule -Name "$Regla*" -ErrorAction SilentlyContinue) -or (Get-ScheduledTask $Tarea -ErrorAction SilentlyContinue)) {
        try { Como-Administrador 'quitar-permisos' } catch { }
    }
    foreach ($ruta in $AccesoInicio, $AccesoEscritorio, $Ficha) { if (Test-Path $ruta) { Remove-Item $ruta -Recurse -Force } }
    # Solo lo que puso este programa, por si en la carpeta hay algo más
    foreach ($cosa in 'app', 'app.nuevo', 'lib', 'lib.nuevo', 'config.json', 'config.tmp', 'registro.log*', 'vigilante.log*') {
        Remove-Item "$Destino\$cosa" -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ((Test-Path $Destino) -and -not (Get-ChildItem $Destino -Force)) { Remove-Item $Destino }
    Decir "El control remoto se quitó de este PC."
}

switch ($Paso) {  # estos dos corren ocultos, con permiso de administrador
    'dar-permisos' { Abrir-Cortafuegos $CarpetaPython; Crear-Tarea $SinVentana; exit }
    'quitar-permisos' { Cerrar-Cortafuegos; Unregister-ScheduledTask $Tarea -Confirm:$false; exit }
}
Write-Host "`n  CONTROL REMOTO`n" -ForegroundColor Cyan
try {
    if ($Paso -eq 'quitar') { Quitar } else { Instalar }
    Write-Host
    Decir "Esta ventana se cierra sola."
    Start-Sleep 10
} catch {
    Write-Host "`n  $($_.Exception.Message)`n" -ForegroundColor Yellow
    if (-not [Console]::IsInputRedirected) { Read-Host '  Presiona Enter para cerrar' }
    exit 1
}
