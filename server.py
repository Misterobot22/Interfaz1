#!/usr/bin/env python3
"""Control remoto: usa tu celular como control remoto de este PC.

Se ejecuta en el PC y sirve una página web que abres desde el celular
(misma red WiFi). Sin apps que instalar en el celular.

    python server.py            # arranca el servidor
    python server.py --dry-run  # solo registra las acciones, no toca el PC
"""
import argparse
import hashlib
import hmac
import ipaddress
import json
import platform
import secrets
import socket
import sys
import subprocess
import threading
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tv import TV

ROOT = Path(__file__).resolve().parent
SYSTEM = platform.system()  # "Windows", "Darwin" o "Linux"

try:
    from pynput.keyboard import Controller as KeyboardController, Key
    from pynput.mouse import Button, Controller as MouseController

    INPUT_ERROR = None
except Exception as exc:  # sin pynput o sin entorno gráfico
    INPUT_ERROR = str(exc)


class Input:
    """Teclado y mouse del PC (o simulación si dry_run)."""

    def __init__(self, dry_run):
        self.dry_run = dry_run or INPUT_ERROR is not None
        if self.dry_run:
            self.keymap = {}
            return
        self.kb = KeyboardController()
        self.mouse = MouseController()
        self.keymap = {
            "play_pause": Key.media_play_pause,
            "next": Key.media_next,
            "prev": Key.media_previous,
            "vol_up": Key.media_volume_up,
            "vol_down": Key.media_volume_down,
            "mute": Key.media_volume_mute,
            "space": Key.space,
            "enter": Key.enter,
            "esc": Key.esc,
            "tab": Key.tab,
            "backspace": Key.backspace,
            "left": Key.left,
            "right": Key.right,
            "up": Key.up,
            "down": Key.down,
            "f11": Key.f11,
        }

    def press(self, name):
        if not isinstance(name, str):
            raise ValueError("tecla inválida")
        if self.dry_run:
            return print(f"[dry-run] tecla {name!r}")
        key = self.keymap.get(name) or (name if len(name) == 1 else None)
        if key is None:
            raise ValueError(f"tecla desconocida: {name}")
        self.kb.press(key)
        self.kb.release(key)

    def move(self, dx, dy):
        dx, dy = _clamp(dx, 500), _clamp(dy, 500)
        if self.dry_run:
            return print(f"[dry-run] mouse {dx},{dy}")
        self.mouse.move(dx, dy)

    def click(self, button="left", count=1):
        if button not in ("left", "right") or count not in (1, 2):
            raise ValueError("clic inválido")
        if self.dry_run:
            return print(f"[dry-run] clic {button} x{count}")
        self.mouse.click(Button.left if button == "left" else Button.right, count)

    def scroll(self, dy):
        dy = _clamp(dy, 50)
        if self.dry_run:
            return print(f"[dry-run] scroll {dy}")
        self.mouse.scroll(0, dy)

    def type_text(self, text):
        if not isinstance(text, str) or len(text) > 500:
            raise ValueError("texto inválido")
        if self.dry_run:
            return print(f"[dry-run] escribir {text!r}")
        self.kb.type(text)


def _clamp(value, limit):
    return max(-limit, min(limit, int(value)))


# --- Energía -----------------------------------------------------------------
POWER_COMMANDS = {
    "Windows": {
        "shutdown": ["shutdown", "/s", "/t", "10"],
        "restart": ["shutdown", "/r", "/t", "10"],
        "cancel": ["shutdown", "/a"],
        "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
    },
    "Darwin": {
        "shutdown": ["osascript", "-e", 'tell app "System Events" to shut down'],
        "restart": ["osascript", "-e", 'tell app "System Events" to restart'],
        "sleep": ["pmset", "sleepnow"],
    },
    "Linux": {
        "shutdown": ["shutdown", "-P", "+1"],
        "restart": ["shutdown", "-r", "+1"],
        "cancel": ["shutdown", "-c"],
        "sleep": ["systemctl", "suspend"],
    },
}
POWER_MESSAGES = {
    "shutdown": "Apagando el PC…",
    "restart": "Reiniciando el PC…",
    "cancel": "Apagado cancelado",
    "sleep": "Suspendiendo el PC…",
}


def run_power(action, dry_run):
    cmd = POWER_COMMANDS.get(SYSTEM, {}).get(action)
    if cmd is None:
        raise ValueError(f"'{action}' no está disponible en {SYSTEM}")
    if dry_run:
        print(f"[dry-run] energía: {' '.join(cmd)}")
    else:
        subprocess.Popen(cmd)
    return POWER_MESSAGES[action]


# --- Seguridad ---------------------------------------------------------------
class Security:
    MAX_FAILS = 5
    LOCK_SECONDS = 60

    def __init__(self, pin):
        self.pin = pin
        self.token = hashlib.sha256(f"control-remoto|{pin}".encode()).hexdigest()
        self.fails = {}  # ip -> (cantidad, desbloqueo)
        self.lock = threading.Lock()

    def check_pin(self, ip, pin):
        """Devuelve (ok, segundos_de_bloqueo)."""
        now = time.time()
        with self.lock:
            count, until = self.fails.get(ip, (0, 0))
            if until > now:
                return False, int(until - now) + 1
            if isinstance(pin, str) and hmac.compare_digest(pin, self.pin):
                self.fails.pop(ip, None)
                return True, 0
            count += 1
            if count >= self.MAX_FAILS:
                self.fails[ip] = (0, now + self.LOCK_SECONDS)
                return False, self.LOCK_SECONDS
            self.fails[ip] = (count, 0)
            return False, 0

    def valid_token(self, token):
        return token is not None and hmac.compare_digest(token, self.token)


def is_local(addr):
    """Solo se aceptan conexiones desde la red local (nunca desde internet)."""
    try:
        ip = ipaddress.ip_address(addr.split("%")[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_private or ip.is_loopback or ip.is_link_local


def load_pin(cli_pin):
    if cli_pin:
        return cli_pin
    pin_file = ROOT / ".pin"
    if pin_file.exists():
        pin = pin_file.read_text().strip()
        if pin:
            return pin
    pin = f"{secrets.randbelow(10**6):06d}"
    pin_file.write_text(pin + "\n")
    return pin


# --- Servidor HTTP -----------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ControlRemoto"
    security = None
    inputs = None
    tv = None
    dry_run = False

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj, headers=None):
        self._send(code, json.dumps(obj).encode(), headers=headers)

    def _authed(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = cookie.get("rt")
        return self.security.valid_token(morsel.value if morsel else None)

    def _guard(self):
        if not is_local(self.client_address[0]):
            self._json(403, {"error": "solo red local"})
            return False
        return True

    def do_GET(self):
        if not self._guard():
            return
        if self.path in ("/", "/index.html"):
            html = (ROOT / "static" / "index.html").read_bytes()
            self._send(200, html, "text/html; charset=utf-8")
        elif self.path == "/api/status":
            if not self._authed():
                return self._json(401, {"error": "no autorizado"})
            self._json(200, {"ok": True, "system": SYSTEM, "dry_run": self.inputs.dry_run})
        else:
            self._json(404, {"error": "no encontrado"})

    def do_POST(self):
        if not self._guard():
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > 4096:
            self.close_connection = True
            return self._json(413, {"error": "demasiado grande"})
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError
        except ValueError:
            return self._json(400, {"error": "JSON inválido"})

        route = self.path
        if route == "/api/login":
            return self._login(data)
        if not self._authed():
            return self._json(401, {"error": "no autorizado"})

        try:
            message = self._dispatch(route, data)
        except (ValueError, TypeError) as exc:
            return self._json(400, {"error": str(exc) or "petición inválida"})
        except Exception as exc:  # errores de la tele (red, conexión, librería)
            return self._json(502, {"error": str(exc) or "Error al hablar con la tele"})
        self._json(200, {"ok": True, "message": message})

    def _login(self, data):
        ok, locked = self.security.check_pin(self.client_address[0], data.get("pin"))
        if ok:
            cookie = f"rt={self.security.token}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Strict"
            return self._json(200, {"ok": True}, {"Set-Cookie": cookie})
        if locked:
            return self._json(429, {"error": f"Demasiados intentos. Espera {locked} s."})
        self._json(401, {"error": "PIN incorrecto"})

    def _dispatch(self, route, data):
        inputs = self.inputs
        if route == "/api/key":
            inputs.press(data.get("key"))
        elif route == "/api/mouse":
            inputs.move(data.get("dx", 0), data.get("dy", 0))
        elif route == "/api/click":
            inputs.click(data.get("button", "left"), data.get("count", 1))
        elif route == "/api/scroll":
            inputs.scroll(data.get("dy", 0))
        elif route == "/api/type":
            inputs.type_text(data.get("text"))
        elif route == "/api/power":
            return run_power(data.get("action"), self.dry_run)
        elif route == "/api/tv":
            return self.tv.handle(data)
        else:
            raise ValueError("ruta desconocida")
        return "ok"


def lan_ip():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("10.255.255.255", 1))
        return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        sock.close()


def write_access_file(port, pin):
    """Guarda la dirección y el PIN en acceso.txt (útil cuando corre sin ventana)."""
    last = None
    while True:
        url = f"http://{lan_ip()}:{port}"
        if url != last:
            try:
                (ROOT / "acceso.txt").write_text(
                    f"Abre esto en el celular (misma WiFi):\n{url}\n\nPIN: {pin}\n"
                )
                last = url
            except OSError:
                pass
        time.sleep(30)  # la IP puede cambiar si la red tardó en conectarse


def main():
    if sys.stdout is None:  # ejecutado con pythonw (sin ventana): guardar mensajes en un archivo
        sys.stdout = sys.stderr = open(ROOT / "control_remoto.log", "a", buffering=1, encoding="utf-8")
    parser = argparse.ArgumentParser(description="Usa tu celular como control remoto del PC")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--pin", help="PIN de acceso (por defecto uno aleatorio guardado en .pin)")
    parser.add_argument("--dry-run", action="store_true", help="no ejecutar nada, solo mostrar")
    args = parser.parse_args()

    inputs = Input(args.dry_run)
    Handler.security = Security(load_pin(args.pin))
    Handler.inputs = inputs
    Handler.tv = TV(inputs.dry_run)
    Handler.dry_run = inputs.dry_run

    url = f"http://{lan_ip()}:{args.port}"
    print("=" * 56)
    print(" Control remoto listo")
    print(f"   Abre en el celular:  {url}")
    print(f"   PIN:                 {Handler.security.pin}")
    if INPUT_ERROR and not args.dry_run:
        print(f"   ⚠ Modo simulación (no se pudo cargar pynput: {INPUT_ERROR})")
    elif inputs.dry_run:
        print("   Modo simulación: no se ejecutará nada en el PC")
    print("   Ctrl+C para cerrar")
    print("=" * 56)
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    except Exception:
        pass

    threading.Thread(
        target=write_access_file, args=(args.port, Handler.security.pin), daemon=True
    ).start()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando…")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
