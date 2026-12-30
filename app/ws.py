"""WebSocket (RFC 6455) usando solo la librería estándar.

Lo usan las dos puntas: el servidor que atiende al celular y el cliente que habla
con la tele LG.
"""
import base64
import contextlib
import hashlib
import os
import select
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlsplit

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
SEND_TIMEOUT = 4.0  # si la otra punta no recibe nada en este tiempo, se da por perdida
TEXT, BINARY, CLOSE, PING, PONG = 0x1, 0x2, 0x8, 0x9, 0xA


class Closed(ConnectionError):
    """La conexión se cerró."""


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key.strip() + GUID).encode()).digest()).decode()


def _mask(data, key):
    if not data:
        return b""
    full = (key * (len(data) // 4 + 1))[: len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(full, "big")).to_bytes(len(data), "big")


class WebSocket:
    """Envía y recibe mensajes de texto por un socket que ya hizo el saludo HTTP.

    Un hilo puede estar en recv() mientras otros llaman a send().
    """

    def __init__(self, sock, client, pending=b"", max_message=4 * 1024 * 1024):
        self.sock = sock
        self.closed = False
        self._client = client  # los clientes enmascaran lo que envían
        self._max = max_message
        self._buf = bytearray(pending)
        self._parts = None
        self._lock = threading.Lock()
        self._tls = isinstance(sock, ssl.SSLSocket)
        sock.setblocking(False)

    # --- enviar -----------------------------------------------------------
    def send(self, text):
        self._send_frame(TEXT, text.encode("utf-8"))

    def ping(self):
        self._send_frame(PING, b"")

    def _send_frame(self, opcode, payload):
        size, flag = len(payload), 0x80 if self._client else 0
        if size < 126:
            head = struct.pack(">BB", 0x80 | opcode, flag | size)
        elif size < 65536:
            head = struct.pack(">BBH", 0x80 | opcode, flag | 126, size)
        else:
            head = struct.pack(">BBQ", 0x80 | opcode, flag | 127, size)
        if self._client:
            key = os.urandom(4)
            head, payload = head + key, _mask(payload, key)
        with self._lock:
            if self.closed:
                raise Closed("conexión cerrada")
            try:
                self._write(memoryview(head + payload))
            except (OSError, ValueError) as exc:  # ValueError: otro hilo cerró el socket
                self._drop()
                raise Closed(str(exc)) from exc

    def _write(self, data):
        deadline = time.monotonic() + SEND_TIMEOUT
        while data:
            try:
                data = data[self.sock.send(data):]
            except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
                if not select.select([], [self.sock], [], max(0.0, deadline - time.monotonic()))[1]:
                    raise OSError("la otra punta dejó de responder")

    # --- recibir ----------------------------------------------------------
    def recv(self, timeout=None):
        """Devuelve el siguiente mensaje. Lanza socket.timeout (se puede reintentar) o Closed."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            frame = self._parse()
            if frame is None:
                self._fill(deadline)
                continue
            fin, opcode, payload = frame
            if opcode == PING:
                self._send_frame(PONG, payload[:125])
            elif opcode == CLOSE:
                self.close()
                raise Closed("la otra punta cerró la conexión")
            elif opcode in (TEXT, BINARY, 0):
                if (opcode == 0) == (self._parts is None):
                    self._fail("fragmento fuera de orden")
                if opcode:
                    self._parts = []
                self._parts.append(payload)
                if sum(map(len, self._parts)) > self._max:
                    self._fail("mensaje demasiado grande")
                if fin:
                    data, self._parts = b"".join(self._parts), None
                    return data.decode("utf-8", "replace")
            elif opcode != PONG:
                self._fail("tipo de mensaje desconocido")

    def _parse(self):
        """Saca un mensaje completo del búfer, o None si aún falta. No consume a medias."""
        buf = self._buf
        if len(buf) < 2:
            return None
        size, pos = buf[1] & 0x7F, 2
        if size == 126:
            if len(buf) < 4:
                return None
            size, pos = struct.unpack_from(">H", buf, 2)[0], 4
        elif size == 127:
            if len(buf) < 10:
                return None
            size, pos = struct.unpack_from(">Q", buf, 2)[0], 10
        masked = bool(buf[1] & 0x80)
        if buf[0] & 0x70 or masked == self._client:
            self._fail("mensaje mal formado")
        if size > self._max:
            self._fail("mensaje demasiado grande")
        end = pos + (4 if masked else 0) + size
        if len(buf) < end:
            return None
        payload = bytes(buf[end - size:end])
        if masked:
            payload = _mask(payload, bytes(buf[pos:pos + 4]))
        fin, opcode = bool(buf[0] & 0x80), buf[0] & 0x0F
        del buf[:end]
        return fin, opcode, payload

    def _fill(self, deadline):
        if self.closed:
            raise Closed("conexión cerrada")
        try:
            if not (self._tls and self.sock.pending()):
                wait = None if deadline is None else max(0.0, deadline - time.monotonic())
                if not select.select([self.sock], [], [], wait)[0]:
                    raise socket.timeout("sin mensajes")
            with self._lock if self._tls else contextlib.nullcontext():
                data = self.sock.recv(65536)  # OpenSSL no permite leer y escribir a la vez
        except (BlockingIOError, ssl.SSLWantReadError, ssl.SSLWantWriteError):
            return  # aún no llega un trozo completo
        except socket.timeout:
            raise
        except (OSError, ValueError) as exc:
            self._drop()
            raise Closed(str(exc)) from exc
        if not data:
            self._drop()
            raise Closed("la otra punta cerró la conexión")
        self._buf += data

    def alive(self):
        """Revisa sin esperar si la otra punta sigue ahí (descarta lo que haya llegado)."""
        try:
            while True:
                self.recv(timeout=0)
        except socket.timeout:
            return True
        except Closed:
            return False

    # --- cerrar -----------------------------------------------------------
    def close(self):
        if not self.closed:
            try:
                self._send_frame(CLOSE, struct.pack(">H", 1000))
            except Closed:
                pass
            self._drop()

    def _fail(self, reason):
        self.close()
        raise Closed(reason)

    def _drop(self):
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


def connect(url, timeout=5.0):
    """Abre una conexión como cliente. Acepta certificados propios (los usa la tele)."""
    parts = urlsplit(url)
    secure = parts.scheme == "wss"
    port = parts.port or (443 if secure else 80)
    sock = socket.create_connection((parts.hostname, port), timeout)
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if secure:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            with contextlib.suppress(ssl.SSLError):
                context.set_ciphers("DEFAULT:@SECLEVEL=0")  # teles antiguas usan cifrados viejos
            sock = context.wrap_socket(sock, server_hostname=parts.hostname)
        key = base64.b64encode(os.urandom(16)).decode()
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        sock.sendall((
            f"GET {path} HTTP/1.1\r\nHost: {parts.hostname}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk or len(data) > 65536:
                raise Closed("respuesta inesperada al conectar")
            data += chunk
        head, rest = data.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        headers = {k.strip().lower(): v.strip() for k, _, v in (ln.partition(":") for ln in lines[1:])}
        if " 101" not in lines[0] or headers.get("sec-websocket-accept") != accept_key(key):
            raise Closed(f"no aceptó la conexión ({lines[0]})")
        return WebSocket(sock, client=True, pending=rest)
    except BaseException:
        sock.close()
        raise
