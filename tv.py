"""Control de tele LG (webOS) por WiFi, usado por server.py.

La tele y el PC deben estar en la misma red. La primera vez la tele muestra un
aviso para aceptar la conexión; después queda guardada en tv.json.
"""
import json
import re
import socket
import subprocess
import threading
from pathlib import Path

try:
    from pywebostv.connection import WebOSClient
    from pywebostv.controls import ApplicationControl, InputControl, SystemControl

    TV_ERROR = None
except Exception as exc:  # pywebostv no instalado
    TV_ERROR = str(exc)

CONFIG = Path(__file__).resolve().parent / "tv.json"

# Botones del control remoto que se mandan tal cual a la tele
BUTTONS = {
    "up", "down", "left", "right", "ok", "back", "home", "menu", "exit", "info",
    "volume_up", "volume_down", "mute", "channel_up", "channel_down",
    "play", "pause", "stop", "rewind", "fastforward",
    "red", "green", "yellow", "blue",
}
# Apps: nombre -> inicio del id de la app en webOS
APPS = {
    "netflix": "netflix",
    "youtube": "youtube.leanback",
    "prime": "amazon",
    "disney": "com.disney.disneyplus",
}
MAC_RE = re.compile(r"(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}")


class TV:
    def __init__(self, dry_run=False):
        self.dry_run = dry_run
        self.lock = threading.RLock()
        self.client = None
        self.inp = None
        self.apps = None
        self.state = "disconnected"  # disconnected | connecting | pairing | connected
        self.error = ""
        self.config = self._load()
        if self.dry_run and self.config.get("host"):
            self.state = "connected"

    # --- configuración ---------------------------------------------------
    def _load(self):
        try:
            return json.loads(CONFIG.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self):
        CONFIG.write_text(json.dumps(self.config, indent=2))

    # --- estado ----------------------------------------------------------
    def status(self):
        return {
            "state": self.state,
            "host": self.config.get("host", ""),
            "has_mac": bool(self.config.get("mac")),
            "error": self.error,
            "available": TV_ERROR is None or self.dry_run,
        }

    # --- búsqueda y conexión ---------------------------------------------
    def discover(self):
        if self.dry_run:
            return ["192.168.0.50"]
        self._need_lib()
        return sorted({c.host for c in WebOSClient.discover()})

    def connect(self, host):
        """Inicia la conexión en segundo plano (puede pedir aceptar en la tele)."""
        host = (host or "").strip()
        if not re.fullmatch(r"[0-9a-zA-Z.\-]{3,100}", host):
            raise ValueError("Dirección IP inválida")
        self.config["host"] = host
        self.error = ""
        if self.dry_run:
            self.state = "connected"
            self._save()
            return
        self._need_lib()
        self.state = "connecting"
        threading.Thread(target=self._connect_worker, args=(host,), daemon=True).start()

    def _connect_worker(self, host):
        with self.lock:
            try:
                self._open(host, wait=60)
                self._save()
            except Exception as exc:
                self.client = self.inp = None
                self.state = "disconnected"
                self.error = str(exc) or "No se pudo conectar"

    def _open(self, host, wait):
        last_error = None
        client = None
        for secure in (False, True):  # LG nuevas exigen conexión segura
            try:
                client = WebOSClient(host, secure)
                client.connect()
                break
            except Exception as exc:
                last_error, client = exc, None
        if client is None:
            raise ConnectionError(
                "No se pudo llegar a la tele. ¿Está encendida y en la misma WiFi? "
                f"({last_error})"
            )
        store = {"client_key": self.config["client_key"]} if self.config.get("client_key") else {}
        for status in client.register(store, timeout=wait):
            if status == WebOSClient.PROMPTED:
                self.state = "pairing"
                if wait < 30:  # reconexión automática: no esperar al usuario
                    raise ConnectionError("Acepta la conexión en la tele")
        self.config["client_key"] = store["client_key"]
        self.client = client
        self.inp = InputControl(client)
        self.inp.connect_input()
        self.apps = None
        self.state = "connected"
        self.config.setdefault("mac", find_mac(host))
        if not self.config["mac"]:
            self.config.pop("mac")

    def _ready(self):
        """Devuelve True si hay conexión activa; si se perdió, reconecta."""
        if self.dry_run:
            return True
        self._need_lib()
        if self.client is not None and not self.client.terminated:
            return True
        if not self.config.get("host") or not self.config.get("client_key"):
            raise ConnectionError("Primero conecta la tele")
        self.state = "connecting"
        try:
            self._open(self.config["host"], wait=10)
        except Exception:
            self.client = self.inp = None
            self.state = "disconnected"
            raise
        return True

    def _need_lib(self):
        if TV_ERROR is not None:
            raise RuntimeError("Falta instalar pywebostv (pip install pywebostv)")

    # --- acciones --------------------------------------------------------
    def handle(self, data):
        """Ejecuta una acción de la pestaña Tele. Devuelve un mensaje."""
        action = data.get("action")
        if action == "status":
            return self.status()
        if action == "discover":
            return {"hosts": self.discover()}
        if action == "connect":
            self.connect(data.get("host"))
            return self.status()
        if action == "wake":
            return self.wake()
        with self.lock:
            self._ready()
            if action == "button":
                return self._button(data.get("name"))
            if action == "app":
                return self._launch(data.get("name"))
            if action == "type":
                return self._type(data.get("text"))
            if action == "power_off":
                if not self.dry_run:
                    SystemControl(self.client).power_off()
                else:
                    print("[dry-run] tele: apagar")
                return "Apagando la tele…"
        raise ValueError("acción de tele desconocida")

    def _button(self, name):
        if name not in BUTTONS:
            raise ValueError(f"botón desconocido: {name}")
        if self.dry_run:
            print(f"[dry-run] tele: botón {name}")
        else:
            getattr(self.inp, name)()
        return "ok"

    def _type(self, text):
        if not isinstance(text, str) or not text or len(text) > 200:
            raise ValueError("texto inválido")
        if self.dry_run:
            print(f"[dry-run] tele: escribir {text!r}")
        else:
            InputControl(self.client).type(text)
        return "Enviado"

    def _launch(self, name):
        prefix = APPS.get(name)
        if prefix is None:
            raise ValueError(f"app desconocida: {name}")
        if self.dry_run:
            print(f"[dry-run] tele: abrir {name}")
            return f"Abriendo {name}…"
        control = ApplicationControl(self.client)
        if self.apps is None:
            self.apps = control.list_apps()
        app = next((a for a in self.apps if a["id"].startswith(prefix)), None)
        if app is None:
            raise ValueError(f"No encontré {name} en la tele")
        control.launch(app)
        return f"Abriendo {name}…"

    def wake(self):
        """Enciende la tele con Wake-on-LAN (la tele debe tenerlo activado)."""
        mac = self.config.get("mac")
        if not mac:
            raise ValueError(
                "No conozco la dirección MAC de la tele. Conéctala una vez con la tele encendida."
            )
        if self.dry_run:
            print(f"[dry-run] tele: wake-on-lan {mac}")
        else:
            send_magic_packet(mac, self.config.get("host"))
        return "Enviando señal de encendido…"


def find_mac(host):
    """Intenta leer la MAC de la tele desde la tabla ARP del PC."""
    try:
        out = subprocess.run(
            ["arp", "-a", host] if _is_windows() else ["arp", "-n", host],
            capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = MAC_RE.search(out)
    return match.group(0).replace("-", ":").lower() if match else None


def _is_windows():
    import platform

    return platform.system() == "Windows"


def send_magic_packet(mac, host=None):
    raw = bytes.fromhex(re.sub(r"[:-]", "", mac))
    if len(raw) != 6:
        raise ValueError("MAC inválida")
    packet = b"\xff" * 6 + raw * 16
    targets = ["255.255.255.255"]
    if host and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):
        targets.append(host.rsplit(".", 1)[0] + ".255")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        for target in targets:
            for port in (9, 7):
                sock.sendto(packet, (target, port))
