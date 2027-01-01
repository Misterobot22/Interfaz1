"""Contesta por el nombre del PC («mipc.local») cuando lo busca un Android.

El router le puede cambiar el número al PC, pero su nombre es siempre el mismo. Windows escucha
la pregunta de un Android, pero le contesta a toda la red en vez de a quien preguntó, como pide
la norma (RFC 6762, sección 6.7), y el celular nunca se entera. Los iPhone preguntan de otra
forma, y a esos ya les contesta bien Windows.
"""
import logging
import select
import socket
import struct
import threading
import time

PORT = 5353
GROUP, GROUP6 = "224.0.0.251", "ff02::fb"
A = 1


def answer(query, name, ip):
    """La respuesta a `query`, o None si no es una pregunta por `name`.

    Si pregunta por otra cosa que no sea la IP, le dice que no hay, para que no se quede esperando.
    """
    if len(query) < 12 or query[2] & 0xF8 or query[4:6] != b"\0\1":
        return None  # no es una pregunta, o trae varias
    labels, at = [], 12
    while at < len(query) and query[at]:
        labels.append(query[at + 1:at + 1 + query[at]])
        at += 1 + query[at]
    end = at + 5
    if end > len(query) or b".".join(labels).lower() != name:
        return None
    kind, place = struct.unpack(">2H", query[at + 1:end])
    if place & 0x7FFF != 1 or (kind == A and not ip):
        return None
    record = struct.pack(">3HIH", 0xC00C, A, 1, 10, 4) + socket.inet_aton(ip) if kind == A else b""
    return query[:2] + struct.pack(">5H", 0x8400, 1, 1 if record else 0, 0, 0) + query[12:end] + record


def towards(host):
    """La IP de este PC en la red donde está `host`."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((host, PORT))  # no envía nada
        return sock.getsockname()[0]


class Responder(threading.Thread):
    """`adapters` y `is_local` vienen del servidor: las redes de este PC, y a quién se atiende."""

    def __init__(self, name, adapters, is_local):
        super().__init__(daemon=True, name="mdns")
        try:
            self.wanted = f"{name}.local".lower().encode("idna")  # con tildes, como lo escribe el navegador
        except UnicodeError:
            self.wanted = None  # un nombre que no sirve como dirección
        self.adapters = adapters
        self.is_local = is_local

    def run(self):
        told = False
        while True:
            sockets = []
            try:
                places = self._places()
                sockets = [self._open(places), *self._open6()]
                # Cada tanto se abre de nuevo: al dormir el PC o cambiar de red, Windows puede olvidar
                # que estábamos escuchando. Usa la hora del reloj, que avanza mientras el PC duerme.
                until = time.time() + 60
                while time.time() < until and self._places() == places:
                    for sock in select.select(sockets, [], [], 5)[0]:
                        self._attend(sock)
            except Exception as exc:
                if not told:
                    told = True
                    logging.info("No se puede contestar por el nombre del PC: %r", exc)
                time.sleep(30)
            finally:
                for sock in sockets:
                    sock.close()

    def _places(self):
        return sorted({ip for ip, *_ in self.adapters()}) or ["0.0.0.0"]

    @staticmethod
    def _open(places):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Windows también escucha ahí
        sock.bind(("", PORT))
        for ip in places:
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(ip))
            except OSError:
                pass  # una red desconectada
        return sock

    @staticmethod
    def _open6():
        """Por IPv6 solo se pregunta la dirección IPv6, que no usamos."""
        try:
            sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
        except OSError:
            return []
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.bind(("::", PORT))
        except OSError:
            sock.close()
            return []
        for index, _ in socket.if_nameindex():
            try:
                sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_JOIN_GROUP,
                                socket.inet_pton(socket.AF_INET6, GROUP6) + struct.pack("@I", index))
            except OSError:
                pass
        return [sock]

    def _attend(self, sock):
        try:
            query, who = sock.recvfrom(9000)
            if who[1] == PORT or not self.is_local(who[0]):
                return  # quien pregunta desde ese mismo puerto (un iPhone) escucha la respuesta de Windows
            reply = answer(query, self.wanted, towards(who[0]) if sock.family == socket.AF_INET else None)
            if reply:
                sock.sendto(reply, who)
        except OSError:
            time.sleep(0.05)  # el celular dejó de esperar, o se cortó la red
