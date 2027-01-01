"""Experimento temporal: con una ventana de administrador adelante, ¿el sitio que se abre queda adelante?"""
import os
import sys
import time
from ctypes import wintypes as w
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent.parent / "app")]
import windows  # noqa: E402
from reproductor import Reproductor  # noqa: E402
from test_control import anotar, esperar, frente, user32, ventana_admin  # noqa: E402

SITIO = "http://127.0.0.1:9004/"


def permiso(demora=0):
    windows.move(0, 0)
    if demora:
        time.sleep(demora)
    return bool(windows.user32.AllowSetForegroundWindow(w.DWORD(0xFFFFFFFF)))


def como_hoy():
    if windows.blocked() == "admin":
        windows._leave_admin_window()
    return [permiso()]


def con_demora():
    if windows.blocked() == "admin":
        windows._leave_admin_window()
    return [permiso(0.01)]


def insistiendo_con_demora():
    """Las primeras dos veces se demora; después no."""
    if windows.blocked() == "admin":
        windows._leave_admin_window()
    vistos = []
    windows._until(lambda: vistos.append(permiso(0.01 if len(vistos) < 2 else 0)) or vistos[-1])
    return vistos


def insistiendo():
    if windows.blocked() == "admin":
        windows._leave_admin_window()
    vistos = []
    windows._until(lambda: vistos.append(permiso()) or vistos[-1])
    return vistos


video, otro = Reproductor(9003), Reproductor(9004)
video.abrir("chrome")
time.sleep(3)
user32.SetCursorPos(320, 330)
windows.button("left", "click")
time.sleep(0.5)
anotar(f"adelante: {frente()[1:]}")
os.startfile(SITIO)
time.sleep(5)
cuenta = {}
for i in range(24):
    forma = (como_hoy, con_demora, insistiendo_con_demora)[i % 3]
    if frente()[2] != "chrome.exe":
        windows.press("alt+tab")
        esperar(lambda: frente()[2] == "chrome.exe", 3)
    partida = frente()[1:]
    ventana_admin(True)
    puesta = esperar(lambda: frente()[1] == "Ventana de administrador", 10)
    time.sleep(0.4)
    inicio = time.time()
    vistos = forma()
    demora = time.time() - inicio
    justo = frente()[1:]
    os.startfile(SITIO)
    bien = esperar(lambda: frente()[2] == "msedge.exe", 4)
    buenas, todas = cuenta.get(forma.__name__, (0, 0))
    cuenta[forma.__name__] = (buenas + bool(bien), todas + 1)
    anotar(f"RONDA {i:2} {forma.__name__:12} bien={bien} permiso={vistos} salir={demora:.2f}s partida={partida} admin={puesta} justo antes={justo} al final={frente()[1:]}")
    ventana_admin(False)
    time.sleep(0.6)
anotar(f"RONDA total (buenas, todas): {cuenta}")
video.cerrar()
os._exit(0)
