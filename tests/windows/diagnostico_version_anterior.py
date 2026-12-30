"""Diagnóstico temporal: qué le llega al navegador con la versión anterior del control."""
import asyncio
import ctypes
import http.client
import json
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
import time
import traceback
import winreg
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(__file__))
from reproductor import Reproductor

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
R = {}
u32 = ctypes.WinDLL("user32", use_last_error=True)


def nota(titulo, dato):
    texto = json.dumps(dato, ensure_ascii=False)
    print(f"== {titulo}: {texto}", flush=True)
    texto = texto.replace("%", "%25").replace("\n", "%0A").replace("\r", "")
    print(f"::notice title={titulo}::{texto[:50000]}", flush=True)


class Viejo:
    """Cliente de la API anterior (lo que hacía la página del celular)."""

    def __init__(self, puerto=8765):
        self.c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
        r = self.post("login", {"pin": "123456"}, raw=True)
        self.cookie = r.getheader("Set-Cookie").split(";")[0]

    def post(self, ruta, cuerpo, raw=False):
        h = {"Content-Type": "application/json"}
        if hasattr(self, "cookie"):
            h["Cookie"] = self.cookie
        self.c.request("POST", "/api/" + ruta, json.dumps(cuerpo), h)
        r = self.c.getresponse()
        datos = r.read()
        return r if raw else (r.status, datos.decode())


def frente():
    h = u32.GetForegroundWindow()
    b = ctypes.create_unicode_buffer(200)
    u32.GetWindowTextW(h, b, 200)
    return b.value


# SendInput "de verdad" para comparar
class MI(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mi", MI)]


def mover_real(dx, dy):
    i = INPUT(0, MI(dx, dy, 0, 1, 0, 0))
    return u32.SendInput(1, ctypes.byref(i), ctypes.sizeof(i))


def probar(rep, api, etapa):
    out = {"ventana": frente()}
    m = rep.marca()
    for _ in range(5):
        api.post("mouse", {"dx": 12, "dy": 6}); time.sleep(0.05)
    time.sleep(0.6)
    out["mouse_actual(SetCursorPos)"] = len(rep.desde(m, "mousemove"))
    time.sleep(1.2)  # el cursor queda oculto, como en un reproductor
    m = rep.marca()
    for _ in range(5):
        api.post("mouse", {"dx": -12, "dy": -6}); time.sleep(0.05)
    time.sleep(0.6)
    out["mouse_actual_tras_ocultarse"] = len(rep.desde(m, "mousemove"))
    m = rep.marca()
    for _ in range(5):
        mover_real(12, 6); time.sleep(0.05)
    time.sleep(0.6)
    out["mouse_SendInput"] = len(rep.desde(m, "mousemove"))
    for nombre, ruta, cuerpo, tipo in [
        ("clic", "click", {"button": "left"}, "mousedown"),
        ("scroll", "scroll", {"dy": -2}, "wheel"),
        ("flecha_derecha", "key", {"key": "right"}, "keydown"),
        ("letra_j", "key", {"key": "j"}, "keydown"),
        ("espacio", "key", {"key": "space"}, "keydown"),
    ]:
        m = rep.marca()
        r = api.post(ruta, cuerpo)
        ev = rep.esperar(tipo, m, 2)
        out[nombre] = bool(ev) if r[0] == 200 else r
    for i in range(2):
        m = rep.marca()
        api.post("key", {"key": "play_pause"})
        time.sleep(1.5)
        out[f"play_pause_{i}"] = [e["t"] for e in rep.desde(m) if e["t"] in ("play", "pause")]
    R[etapa] = out
    nota(etapa, out)


async def sesiones():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
    man = await M.request_async()
    res = []
    for s in man.get_sessions():
        p = await s.try_get_media_properties_async()
        t = s.get_timeline_properties()
        i = s.get_playback_info()
        res.append({"app": s.source_app_user_model_id, "titulo": p.title, "artista": p.artist,
                    "estado": int(i.playback_status), "pos": t.position.total_seconds(),
                    "fin": t.end_time.total_seconds(),
                    "seek": i.controls.is_playback_position_enabled,
                    "toggle": i.controls.is_play_pause_toggle_enabled})
    return res


async def orden_directa(que, arg=None):
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as M
    s = (await M.request_async()).get_current_session()
    if s is None:
        return "sin sesion"
    return bool(await (getattr(s, que)(arg) if arg is not None else getattr(s, que)()))


def seccion(nombre, fn):
    try:
        fn()
    except Exception:
        nota(nombre + " ERROR", traceback.format_exc()[-1500:])


def entorno():
    def reg(clave, valor):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, clave) as k:
                return winreg.QueryValueEx(k, valor)[0]
        except OSError as e:
            return repr(e)
    nota("entorno", {
        "win": platform.platform(), "py": sys.version, "pantalla": [u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)],
        "frente": frente(), "UAC": reg(r"SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System", "EnableLUA"),
        "admin": bool(ctypes.windll.shell32.IsUserAnAdmin()), "host": socket.gethostname(),
        "ips": socket.gethostbyname_ex(socket.gethostname())[2],
        "firewall": subprocess.run("netsh advfirewall show allprofiles state", capture_output=True, text=True).stdout[-300:]})


def navegador(nombre):
    rep = Reproductor(9001 if nombre == "edge" else 9002)
    srv = subprocess.Popen([sys.executable, "server.py", "--pin", "123456"], cwd=REPO,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        time.sleep(3)
        nota(nombre + " listo", rep.abrir(nombre))
        time.sleep(3)
        u32.SetCursorPos(300, 350)
        api = Viejo()
        api.post("click", {"button": "left"}); time.sleep(0.5)
        probar(rep, api, f"{nombre} ventana normal")
        m = rep.marca()
        api.post("key", {"key": "f"})
        nota(nombre + " pantalla completa", rep.esperar("fullscreen", m, 4))
        time.sleep(1.5)
        probar(rep, api, f"{nombre} PANTALLA COMPLETA")
        try:
            nota(nombre + " SMTC sesiones", asyncio.run(sesiones()))
            for que, arg in [("try_toggle_play_pause_async", None), ("try_toggle_play_pause_async", None),
                             ("try_change_playback_position_async", 60 * 10_000_000)]:
                m = rep.marca()
                ok = asyncio.run(orden_directa(que, arg))
                time.sleep(1.2)
                nota(f"{nombre} SMTC {que}", {"ok": ok, "eventos": [(e["t"], e.get("ct")) for e in rep.desde(m) if e["t"] in ("play", "pause", "seeked")]})
        except Exception:
            nota(nombre + " SMTC ERROR", traceback.format_exc()[-1500:])
    finally:
        rep.cerrar()
        srv.kill()
        time.sleep(1)


def doble_servidor():
    ps = [subprocess.Popen([sys.executable, "server.py", "--pin", p], cwd=REPO, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT) for p in ("111111", "222222")]
    time.sleep(4)
    nota("dos copias en el mismo puerto", {"siguen_vivas": [p.poll() is None for p in ps]})
    for p in ps:
        p.kill()
    time.sleep(1)


def oculto():
    copia = r"C:\prueba_oculto"
    shutil.copytree(REPO, copia, ignore=shutil.ignore_patterns(".git"), dirs_exist_ok=True)
    t = time.time()
    r = subprocess.run(["wscript.exe", "//B", "iniciar_oculto.vbs"], cwd=copia, capture_output=True, text=True, timeout=120)
    ok = None
    for _ in range(40):
        try:
            c = http.client.HTTPConnection("127.0.0.1", 8765, timeout=2); c.request("GET", "/"); ok = c.getresponse().status; break
        except OSError:
            time.sleep(0.5)
    info = {"codigo": r.returncode, "err": r.stderr[-300:], "web": ok, "seg": round(time.time() - t, 1)}
    for f in ("control_remoto.log", "acceso.txt"):
        p = os.path.join(copia, f)
        info[f] = open(p, encoding="utf-8", errors="replace").read()[-600:] if os.path.exists(p) else None
    nota("arranque oculto (.vbs)", info)
    subprocess.run(["taskkill", "/IM", "pythonw.exe", "/F"], capture_output=True)


def mdns():
    nombre = socket.gethostname()
    q = struct.pack(">6H", 0, 0, 1, 0, 0, 0)
    for parte in (nombre + ".local").split("."):
        b = parte.encode(); q += bytes([len(b)]) + b
    q += b"\0" + struct.pack(">HH", 1, 0x8001)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    s.sendto(q, ("224.0.0.251", 5353))
    res = []
    try:
        while True:
            d, a = s.recvfrom(2000); res.append([a[0], len(d), struct.unpack(">6H", d[:12])])
    except OSError as e:
        res.append(repr(e))
    try:
        res.append(["getaddrinfo", sorted({x[4][0] for x in socket.getaddrinfo(nombre + ".local", 80)})])
    except OSError as e:
        res.append(["getaddrinfo", repr(e)])
    nota("nombre fijo " + nombre + ".local", res)


seccion("entorno", entorno)
seccion("edge", lambda: navegador("edge"))
seccion("chrome", lambda: navegador("chrome"))
seccion("doble", doble_servidor)
seccion("oculto", oculto)
seccion("mdns", mdns)
