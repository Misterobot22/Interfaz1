#!/usr/bin/env python3
"""Control remoto: el celular maneja este PC (y la tele LG) por la WiFi de la casa.

    python app/server.py             arranca, y se levanta solo si algo falla
    python app/server.py --panel     además abre el panel con el código QR
    python app/server.py --simulate  prueba: anota las acciones en vez de ejecutarlas
"""
import argparse
import hashlib
import hmac
import ipaddress
import json
import logging
import logging.handlers
import os
import platform
import re
import secrets
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE)]
sys.path.append(str(HERE.parent / "lib"))  # paquetes que deja el instalador

import mdns  # noqa: E402
import qr  # noqa: E402
from config import Config  # noqa: E402
from pc import PC  # noqa: E402
from tv import TV  # noqa: E402
from ws import Closed, WebSocket, accept_key  # noqa: E402

WINDOWS = platform.system() == "Windows"
IDLE_LIMIT = 20  # segundos sin noticias de un celular para darlo por desconectado
ALREADY_RUNNING = 10  # código de salida: hay otra copia atendiendo
VIRTUAL = re.compile(r"virtual|vmware|vpn|tap-|tunnel|wireguard|tailscale|zerotier|hamachi|radmin"
                     r"|bluetooth|loopback|npcap", re.I)


def proof(key, *parts):
    """Demuestra que se conoce la clave sin enviarla."""
    return hmac.new(key.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()


def is_local(address):
    """Solo se atiende a aparatos de la casa, nunca a internet."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


class App:
    """Lo que comparten todas las conexiones."""

    def __init__(self, config, system, player):
        self.config = config
        self.system = system
        self.name = socket.gethostname()
        self.pc = PC(system, player)
        self.tv = TV(config, self.push_tv, lambda: self.addresses(direct=True), system.mac_of)
        self.phones = set()
        self.executed = {}  # última orden recibida de cada página abierta
        self.last_seen = None  # última vez que hubo un celular conectado
        self.wrong_pins = 0
        self.pin_locked_until = 0.0
        self._lock = threading.Lock()
        self._news = threading.Event()
        page = (HERE / "static" / "index.html").read_bytes()
        self.ui = hashlib.sha256(page).hexdigest()[:12]
        self.page = page.replace(b"__UI__", self.ui.encode())

    def addresses(self, sure=None, direct=False):
        """IP de este PC en la casa, de la más probable a la menos. `sure` es una que ya funcionó.

        Con `direct`, también las que no tienen salida: un cable que va del PC a la tele.
        """
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            try:
                sock.connect(("10.255.255.255", 1))  # no envía nada: solo elige por dónde saldría
                main = sock.getsockname()[0]
            except OSError:
                main = "127.0.0.1"
        real = [ip for ip, text, gateway, _ in self.system.adapters()
                if (gateway or direct) and is_local(ip) and not VIRTUAL.search(text)]
        found = sorted(real, key=lambda ip: ip != main) or [main]
        return list(dict.fromkeys([sure, *found])) if sure else found

    def check_pin(self, pin):
        """None si es correcto; si no, qué decirle a la persona. Frena a quien intente adivinar."""
        with self._lock:
            wait = self.pin_locked_until - time.time()
            if wait > 0:
                return f"Demasiados intentos. Espera {int(wait) + 1} segundos."
            if hmac.compare_digest(str(pin).encode(), self.config["pin"].encode()):
                self.wrong_pins = 0
                return None
            self.wrong_pins += 1
            if self.wrong_pins % 5 == 0:
                self.pin_locked_until = time.time() + min(3600, 30 * 2 ** (self.wrong_pins // 5))
            return "PIN incorrecto"

    def first_time(self, page, number):
        """False si esa orden ya se había recibido (el celular la repite si duda que llegó)."""
        with self._lock:
            if number <= self.executed.pop(page, 0):
                self.executed[page] = number
                return False
            self.executed[page] = number
            while len(self.executed) > 50:
                self.executed.pop(next(iter(self.executed)))
            return True

    # --- avisar a los celulares --------------------------------------------------
    def send_all(self, **message):
        for phone in list(self.phones):
            try:
                phone.send(**message)
            except Closed:
                pass  # su propio hilo lo saca de la lista

    def push(self):
        """Que los celulares se enteren ahora, sin esperar al próximo segundo."""
        self._news.set()

    def push_tv(self):
        self.send_all(t="tv", **self.tv.state())

    def tick(self):
        """Cuenta cada segundo cómo va el PC. En su propio hilo: si Windows se demora en
        contestar por el audio o el video, los botones siguen funcionando."""
        while True:
            self._news.wait(1)
            self._news.clear()
            try:
                self.pc.tick()
                if self.phones:
                    self.send_all(t="state", **self.pc.state())
            except Exception:
                logging.exception("Falló la revisión periódica")

    # --- panel del PC ---------------------------------------------------------------
    def panel(self, wanted=None):
        addresses, port = self.addresses(), self.config["port"]
        address = wanted if wanted in addresses else addresses[0]
        url = f"http://{address}:{port}/"
        return {
            "name": self.name, "url": url.rstrip("/"), "address": address, "addresses": addresses,
            "qr": qr.svg(f"{url}#k={self.config['key']}"), "pin": self.config["pin"],
            "phones": len(self.phones),
            "ago": round(time.time() - self.last_seen) if self.last_seen else None,
        }

    def unlink_all(self):
        self.config.reset_key()
        for phone in list(self.phones):
            phone.ws.close()


class Phone:
    """Un celular conectado."""

    def __init__(self, app, ws, here):
        self.app = app
        self.ws = ws
        self.here = here  # dirección de este PC por la que entró
        self.page = ""

    def send(self, **message):
        self.ws.send(json.dumps(message, ensure_ascii=False, separators=(",", ":")))

    def run(self):
        app = self.app
        try:
            if self._login():
                app.phones.add(self)
                logging.info("Celular conectado (%d)", len(app.phones))
                self.send(t="tv", **app.tv.state())
                app.push()
                while True:
                    self._handle(json.loads(self.ws.recv(IDLE_LIMIT)))
        except (Closed, socket.timeout, ValueError, KeyError, TypeError, AttributeError) as exc:
            logging.info("Celular desconectado (%s)", exc)
        finally:
            self.ws.close()
            if self in app.phones:
                app.phones.discard(self)
                app.last_seen = time.time()
                app.pc.release()

    def _login(self):
        app, nonce = self.app, secrets.token_hex(16)
        self.send(t="hello", nonce=nonce, ui=app.ui, name=app.name)
        while True:
            message = json.loads(self.ws.recv(300))  # da tiempo de ir a buscar el PIN
            if message.get("t") == "pin":
                error = app.check_pin(message.get("pin"))
                self.send(t="denied", error=error) if error else self.send(t="key", key=app.config["key"])
            elif message.get("t") == "auth":
                key, theirs = app.config["key"], str(message["nonce"])
                if hmac.compare_digest(str(message["mac"]).encode(), proof(key, "celular", nonce, theirs).encode()):
                    self.page = str(message["page"])[:40]
                    self.send(t="ok", mac=proof(key, "pc", nonce, theirs), ips=app.addresses(self.here),
                              port=app.config["port"])
                    return True
                self.send(t="denied", error="Este celular ya no está vinculado. Escribe el PIN.", forget=True)

    def _handle(self, message):
        app, kind = self.app, message.get("t")
        app.pc.last_use = time.time()
        if kind == "m":
            self.ws.send('{"t":"m"}')  # el celular espera esto antes de mandar más movimiento
            self._move(message)
        elif kind == "ping":
            self.ws.send('{"t":"pong"}')
        elif kind == "do":
            self.send(t="ack", n=message["n"])
            if app.first_time(self.page, int(message["n"])):
                self._try(self._do, message)

    def _try(self, action, message):
        try:
            text = action(message)
        except Closed:
            raise
        except Exception as exc:  # la orden falló, pero la conexión sigue viva
            logging.warning("No se pudo ejecutar %s: %r", message.get("do"), exc)
            self.send(t="say", text=str(exc) or "No se pudo", bad=True)
        else:
            if text:
                self.send(t="say", text=text)

    def _move(self, message):
        tv, pc = self.app.tv, self.app.pc
        x, y, sx, sy = (int(message.get(k, 0)) for k in ("x", "y", "sx", "sy"))
        try:
            if x or y:
                tv.point("move", x, y) if message.get("tv") else pc.move(x, y)
            if sx or sy:
                tv.point("scroll", sx, sy) if message.get("tv") else pc.scroll(sx, sy)
        except Exception as exc:  # el aviso de por qué no se mueve ya va en state()
            logging.debug("No se pudo mover: %r", exc)

    def _do(self, message):
        app, pc = self.app, self.app.pc
        name = message.get("do")
        args = {k: v for k, v in message.items() if k not in ("t", "n", "do")}
        if name == "tv":
            if args.get("action") == "click":
                return app.tv.point("click")
            return app.tv.do(**args)
        actions = {"key": pc.key, "button": pc.button, "type": pc.type, "open": pc.open,
                   "media": pc.media, "volume": pc.volume, "power": pc.power}
        if name not in actions:
            raise ValueError("orden desconocida")
        text = actions[name](**args)
        if name in ("media", "volume", "power"):
            if name == "media":
                time.sleep(0.15)  # que el reproductor alcance a cambiar antes de contarlo
            app.push()
        return text


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ControlRemoto"
    sys_version = ""
    disable_nagle_algorithm = True
    timeout = 30
    app = None

    def log_message(self, *_):
        pass

    def handle(self):
        # Algunos navegadores prueban primero con https: al cortarles de inmediato siguen con http
        if self.connection.recv(1, socket.MSG_PEEK) != b"\x16":
            super().handle()

    def _send(self, code, body=b"", kind="application/json", cache="no-store", **headers):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url, app = urlsplit(self.path), self.app
        if not is_local(self.client_address[0]):
            return self._send(403)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            # Queda guardada en el celular: el favorito abre aunque el PC haya cambiado de dirección.
            # Cuando hay una versión nueva, la propia página se actualiza.
            return self._send(200, app.page, "text/html; charset=utf-8", "max-age=31536000", ETag=f'"{app.ui}"')
        if url.path == "/ws":
            return self._phone()
        if url.path == "/ping":
            nonce = query.get("n", "")[:64]
            return self._send(200, {"app": "control-remoto", "ips": app.addresses(self.connection.getsockname()[0]),
                                    "mac": proof(app.config["key"], "ping", nonce)}, Access_Control_Allow_Origin="*")
        if url.path in ("/icon.png", "/favicon.ico"):
            return self._send(200, (HERE / "static" / "icon.png").read_bytes(), "image/png", "max-age=86400")
        if url.path == "/pc" and self._from_this_pc():
            return self._send(200, (HERE / "static" / "pc.html").read_bytes(), "text/html; charset=utf-8")
        if url.path == "/pc/info" and self._from_this_pc():
            return self._send(200, app.panel(query.get("address")))
        self._send(404)

    def do_POST(self):
        self.close_connection = True
        # El encabezado propio impide que otra página web abierta en este PC lo pida
        if self.path == "/pc/unlink" and self._from_this_pc() and self.headers.get("X-Panel"):
            self.app.unlink_all()
            return self._send(200, {})
        self._send(404)

    def _from_this_pc(self):
        """El panel muestra la clave: solo se ve desde el propio PC."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return ipaddress.ip_address(self.client_address[0]).is_loopback and host in ("127.0.0.1", "localhost")

    def _phone(self):
        key = self.headers.get("Sec-WebSocket-Key")
        if not key or "websocket" not in (self.headers.get("Upgrade") or "").lower():
            return self._send(400)
        self.close_connection = True
        self.wfile.write(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          f"Sec-WebSocket-Accept: {accept_key(key)}\r\n\r\n").encode())
        Phone(self.app, WebSocket(self.connection, client=False, max_message=65536), self.connection.getsockname()[0]).run()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = not WINDOWS  # en Windows permitiría dos copias en el mismo puerto
    exclusive = True

    def server_bind(self):
        if WINDOWS and self.exclusive:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        socketserver.TCPServer.server_bind(self)  # HTTPServer además consulta el DNS, y puede tardar

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):  # los cortes de WiFi son normales
            logging.exception("Error al atender a %s", client_address[0])


def is_running(port):
    """True si ya hay un control remoto atendiendo en este PC."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/ping", timeout=2) as reply:
            return json.load(reply).get("app") == "control-remoto"
    except (OSError, ValueError):
        return False


def listen(port):
    attempt = 0
    while True:
        attempt += 1
        try:
            # Tras un cierre brusco Windows puede retener el puerto un rato para uso exclusivo
            Server.exclusive = attempt <= 3
            return Server(("0.0.0.0", port), Handler)
        except OSError as exc:
            if is_running(port):
                logging.info("Ya había una copia funcionando")
                sys.exit(ALREADY_RUNNING)
            logging.warning("El puerto %d está ocupado (%s); reintento", port, exc)
            time.sleep(1)


def serve(simulate):
    """Atiende a los celulares. Corre en un proceso hijo vigilado por supervise()."""
    config = Config()
    if simulate or not WINDOWS:
        import simulated as system
        player = system.Media()
    else:
        import windows as system
        from media import Media
        player = Media()
    system.stay_responsive()
    server = listen(config["port"])
    Handler.app = app = App(config, system, player)
    threading.Thread(target=app.tick, daemon=True, name="tick").start()
    if system.may_answer_name():
        mdns.Responder(app.name, system.adapters, is_local).start()
    logging.info("Listo en http://%s:%d", app.addresses()[0], config["port"])
    server.serve_forever()


def supervise(arguments):
    """Mantiene funcionando a serve(): si el proceso se cae, lo levanta de nuevo."""
    wait = 1
    while True:
        started = time.time()
        code = subprocess.call([sys.executable, str(Path(__file__).resolve()), "--worker", *arguments])
        if code == ALREADY_RUNNING:
            return
        wait = 1 if time.time() - started > 60 else min(wait * 2, 30)
        logging.error("El control remoto se cerró (código %s); lo levanto en %d s", code, wait)
        time.sleep(wait)


def start_logging(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handlers = [logging.handlers.RotatingFileHandler(
        path, maxBytes=300_000, backupCount=1, encoding="utf-8", delay=True)]
    if sys.stderr:  # con pythonw no hay ventana donde escribir
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%d/%m %H:%M:%S")
    threading.excepthook = lambda args: logging.error(
        "Error en %s", args.thread and args.thread.name, exc_info=args[:3])


def main():
    parser = argparse.ArgumentParser(description="Usa tu celular como control remoto del PC")
    parser.add_argument("--panel", action="store_true", help="abre el panel con el código QR")
    parser.add_argument("--simulate", action="store_true", help="anota las acciones sin ejecutarlas")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    config = Config()
    start_logging(config.path.with_name("registro.log" if args.worker else "vigilante.log"))
    arguments = ["--simulate"] if args.simulate else []
    if args.worker:
        try:
            serve(args.simulate)
        except Exception:
            logging.exception("El control remoto falló")
            sys.exit(1)
    elif args.panel:
        port = config["port"]
        if not is_running(port):
            flags = {"creationflags": 0x00000008 | 0x00000200} if WINDOWS else {"start_new_session": True}
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), *arguments], **flags)
        for _ in range(60):
            if is_running(port):
                webbrowser.open(f"http://127.0.0.1:{port}/pc")
                return
            time.sleep(0.25)
    else:
        supervise(arguments)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
