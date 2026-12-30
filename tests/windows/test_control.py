"""Prueba el control ya instalado en un Windows de verdad, manejando Edge y Chrome con un video.

Se corre sin permisos de administrador, igual que el programa (ver como_usuario.ps1):
    python tests/windows/test_control.py [navegadores|ventanas|estabilidad|tele|bloqueo]
"""
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from reproductor import Reproductor  # noqa: E402
from test_servidor import Celular  # noqa: E402

DATA = Path.home() / "ControlRemoto"
user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
kernel32.OpenProcess.restype = user32.GetForegroundWindow.restype = ctypes.c_void_p
fallas = []


def anotar(texto):
    print(texto, flush=True)


def revisar(que, bien, detalle=""):
    if not bien:
        fallas.append(que)
    anotar(f"{'OK   ' if bien else 'FALLA'} {que}" + (f" ({detalle})" if detalle else ""))
    return bien


class Control(Celular):
    """El celular, conectado al programa instalado."""

    def __init__(self):
        config = json.loads((DATA / "config.json").read_text(encoding="utf-8"))
        super().__init__(config["port"], page=os.urandom(4).hex())
        self.enter(config["key"]).get("ok")
        threading.Thread(target=self._latir, daemon=True).start()

    def _latir(self):
        while not self.ws.closed:
            try:
                self.send(t="ping")
            except OSError:
                return
            time.sleep(2)

    def ver(self, cumple=lambda s: True, segundos=4):
        """Espera a que el estado que muestra el celular cumpla algo. Devuelve el último."""
        self.ws.alive()  # descarta lo que llegó antes
        fin, estado = time.time() + segundos, None
        while time.time() < fin:
            try:
                estado = self.get("state", 2)
            except OSError:
                continue
            if cumple(estado):
                return estado
        return None

    def mover(self, x, y, veces=8):
        for _ in range(veces):
            self.send(t="m", x=x, y=y)
            time.sleep(0.012)


def ventana(cual):
    """(ventana, título, programa)"""
    titulo, pid, ruta, largo = ctypes.create_unicode_buffer(200), wintypes.DWORD(), ctypes.create_unicode_buffer(400), wintypes.DWORD(400)
    user32.GetWindowTextW(wintypes.HWND(cual), titulo, 200)
    user32.GetWindowThreadProcessId(wintypes.HWND(cual), ctypes.byref(pid))
    proceso = kernel32.OpenProcess(0x1000, False, pid)
    kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(proceso), 0, ruta, ctypes.byref(largo))
    kernel32.CloseHandle(wintypes.HANDLE(proceso))
    return cual, titulo.value, ruta.value.rsplit("\\", 1)[-1].lower()


def frente():
    return ventana(user32.GetForegroundWindow())


def a_la_vista():
    lista = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def anotar_una(cual, _):
        if user32.IsWindowVisible(wintypes.HWND(cual)) and ventana(cual)[1]:
            marco = wintypes.RECT()
            user32.GetWindowRect(wintypes.HWND(cual), ctypes.byref(marco))
            lista.append(ventana(cual) + ((marco.left, marco.top, marco.right, marco.bottom),))
        return True
    user32.EnumWindows(anotar_una, 0)
    return lista


def mirar():
    for cual in a_la_vista():
        anotar(f"      {cual[1:]}{'   <- adelante' if cual[0] == frente()[0] else ''}")


def cerrar_aviso():
    """Como la persona que por fin cierra un aviso del cortafuegos que tenía pendiente."""
    aviso = next((v for v in a_la_vista() if v[1].startswith("Windows Security")), None)
    if aviso:
        for _ in range(3):  # con ALT apretado Windows deja traer una ventana adelante
            user32.keybd_event(0x12, 0, 0, 0)
            user32.SetForegroundWindow(wintypes.HWND(aviso[0]))
            user32.keybd_event(0x12, 0, 2, 0)
            time.sleep(1)
            if frente()[0] == aviso[0]:
                user32.keybd_event(0x1B, 0, 0, 0)
                user32.keybd_event(0x1B, 0, 2, 0)
            time.sleep(1)
        quedan = [v for v in a_la_vista() if v[0] == aviso[0]]
        anotar(f"INFO  aviso pendiente {aviso[1:]}: {'sigue ahí' if quedan else 'cerrado'}")


def esperar(cumple, segundos=5):
    inicio = time.time()
    while time.time() - inicio < segundos:
        if cumple():
            return round(time.time() - inicio, 2) or 0.01
        time.sleep(0.05)
    return None


def ventana_admin(abrir):
    """Abre o cierra un programa con permisos de administrador (la tarea la deja lista quien corre esto)."""
    subprocess.run(["schtasks", "/run" if abrir else "/end", "/tn", "ventana-admin"], check=True, capture_output=True)


# --- Un video en el navegador --------------------------------------------------------------
def probar_video(celu, video, donde):
    demoras = []

    def orden(que, accion, tipo, cumple=lambda e: True):
        marca, inicio = video.marca(), time.time()
        accion()
        evento = video.esperar(tipo, marca, 3, cumple)
        if evento:
            demoras.append(evento["ts"] - inicio)
        return revisar(f"{donde}: {que}", evento, "" if evento else f"llegó {video.desde(marca)[-4:]}; adelante: {frente()[1:]}")

    orden("mover el mouse", lambda: celu.mover(5, 3), "mousemove")
    time.sleep(1.2)  # el cursor se esconde, como en un reproductor
    orden("mover el mouse escondido", lambda: celu.mover(-5, -3), "mousemove")
    orden("clic", lambda: celu.do("button"), "mouseup", lambda e: e["b"] == 0)
    orden("bajar la página", lambda: celu.send(t="m", sy=-240), "wheel", lambda e: e["dy"] > 0)
    orden("flecha", lambda: celu.do("key", key="right"), "keydown", lambda e: e["k"] == "ArrowRight")
    orden("letra", lambda: celu.do("key", key="c"), "keydown", lambda e: e["k"] == "c")
    orden("pausa", lambda: celu.do("media", action="toggle"), "pause")
    revisar(f"{donde}: el celular ve la pausa", celu.ver(lambda s: s["media"] and not s["media"]["playing"]))
    orden("seguir", lambda: celu.do("media", action="toggle"), "play")
    orden("ir al minuto 1", lambda: celu.do("media", action="seek", value=60), "seeked", lambda e: abs(e["ct"] - 60) < 2)
    time.sleep(1.5)
    orden("adelantar 10 s", lambda: celu.do("media", action="jump", value=10), "seeked", lambda e: 69 < e["ct"] < 75)
    time.sleep(1.5)
    orden("retroceder 10 s", lambda: celu.do("media", action="jump", value=-10), "seeked", lambda e: 59 < e["ct"] < 68)
    estado = celu.ver(lambda s: s["media"] and s["media"]["playing"] and 59 < s["media"]["pos"] < 72)
    media = (estado or celu.ver() or {}).get("media") or {}
    revisar(f"{donde}: el celular muestra qué se ve", estado and media["title"] == "Capitulo de prueba"
            and media["artist"] == "Serie de prueba" and 175 < media["dur"] < 185, media)
    revisar(f"{donde}: no avisa de bloqueos", estado and not estado["blocked"], (estado or {}).get("blocked"))
    if demoras:
        demoras.sort()
        anotar(f"INFO  {donde}: de la orden al navegador, mediana {demoras[len(demoras) // 2] * 1000:.0f} ms, "
               f"máxima {demoras[-1] * 1000:.0f} ms")


def navegadores():
    for nombre, puerto in (("edge", 9001), ("chrome", 9002)):
        video = Reproductor(puerto)
        try:
            if not revisar(f"{nombre}: abre el video", video.abrir(nombre)):
                continue
            time.sleep(3)
            celu = Control()
            user32.SetCursorPos(320, 330)
            celu.do("button")
            time.sleep(0.5)
            probar_video(celu, video, f"{nombre} en ventana")

            marca, texto = video.marca(), "ñandú ¿qué? 😀 100%"
            celu.do("key", key="i")
            video.esperar("caja", marca)
            celu.do("type", text=texto)
            escrito = video.esperar("texto", marca, 3, lambda e: e["v"] == texto)
            revisar(f"{nombre}: escribir con tildes y emoji", escrito, "" if escrito else video.desde(marca, "texto")[-1:])
            celu.do("key", key="esc")

            marca = video.marca()
            celu.do("key", key="f")
            revisar(f"{nombre}: entrar a pantalla completa", video.esperar("fullscreen", marca, 4, lambda e: e["on"]))
            time.sleep(1.5)
            probar_video(celu, video, f"{nombre} EN PANTALLA COMPLETA")
            marca = video.marca()
            celu.do("key", key="esc")
            revisar(f"{nombre}: salir de pantalla completa", video.esperar("fullscreen", marca, 4, lambda e: not e["on"]))

            revisar(f"{nombre}: se abre un anuncio en otra pestaña", video.otra_pestaña())
            time.sleep(1.5)
            marca = video.marca()
            celu.do("key", key="ctrl+w")
            revisar(f"{nombre}: cerrar el anuncio", video.esperar("cerrada", marca, 4))
            celu.ws.close()
        finally:
            video.cerrar()
            time.sleep(1)


def experimento(celu, navegador):  # TEMPORAL
    def cursor():
        p = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(p))
        return p.x, p.y
    bandeja = wintypes.HWND(user32.FindWindowW("Shell_TrayWnd", None))
    nav = wintypes.HWND(navegador)
    formas = {
        "alt+tab por teclas": lambda: [user32.keybd_event(k, 0, f, 0) for k, f in ((0x12, 0), (9, 0), (9, 2), (0x12, 2))],
        "SetForegroundWindow": lambda: user32.SetForegroundWindow(nav),
        "SwitchToThisWindow": lambda: user32.SwitchToThisWindow(nav, True),
        "bandeja 407": lambda: user32.PostMessageW(bandeja, 0x111, wintypes.WPARAM(407), wintypes.LPARAM(0)),
        "bandeja 419": lambda: user32.PostMessageW(bandeja, 0x111, wintypes.WPARAM(419), wintypes.LPARAM(0)),
        "bandeja 415": lambda: user32.PostMessageW(bandeja, 0x111, wintypes.WPARAM(415), wintypes.LPARAM(0)),
        "minimizarla": lambda: user32.ShowWindowAsync(wintypes.HWND(frente()[0]), 6),
        "MinimizeAll": lambda: subprocess.run(["powershell", "-NoProfile", "-c", "(New-Object -ComObject Shell.Application).MinimizeAll()"]),
        "ToggleDesktop": lambda: subprocess.run(["powershell", "-NoProfile", "-c", "(New-Object -ComObject Shell.Application).ToggleDesktop()"]),
    }
    for nombre, forma in formas.items():
        ventana_admin(True)
        if not esperar(lambda: frente()[1] == "Ventana de administrador", 10):
            anotar(f"INFO  {nombre}: la ventana de administrador no quedó adelante {frente()[1:]}")
        admin = frente()[0]
        time.sleep(0.5)
        antes = cursor()
        user32.mouse_event(1, 7, 7, 0, 0)
        time.sleep(0.1)
        mueve = cursor() != antes
        r = forma()
        salio = esperar(lambda: frente()[0] != admin, 3)
        anotar(f"INFO  {nombre}: mouse se mueve {mueve}; {'sale en ' + str(salio) + ' s' if salio else 'no sale'} -> {frente()[1:]} ({r if isinstance(r, int) else ''})")
        user32.keybd_event(0x12, 0, 0, 0)
        user32.SetForegroundWindow(nav)
        user32.keybd_event(0x12, 0, 2, 0)
        anotar(f"        después, traer el navegador: {bool(esperar(lambda: frente()[0] == navegador, 2))} {frente()[1:]}")
        ventana_admin(False)
        time.sleep(0.7)


# --- Otras ventanas --------------------------------------------------------------------------
def ventanas():
    video, otro = Reproductor(9003), Reproductor(9004)
    try:
        video.abrir("chrome")
        time.sleep(3)
        celu = Control()
        user32.SetCursorPos(320, 330)
        celu.do("button")
        time.sleep(0.5)
        chrome = frente()

        volumen = celu.ver()["volume"]
        anotar(f"INFO  volumen que ve el celular: {volumen}")
        if volumen:
            for nivel in (37, 0, 100, 62):
                celu.do("volume", level=nivel)
                revisar(f"volumen al {nivel}", celu.ver(lambda s: s["volume"]["level"] == nivel), celu.ver()["volume"])
            celu.do("volume", delta=-4)
            revisar("volumen: bajar 4", celu.ver(lambda s: s["volume"]["level"] == 58), celu.ver()["volume"])
            celu.do("volume", mute=True)
            revisar("silenciar", celu.ver(lambda s: s["volume"]["mute"]))
            celu.do("volume", delta=4)
            revisar("subir el volumen quita el silencio", celu.ver(lambda s: s["volume"] == {"level": 62, "mute": False}), celu.ver()["volume"])

        normal = subprocess.Popen([sys.executable, str(HERE / "ventana.py"), "Ventana normal"])
        revisar("otra ventana se pone adelante", esperar(lambda: frente()[1] == "Ventana normal", 10), frente()[1:])
        time.sleep(1)
        celu.do("key", key="alt+tab")
        revisar("«Otra ventana» vuelve al navegador", esperar(lambda: frente()[0] == chrome[0]), frente()[1:])
        normal.kill()

        celu.do("key", key="f")
        time.sleep(2)
        celu.do("open", what="http://127.0.0.1:9004/")
        abierto = otro.esperar("listo", 0, 30)
        revisar("abrir un sitio desde el celular", abierto)
        revisar("el sitio queda adelante del video en pantalla completa",
                esperar(lambda: frente()[0] != chrome[0] and "Video de prueba" in frente()[1], 8), frente()[1:])
        sitio = frente()
        celu.do("key", key="alt+tab")
        revisar("«Otra ventana» vuelve al video", esperar(lambda: frente()[0] == chrome[0]), frente()[1:])

        experimento(celu, chrome[0])  # TEMPORAL

        for que, accion, sale in (
                ("«Otra ventana» saca de ella y vuelve al video", lambda: celu.do("key", key="alt+tab"), lambda: frente()[0] == chrome[0]),
                ("«Ver el escritorio» saca de ella", lambda: celu.do("key", key="win+d"), lambda: frente()[2] == "explorer.exe"),
                ("abrir un sitio también", lambda: celu.do("open", what="http://127.0.0.1:9004/"), lambda: frente()[2] == sitio[2])):
            ventana_admin(True)
            esperar(lambda: frente()[1] == "Ventana de administrador", 10)
            revisar("avisa si adelante hay una ventana de administrador", celu.ver(lambda s: s["blocked"] == "admin", 6), frente()[1:])
            marca = video.marca()
            celu.do("media", action="toggle")
            revisar("la pausa funciona igual", video.esperar("pause", marca, 3) or video.esperar("play", marca, 1))
            accion()
            revisar(que, esperar(sale, 4), frente()[1:])
            revisar("el aviso se va", celu.ver(lambda s: not s["blocked"], 4))
            ventana_admin(False)
            time.sleep(1)
        celu.ws.close()
    finally:
        video.cerrar()


# --- Que no se caiga ---------------------------------------------------------------------------
FUGAS = r"""
import ctypes, json, sys, time
from ctypes import wintypes as w
app, lib = sys.argv[1:3]
sys.path[:0] = [app]; sys.path.append(lib)
import media, pc, windows
class MEM(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("faults", w.DWORD)] + [(n, ctypes.c_size_t) for n in "abcdefgh"] + [("private", ctypes.c_size_t)]
def medir():
    n, m = w.DWORD(), MEM(); m.cb = ctypes.sizeof(m)
    yo = w.HANDLE(windows.kernel32.GetCurrentProcess())
    windows.kernel32.GetProcessHandleCount(yo, ctypes.byref(n))
    windows.kernel32.K32GetProcessMemoryInfo(yo, ctypes.byref(m), m.cb)
    return n.value, m.private / 1e6
equipo = pc.PC(windows, media.Media())
for _ in range(300): equipo.state()
antes, inicio = medir(), time.time()
for _ in range(3000): equipo.state()
total, despues = time.time() - inicio, medir()
redes = windows.adapters()
print(json.dumps({"directo": equipo.player.ready, "ms": round(total / 3, 2), "handles": [antes[0], despues[0]],
                  "MB": [round(antes[1], 1), round(despues[1], 1)], "estado": equipo.state(), "redes": redes,
                  "bateria": windows.on_battery()}))
"""


def escuchando():
    filas = re.findall(r"TCP\s+0\.0\.0\.0:8765\s+\S+\s+\S+\s+(\d+)", subprocess.run(
        ["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout)
    return int(filas[0]) if filas else None


def estabilidad():
    video = Reproductor(9005)
    try:
        video.abrir("edge")
        time.sleep(2)
        r = subprocess.run([sys.executable, "-c", FUGAS, str(DATA / "app"), str(DATA / "lib")], capture_output=True, text=True, timeout=200)
        datos = json.loads(r.stdout) if r.returncode == 0 else {}
        anotar(f"INFO  consultar 3000 veces el estado: {datos or r.stderr[-800:]}")
        if revisar("consultar el estado funciona", datos):
            revisar("habla directo con el reproductor", datos["directo"] and datos["estado"]["media"])
            revisar("no acumula memoria ni recursos", datos["handles"][1] - datos["handles"][0] < 40 and datos["MB"][1] - datos["MB"][0] < 8)
    finally:
        video.cerrar()

    servidor, celu = escuchando(), Control()
    subprocess.run(["taskkill", "/PID", str(servidor), "/F"], capture_output=True)
    inicio, vuelta = time.time(), None
    while time.time() - inicio < 25 and not vuelta:
        try:
            Control().ws.close()
            vuelta = time.time() - inicio
        except OSError:
            time.sleep(0.1)
    revisar("si se cae, vuelve solo", vuelta and escuchando() != servidor, f"{vuelta or 0:.1f} s")
    celu.ws.close()

    servidor = escuchando()
    copia = subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(DATA / "app" / "server.py")])
    revisar("una segunda copia se retira sola", esperar(lambda: copia.poll() is not None, 15) and escuchando() == servidor)
    try:
        subprocess.run([sys.executable, "-c", "import socket; s = socket.socket(); "
                        "s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(('0.0.0.0', 8765))"],
                       check=True, capture_output=True)
        revisar("otro programa no puede robarle el puerto", False)
    except subprocess.CalledProcessError:
        revisar("otro programa no puede robarle el puerto", True)
    registro = (DATA / "registro.log").read_text(encoding="utf-8").splitlines()
    anotar("INFO  registro:\n        " + "\n        ".join(registro[-25:]))


# --- Cuando Windows no deja controlar nada ----------------------------------------------------------
def tele():
    celu, pasos = Control(), []
    celu.send(t="do", n=1, do="tv", action="search")
    while pasos[-1:] != ["none"] or "searching" not in pasos:
        pasos.append(celu.get("tv", 20)["step"])
    revisar("buscar la tele termina y el celular sigue conectado", celu.ver(), pasos)


def bloqueo():
    celu = Control()
    user32.LockWorkStation()
    revisar("avisa si el PC está bloqueado", celu.ver(lambda s: s["blocked"] == "locked", 15), celu.ver()["blocked"])
    celu.do("key", key="f")
    dicho = celu.get("say", 4)
    revisar("explica por qué la tecla no funcionó", "bloqueado" in dicho["text"], dicho)
    anotar(f"INFO  sigue conectado: {bool(celu.ver())}")


if __name__ == "__main__":
    partes = sys.argv[1:] or ["navegadores", "ventanas", "estabilidad"]
    for parte in partes:
        try:
            globals()[parte]()
        except Exception:  # que una parte rota no esconda el resultado de las demás
            revisar(parte, False, traceback.format_exc()[-1500:])
    anotar(f"{len(fallas)} fallas")
    sys.exit(bool(fallas))
