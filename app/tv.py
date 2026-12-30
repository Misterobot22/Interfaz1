"""Tele LG (webOS) por la red de la casa. No necesita el control remoto de la tele.

Para vincularla, la tele muestra un código en pantalla y se escribe en el celular. La
clave que entrega queda guardada, así que se hace una sola vez.
"""
import itertools
import json
import logging
import queue
import re
import select
import socket
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import unquote, urlsplit

import ws
from config import DEFAULT_PORT

SEARCH_TYPE = "urn:lge-com:service:webos-second-screen:1"
CODE_WAIT = 180  # segundos para escribir el código o aceptar en la tele
WAKE_WAIT = 45  # lo que puede tardar en encender
STANDBY = ("Suspend", "Active Standby", "Power Off")

# Identificación pública que usan los controles remotos de terceros para teles LG
# (tomada de aiowebostv, licencia Apache-2.0).
PERMISSIONS = """LAUNCH LAUNCH_WEBAPP APP_TO_APP CLOSE TEST_OPEN TEST_PROTECTED CONTROL_AUDIO
CONTROL_DISPLAY CONTROL_INPUT_JOYSTICK CONTROL_INPUT_MEDIA_RECORDING CONTROL_INPUT_MEDIA_PLAYBACK
CONTROL_INPUT_TV CONTROL_POWER CONTROL_TV_SCREEN READ_APP_STATUS READ_CURRENT_CHANNEL
READ_INPUT_DEVICE_LIST READ_NETWORK_STATE READ_RUNNING_APPS READ_TV_CHANNEL_LIST
WRITE_NOTIFICATION_TOAST READ_POWER_STATE READ_COUNTRY_INFO CONTROL_INPUT_TEXT
CONTROL_MOUSE_AND_KEYBOARD READ_INSTALLED_APPS READ_SETTINGS""".split()
SIGNED = {
    "appId": "com.lge.test",
    "created": "20140509",
    "localizedAppNames": {"": "LG Remote App", "ko-KR": "리모컨 앱", "zxx-XX": "ЛГ Rэмotэ AПП"},
    "localizedVendorNames": {"": "LG Electronics"},
    "permissions": """TEST_SECURE CONTROL_INPUT_TEXT CONTROL_MOUSE_AND_KEYBOARD READ_INSTALLED_APPS
READ_LGE_SDX READ_NOTIFICATIONS SEARCH WRITE_SETTINGS WRITE_NOTIFICATION_ALERT CONTROL_POWER
READ_CURRENT_CHANNEL READ_RUNNING_APPS READ_UPDATE_INFO UPDATE_FROM_REMOTE_APP
READ_LGE_TV_INPUT_EVENTS READ_TV_CURRENT_TIME""".split(),
    "serial": "2f930e2d2cfe083771f68e4fe7bb07",
    "vendorId": "com.lge",
}
SIGNATURE = (
    "eyJhbGdvcml0aG0iOiJSU0EtU0hBMjU2Iiwia2V5SWQiOiJ0ZXN0LXNpZ25pbmctY2VydCIsInNpZ25hdHVyZVZlcnNpb24i"
    "OjF9.hrVRgjCwXVvE2OOSpDZ58hR+59aFNwYDyjQgKk3auukd7pcegmE2CzPCa0bJ0ZsRAcKkCTJrWo5iDzNhMBWRyaMOv5z"
    "WSrthlf7G128qvIlpMT0YNY+n/FaOHE73uLrS/g7swl3/qH/BGFG2Hu4RlL48eb3lLKqTt2xKHdCs6Cd4RMfJPYnzgvI4BNr"
    "FUKsjkcu+WD4OO2A27Pq1n50cMchmcaXadJhGrOqH5YmHdOCj5NSHzJYrsW0HPlpuAx/ECMeIZYDh6RMqaFM2DXzdKX9Nmmy"
    "qzJ3o/0lkk/N97gfVRLW5hA29yeAwaCViZNCP8iC9aO0q9fQojoa7NQnAtw=="
)


class TVError(Exception):
    """Un problema que se le explica a la persona."""


class NotPaired(TVError):
    """La tele ya no reconoce la clave guardada."""


def _registration(key, unsigned):
    manifest = {"manifestVersion": 1, "appVersion": "1.1"}
    if unsigned:  # los modelos nuevos rechazan la firma
        manifest["permissions"] = sorted({*PERMISSIONS, *SIGNED["permissions"]})
    else:
        manifest.update(permissions=PERMISSIONS, signed=SIGNED,
                        signatures=[{"signature": SIGNATURE, "signatureVersion": 1}])
    payload = {"forcePairing": not key, "pairingType": "PROMPT" if key else "PIN", "manifest": manifest}
    if key:
        payload["client-key"] = key
    return payload


class Link:
    """Conexión abierta con la tele."""

    def __init__(self, host, timeout=4.0):
        self.host = host
        self._ids = itertools.count(1)
        self._pointer = None
        try:
            self.ws = ws.connect(f"wss://{host}:3001", timeout)
        except OSError as exc:
            if isinstance(exc, socket.timeout):
                raise
            self.ws = ws.connect(f"ws://{host}:3000", timeout)  # modelos antiguos

    def close(self):
        for item in (self._pointer, self.ws):
            if item:
                item.close()

    def ask(self, kind, uri=None, payload=None, timeout=5.0, wait=True):
        """Envía un mensaje y devuelve la respuesta completa con el mismo id."""
        number = "hello" if kind == "hello" else f"m{next(self._ids)}"
        message = {"id": number, "type": kind, "payload": payload or {}}
        if uri:
            message["uri"] = f"ssap://{uri}"
        self.ws.send(json.dumps(message))
        return self.answer({number}, timeout) if wait else number

    def answer(self, numbers, timeout):
        end = time.monotonic() + timeout
        while True:
            reply = json.loads(self.ws.recv(max(0.0, end - time.monotonic())))
            if reply.get("id") in numbers:
                return reply

    def request(self, uri, payload=None, timeout=5.0):
        reply = self.ask("request", uri, payload, timeout)
        data = reply.get("payload") or {}
        if reply.get("type") == "error" or data.get("returnValue") is False:
            raise TVError(f"La tele no aceptó la orden ({reply.get('error') or data.get('errorText')})")
        return data

    def pointer(self, **fields):
        """Botones y puntero van por una segunda conexión que entrega la tele."""
        if self._pointer is None or not self._pointer.alive():
            path = self.request("com.webos.service.networkinput/getPointerInputSocket")["socketPath"]
            self._pointer = ws.connect(path)
        self._pointer.send("".join(f"{k}:{v}\n" for k, v in fields.items()) + "\n")


class TV:
    """Atiende las órdenes de la pestaña Tele en su propio hilo, una por una."""

    def __init__(self, config, changed, addresses, find_mac):
        self.config = config
        self.saved = config.get("tv") or {}
        self.changed = changed  # se llama cuando hay algo nuevo que mostrar
        self.addresses = addresses  # función que entrega las IP de este PC
        self.find_mac = find_mac  # función: IP -> dirección MAC
        self.link = None
        self.found = []  # teles de la última búsqueda
        self.step = "off" if self.saved.get("key") else "none"
        self.error = None
        self._jobs = queue.Queue()
        self._answers = queue.Queue()  # código escrito en el celular mientras se vincula
        threading.Thread(target=self._work, daemon=True, name="tv").start()

    # --- lo que llama el servidor ------------------------------------------------
    def state(self):
        return {"step": self.step, "error": self.error, "name": self.saved.get("name"),
                "apps": self.saved.get("apps"), "found": self.found if self.step == "none" else None}

    def do(self, action, value=None):
        if action in ("code", "cancel"):
            self._answers.put(value if action == "code" else None)
        elif action in ("search", "pair", "forget", "open", "on", "off", "button", "app", "type"):
            self._jobs.put((time.monotonic(), getattr(self, "_" + action), value))
        else:
            raise ValueError("acción desconocida")

    def point(self, kind, x=0, y=0):
        """Puntero de la tele. Si se juntan órdenes pendientes, se descartan."""
        if self.step == "ready" and self._jobs.qsize() < 3:
            self._jobs.put((time.monotonic(), self._point, (kind, x, y)))

    # --- hilo ----------------------------------------------------------------------
    def _work(self):
        while True:
            try:
                asked_at, action, value = self._jobs.get(timeout=15)
            except queue.Empty:
                if self.link:
                    self._check()
                continue
            if time.monotonic() - asked_at > 8:
                continue  # se tocó mientras la tele encendía o se vinculaba: ya no corresponde
            try:
                action(value) if value is not None else action()
            except NotPaired as exc:
                self._disconnect()
                self._show("none", str(exc))
            except TVError as exc:
                self._show(self.step, str(exc))
            except (OSError, ValueError, KeyError) as exc:
                logging.info("Tele: %r", exc)
                self._disconnect()
                self._show("off" if self.saved.get("key") else "none",
                           "No pude hablar con la tele. ¿Está encendida y en la misma WiFi?")
            except Exception:
                logging.exception("Error inesperado con la tele")
                self._show(self.step, "Algo falló al hablar con la tele. Intenta de nuevo.")

    def _show(self, step, error=None):
        self.step, self.error = step, error
        self.changed()

    def _disconnect(self):
        if self.link:
            self.link.close()
            self.link = None

    def _check(self):
        """Cada cierto rato: mantiene viva la conexión y nota si la tele se apagó."""
        try:
            if self._is_on(self.link):
                return
        except (OSError, ValueError, TVError):
            pass
        self._disconnect()
        self._show("off")

    @staticmethod
    def _is_on(link):
        try:
            return link.request("com.webos.service.tvpower/power/getPowerState").get("state") not in STANDBY
        except TVError:
            return True  # los modelos antiguos no saben responder esto

    # --- buscar y vincular -----------------------------------------------------------
    def _search(self):
        self._show("searching")
        self.found = discover(self.addresses())
        self._show("none", None if self.found else
                   "No encontré la tele. Enciéndela (sirve el botón que trae la misma tele) y revisa "
                   "que esté en la misma WiFi que el PC.")

    def _pair(self, host):
        if not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", str(host).strip()):
            raise TVError("Escribe la dirección de la tele con este formato: 192.168.1.50")
        self._disconnect()
        self._show("connecting")
        try:
            self.link = self._register(str(host).strip(), None)
        except TVError as exc:
            self._show("none", str(exc))
            return
        self._ready()

    def _register(self, host, key):
        """Conecta y se identifica. Sin clave, guía a la persona para vincular la tele."""
        while not self._answers.empty():
            self._answers.get()
        unsigned = self.saved.get("unsigned", False) if key else False
        while True:
            link = Link(host)
            try:
                return self._handshake(link, key, unsigned)
            except _Rejected as exc:
                link.close()
                if unsigned:
                    raise TVError(f"La tele rechazó la conexión ({exc}).") from exc
                unsigned = True
            except BaseException:
                link.close()
                raise

    def _handshake(self, link, key, unsigned):
        uuid = _hello(link).get("deviceUUID")
        with _ignore():
            link.ask("request", "system/getSystemInfo", timeout=2)  # los modelos nuevos exigen esto antes
        number = link.ask("register", payload=_registration(key, unsigned), wait=False)
        numbers, end = {number}, time.monotonic() + (10 if key else CODE_WAIT)
        asked = False
        while True:
            if asked and not self._answers.empty():
                code = self._answers.get()
                if code is None:
                    raise TVError("Vinculación cancelada.")
                self._show("connecting")
                numbers.add(link.ask("request", "pairing/setPin", {"pin": re.sub(r"\D", "", str(code))}, wait=False))
            if time.monotonic() > end:
                raise TVError("Se acabó el tiempo para vincular la tele. Intenta de nuevo.")
            try:
                reply = link.answer(numbers, 0.3)
            except socket.timeout:
                continue
            data = reply.get("payload") or {}
            if reply.get("type") == "error":
                if not asked:
                    raise _Rejected(reply.get("error"))
                raise TVError("La tele no aceptó la vinculación. Tócala de nuevo en la lista para que "
                              "muestre otro código.")
            if data.get("client-key"):
                self.saved = {**({} if asked else self.saved), "host": link.host, "uuid": uuid,
                              "key": data["client-key"], "unsigned": unsigned}
                self.config.update(tv=self.saved)
                return link
            if data.get("pairingType") and not asked:
                if key:
                    raise NotPaired("La tele olvidó este PC. Hay que vincularla otra vez.")
                asked = True
                self._show("code" if data["pairingType"] == "PIN" else "prompt")

    def _ready(self):
        """Guarda lo que sirve para mostrar y para encenderla después."""
        link, info = self.link, {}
        with _ignore():
            info["name"] = "LG " + link.request("system/getSystemInfo")["modelName"]
        with _ignore():
            network = link.request("com.webos.service.connectionmanager/getinfo")
            info["macs"] = [network[k]["macAddress"] for k in ("wiredInfo", "wifiInfo")
                            if (network.get(k) or {}).get("macAddress")]
        if not info.get("macs"):
            mac = self.find_mac(link.host)
            info["macs"] = [mac] if mac else self.saved.get("macs", [])
        with _ignore():
            points = link.request("com.webos.applicationManager/listLaunchPoints")["launchPoints"]
            info["apps"] = [{"id": p["id"], "name": p["title"]} for p in points if p.get("title")][:60]
        if any(self.saved.get(k) != v for k, v in info.items()):
            self.saved = {**self.saved, **info}
            self.config.update(tv=self.saved)
        self._show("ready")

    def _forget(self):
        self._disconnect()
        self.saved = {}
        self.config.update(tv=None)
        self._show("none")

    # --- usarla ------------------------------------------------------------------------
    def _open(self):
        """Se llama al entrar a la pestaña Tele."""
        if self.saved.get("key") and not self._connect():
            self._show("off")

    def _connect(self):
        """Conecta si hace falta. Devuelve True si la tele está encendida y lista."""
        if self.link and self.link.ws.alive():
            return True
        self._disconnect()
        link = None
        try:
            link = self._register(self._find(), self.saved["key"])
            if self._is_on(link):
                self.link, link = link, None
                self._ready()
                return True
        except NotPaired:
            raise
        except (OSError, TVError) as exc:
            logging.info("Tele: %r", exc)
        finally:
            if link:
                link.close()
        return False

    def _find(self):
        """La dirección guardada o, si el router le dio otra a la tele, la nueva."""
        host, uuid = self.saved["host"], self.saved.get("uuid")
        if _port_open(host):
            return host
        for tv in _ssdp(self.addresses(), 1.2) if uuid else []:
            with _quiet():
                link = Link(tv["host"], 2)
                try:
                    if _hello(link).get("deviceUUID") == uuid:
                        return tv["host"]
                finally:
                    link.close()
        raise OSError("la tele no responde")

    def _use(self, action):
        """Ejecuta una orden; si la conexión se había caído, reconecta y prueba una vez más."""
        if not self.saved.get("key"):
            raise TVError("Primero vincula la tele.")
        for attempt in (1, 2):
            if not self._connect():
                self.step = "off"
                raise TVError("La tele está apagada o fuera de la red.")
            try:
                return action(self.link)
            except OSError:
                self._disconnect()
                if attempt == 2:
                    raise

    def _button(self, name):
        if not re.fullmatch(r"[A-Z0-9_]{1,20}", str(name)):
            raise ValueError("botón desconocido")
        self._use(lambda link: link.pointer(type="button", name=name))

    def _point(self, value):
        kind, x, y = value
        fields = {"move": {"dx": x, "dy": y, "down": 0}, "scroll": {"dx": x, "dy": y}, "click": {}}[kind]
        self._use(lambda link: link.pointer(type=kind, **fields))

    def _app(self, name):
        self._use(lambda link: link.request("system.launcher/launch", {"id": str(name)}))

    def _type(self, text):
        def send(link):
            link.request("com.webos.service.ime/insertText", {"text": str(text)[:500], "replace": 0})
            link.request("com.webos.service.ime/sendEnterKey")
        self._use(send)

    def _off(self):
        if self._connect() and self._is_on(self.link):  # apagada, esta orden puede encender algunos modelos
            self.link.ask("request", "system/turnOff", wait=False)
            time.sleep(0.5)
        self._disconnect()
        self._show("off")

    def _on(self):
        if not self.saved.get("macs"):
            raise TVError("Para encenderla desde aquí, primero vincúlala con la tele encendida.")
        self._show("waking")
        end = time.monotonic() + WAKE_WAIT
        while time.monotonic() < end:
            for mac in self.saved["macs"]:
                wake(mac, self.addresses(), self.saved["host"])
            time.sleep(2)
            if self._connect():
                return
        self._show("off", "La tele no encendió. Para que se pueda, en los ajustes de la tele tiene que estar "
                          "activado «Encender mediante WiFi».")


class _Rejected(Exception):
    """La tele rechazó la identificación antes de mostrar nada en pantalla."""


class _ignore:
    """Datos que no todos los modelos entregan: si faltan, se sigue sin ellos."""

    def __enter__(self):
        return self

    def __exit__(self, kind, exc, _):
        if kind and issubclass(kind, (TVError, KeyError, TypeError, socket.timeout)):
            logging.info("La tele no entregó un dato: %r", exc)
            return True
        return False


# --- Buscar en la red ------------------------------------------------------------------
def discover(addresses):
    """[{host, name}] de las teles LG de la casa."""
    with ThreadPoolExecutor(2) as pool:
        asked, scanned = pool.submit(_ssdp, addresses), pool.submit(_scan, addresses)
        found = {tv["host"]: tv for tv in scanned.result() + asked.result()}
    return sorted(found.values(), key=lambda tv: tv["host"])


def _udp(address):
    """Para preguntar en la red desde una de las conexiones del PC.

    Usa el puerto que ya tiene permiso en el cortafuegos: con otro, Windows mostraría su aviso
    y bloquearía el programa entero, también para el celular.
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((address, DEFAULT_PORT))
    except OSError:
        sock.close()
        raise
    return sock


def _ssdp(addresses, seconds=3.0):
    """Pregunta por la red «¿hay teles LG?» desde cada conexión del PC."""
    message = (f"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\n"
               f"MX: 1\r\nST: {SEARCH_TYPE}\r\n\r\n").encode()
    socks, found = [], {}
    for address in addresses:
        with _quiet():
            socks.append(_udp(address))
            socks[-1].setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            socks[-1].setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
    end, resend = time.monotonic() + seconds, 0.0
    try:
        while socks and time.monotonic() < end:
            if time.monotonic() >= resend:
                resend = time.monotonic() + 1
                for sock in socks:
                    with _quiet():
                        sock.sendto(message, ("239.255.255.250", 1900))
            for sock in select.select(socks, [], [], 0.2)[0]:
                with _quiet():
                    data, (host, _) = sock.recvfrom(4096)
                    text = data.decode("utf-8", "replace")
                    if host not in found and SEARCH_TYPE in text:
                        found[host] = {"host": host, "name": _name(host, text)}
    finally:
        for sock in socks:
            sock.close()
    return list(found.values())


def _name(host, answer):
    """Nombre de la tele según su respuesta (o según la ficha que publica)."""
    headers = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in answer.splitlines())}
    if headers.get("dlnadevicename.lge.com"):
        return unquote(headers["dlnadevicename.lge.com"])
    location = headers.get("location", "")
    if urlsplit(location).hostname == host:
        with _quiet():
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(location, timeout=1.5) as reply:
                match = re.search(r"<friendlyName>([^<]{1,80})", reply.read(65536).decode("utf-8", "replace"))
                if match:
                    return match[1].strip()
    return "Tele LG"


def _scan(addresses):
    """Prueba cada dirección de la casa, por si el router no deja pasar la búsqueda anterior."""
    own = set(addresses)
    hosts = {f"{a.rsplit('.', 1)[0]}.{n}" for a in addresses for n in range(1, 255)} - own
    with ThreadPoolExecutor(96) as pool:
        return [tv for tv in pool.map(_probe, sorted(hosts)) if tv]


def _probe(host):
    if _port_open(host):
        with _quiet():
            link = Link(host, 2)
            try:
                if _hello(link):
                    return {"host": host, "name": "Tele LG"}
            finally:
                link.close()
    return None


def _hello(link):
    """Cómo se presenta la tele ({"deviceUUID", "deviceOS"…}); vacío si no contesta."""
    try:
        return link.ask("hello", timeout=2).get("payload") or {}
    except socket.timeout:
        return {}


def _port_open(host):
    for port in (3001, 3000):
        with _quiet():
            socket.create_connection((host, port), 0.7).close()
            return True
    return False


def wake(mac, addresses, host):
    """Señal de encendido (Wake-on-LAN) por todas las conexiones del PC."""
    packet = b"\xff" * 6 + bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", mac)) * 16
    for address in addresses:
        with _quiet(), _udp(address) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for target in ("255.255.255.255", address.rsplit(".", 1)[0] + ".255", host):
                with _quiet():
                    sock.sendto(packet, (target, 9))


class _quiet:
    """Los fallos de red al buscar son normales: se ignoran."""

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        return bool(kind) and issubclass(kind, (OSError, ValueError))
