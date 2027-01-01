# Experimento temporal: quién contesta por el nombre del PC, y a qué forma de preguntar.
$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$ProgressPreference = 'SilentlyContinue'
$env:PYTHONUTF8 = '1'
function Anotar($texto) { Write-Host ('{0:HH:mm:ss} {1}' -f (Get-Date), $texto) }
$dir = "$env:RUNNER_TEMP\nombre"; New-Item -ItemType Directory -Force $dir | Out-Null
$python = (python -c 'import sys; print(sys.executable)')
$Imagen = 'mcr.microsoft.com/windows/nanoserver:ltsc2025'
Set-NetFirewallProfile -All -Enabled True -DefaultInboundAction Block

Set-Content "$dir\preguntar.py" -Encoding UTF8 @'
import socket, struct, sys, time
name, host = sys.argv[1].lower(), sys.argv[2]
GROUP = "224.0.0.251"
def question(n, qu, ident):
    return struct.pack(">6H", ident, 0, 1, 0, 0, 0) + bytes([len(n)]) + n.encode() + b"\5local\0" + struct.pack(">2H", 1, 0x8001 if qu else 1)
def ask(title, n, port5353, qu, to):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        if port5353:
            s.bind(("", 5353))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton("0.0.0.0"))
        q = question(n, qu, 0 if port5353 else 77)
        found = []
        for attempt in range(2):
            s.sendto(q, (to, 5353)); end = time.time() + 1.5
            while time.time() < end:
                s.settimeout(max(0.05, end - time.time()))
                try: data, who = s.recvfrom(4000)
                except OSError: break
                if data[2] & 0x80: found.append((who[0], who[1], [socket.inet_ntoa(data[i+10:i+14]) for i in range(12, len(data)-13) if data[i:i+2] == b"\0\1" and data[i+2] & 0x7f == 0 and data[i+3] == 1 and data[i+8:i+10] == b"\0\4"]))
            if found: break
        print(f"{title}: {found[:3] or 'NADA'}")
    except OSError as e: print(f"{title}: error {e}")
    finally: s.close()
ask("1 como Android (puerto cualquiera)", name, False, False, GROUP)
ask("2 puerto cualquiera, pide respuesta directa", name, False, True, GROUP)
ask("3 como iPhone (puerto 5353)", name, True, False, GROUP)
ask("4 puerto 5353, pide respuesta directa", name, True, True, GROUP)
ask("5 directo al PC, puerto cualquiera", name, False, False, host)
ask("6 como Android, a nuestro propio contestador", "prueba-propia", False, False, GROUP)
ask("7 como iPhone, a nuestro propio contestador", "prueba-propia", True, False, GROUP)
'@
Set-Content "$dir\contestar.py" -Encoding UTF8 @'
import socket, struct, sys, time
host = sys.argv[1]
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("", 5353))
s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + socket.inet_aton(host))
s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(host))
mine = b"\x0dprueba-propia\5local\0"
print("escuchando", flush=True)
while True:
    try: data, who = s.recvfrom(4000)
    except OSError as e: print("error", e, flush=True); continue
    print(f"{time.time():.2f} de {who}: {data[:60]!r}", flush=True)
    if data[2] & 0x80 or mine not in data.lower(): continue
    record = mine + struct.pack(">2HIH", 1, 0x8001, 120, 4) + socket.inet_aton(host)
    if who[1] == 5353: s.sendto(struct.pack(">6H", 0, 0x8400, 0, 1, 0, 0) + record, ("224.0.0.251", 5353))
    else: s.sendto(data[:2] + struct.pack(">5H", 0x8400, 1, 1, 0, 0) + mine + struct.pack(">2H", 1, 1) + mine + struct.pack(">2HIH", 1, 1, 10, 4) + socket.inet_aton(host), who)
'@
foreach ($i in 1..40) { Start-Service docker -ErrorAction SilentlyContinue; docker pull -q $Imagen 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 2 }
$ip = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias 'vEthernet (nat)').IPAddress
Anotar "PC $env:COMPUTERNAME, en la red del contenedor es $ip"
Get-NetConnectionProfile | ForEach-Object { Anotar "red: $($_.InterfaceAlias) = $($_.NetworkCategory)" }
Get-NetUDPEndpoint -LocalPort 5353 -ErrorAction SilentlyContinue | ForEach-Object { Anotar "escucha 5353: $($_.LocalAddress) $((Get-Process -Id $_.OwningProcess).Name) $((Get-CimInstance Win32_Service -Filter "ProcessId=$($_.OwningProcess)").Name -join ',')" }
foreach ($clave in 'HKLM:\SYSTEM\CurrentControlSet\Services\Dnscache\Parameters', 'HKLM:\SOFTWARE\Policies\Microsoft\Windows NT\DNSClient') { Anotar "${clave}: EnableMDNS=$((Get-ItemProperty $clave -ErrorAction SilentlyContinue).EnableMDNS) EnableMulticast=$((Get-ItemProperty $clave -ErrorAction SilentlyContinue).EnableMulticast)" }
function Preguntar($titulo) {
    Anotar "== $titulo"
    docker run --rm -v "$(Split-Path $python):C:\py" -v "${dir}:C:\prueba" $Imagen C:\py\python.exe -X utf8 C:\prueba\preguntar.py $env:COMPUTERNAME $ip 2>&1 | ForEach-Object { Anotar "$_" }
}
pktmon filter remove | Out-Null; pktmon filter add mdns -p 5353 | Out-Null
pktmon start --capture --pkt-size 0 --file-name "$dir\red.etl" | Out-Null
Preguntar 'solo Windows, cortafuegos puesto'
pktmon stop | Out-Null
pktmon etl2txt "$dir\red.etl" --out "$dir\red.txt" --brief 2>&1 | Out-Null
Get-Content "$dir\red.txt" -ErrorAction SilentlyContinue | Where-Object { $_ -match '5353' } | Select-Object -First 24 | ForEach-Object { Anotar "paquete: $($_.Trim())" }
New-NetFirewallRule -Name prueba-5353 -DisplayName prueba -Direction Inbound -Action Allow -Protocol UDP -LocalPort 5353 -RemoteAddress LocalSubnet -Profile Any | Out-Null
Preguntar 'solo Windows, con permiso para el puerto 5353'
$p = Start-Process $python -ArgumentList "-u `"$dir\contestar.py`" $ip" -RedirectStandardOutput "$dir\oido.txt" -RedirectStandardError "$dir\mal.txt" -WindowStyle Hidden -PassThru
Start-Sleep 2
Preguntar 'con nuestro contestador, y permiso para el puerto 5353'
Stop-Process -Id $p.Id -Force
Get-Content "$dir\oido.txt", "$dir\mal.txt" | Select-Object -First 20 | ForEach-Object { Anotar "contestador: $_" }
Set-NetFirewallProfile -All -Enabled False
Preguntar 'sin cortafuegos'
exit 0
