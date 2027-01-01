"""Conexión, acceso y órdenes del servidor:  python -m unittest tests/test_servidor.py"""
import json
import logging
import os
import socket
import ssl
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
logging.disable(logging.CRITICAL)

import mdns  # noqa: E402
import server  # noqa: E402
import simulated  # noqa: E402
import ws  # noqa: E402
from config import Config  # noqa: E402


class Celular:
    """Un celular escrito en Python, para probar el servidor sin navegador."""

    def __init__(self, port, page="p1"):
        self.ws, self.page, self.n = ws.connect(f"ws://127.0.0.1:{port}/ws"), page, 0
        self.hello = self.get("hello")

    def get(self, kind, seconds=3):
        end = time.time() + seconds
        while True:
            message = json.loads(self.ws.recv(max(0, end - time.time())))
            if message["t"] == kind:
                return message

    def send(self, **message):
        self.ws.send(json.dumps(message))

    def enter(self, key):
        self.send(t="auth", page=self.page, nonce="abcd", mac=server.proof(key, "celular", self.hello["nonce"], "abcd"))
        return self

    def do(self, what, /, n=None, **args):
        self.n = n or self.n + 1
        self.send(t="do", n=self.n, do=what, **args)
        return self.get("ack")


class ServidorTest(unittest.TestCase):
    def setUp(self):
        self.config = Config(tempfile.mkdtemp())
        self.app = server.App(self.config, simulated, simulated.Media())
        handler = type("H", (server.Handler,), {"app": self.app})
        self.http = server.Server(("127.0.0.1", 0), handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()
        simulated.done.clear()

    def tearDown(self):
        for phone in list(self.app.phones):
            phone.ws.close()
        self.http.shutdown()
        self.http.server_close()

    def connect(self, page="p1"):
        phone = Celular(self.port, page).enter(self.config["key"])
        self.assertEqual(phone.get("ok")["mac"], server.proof(self.config["key"], "pc", phone.hello["nonce"], "abcd"))
        return phone

    def http_get(self, path, **headers):
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}",
                                         headers={k.replace("_", "-"): v for k, v in headers.items()})
        try:
            with urllib.request.urlopen(request, timeout=3) as reply:
                return reply.status, reply.read(), reply.headers
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), exc.headers

    # --- acceso ---
    def test_sin_clave_no_se_puede_hacer_nada(self):
        phone = Celular(self.port)
        phone.send(t="do", n=1, do="key", key="f")
        phone.send(t="m", x=50, y=50)
        phone.enter("clave-inventada")
        self.assertTrue(phone.get("denied")["forget"])
        self.assertEqual(simulated.done, [])

    def test_repetir_un_acceso_grabado_no_sirve(self):
        first = Celular(self.port)
        mac = server.proof(self.config["key"], "celular", first.hello["nonce"], "abcd")
        second = Celular(self.port)
        second.send(t="auth", page="x", nonce="abcd", mac=mac)
        self.assertIn("vinculado", second.get("denied")["error"])

    def test_pin(self):
        phone = Celular(self.port)
        phone.send(t="pin", pin="no")
        self.assertEqual(phone.get("denied")["error"], "PIN incorrecto")
        phone.send(t="pin", pin=self.config["pin"])
        self.assertEqual(phone.get("key")["key"], self.config["key"])

    def test_adivinar_el_pin_se_frena_para_todos(self):
        for _ in range(5):
            phone = Celular(self.port)
            phone.send(t="pin", pin="000")
            phone.get("denied")
        other = Celular(self.port)
        other.send(t="pin", pin=self.config["pin"])
        self.assertIn("Espera", other.get("denied")["error"])
        self.connect()  # los celulares ya vinculados siguen entrando

    def test_la_tele_tambien_se_busca_en_un_cable_directo(self):
        redes = [("192.168.1.10", "Realtek Wi-Fi", True, True), ("192.168.137.1", "Realtek Ethernet", False, False),
                 ("172.20.0.1", "Hyper-V Virtual Ethernet Adapter", False, False)]
        with mock.patch.object(simulated, "adapters", lambda: redes):
            self.assertEqual(self.app.addresses(), ["192.168.1.10"])  # la que usan los celulares
            self.assertEqual(self.app.tv.addresses(), ["192.168.1.10", "192.168.137.1"])

    def test_el_celular_se_entera_de_la_direccion_que_le_funciono(self):
        vpn = [("10.8.0.2", "Ethernet", True, False)]  # el PC cree que su dirección es otra
        with mock.patch.object(simulated, "adapters", lambda: vpn):
            self.assertEqual(json.loads(self.http_get("/ping")[1])["ips"], ["127.0.0.1", "10.8.0.2"])
            phone = Celular(self.port).enter(self.config["key"])
            self.assertEqual(phone.get("ok")["ips"], ["127.0.0.1", "10.8.0.2"])

    def test_el_panel_solo_se_ve_desde_este_pc(self):
        self.assertEqual(self.http_get("/pc/info")[0], 200)
        self.assertEqual(self.http_get("/pc/info", Host="pagina-mala.com")[0], 404)
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}/pc/unlink", method="POST")
        with self.assertRaises(urllib.error.HTTPError):  # sin el encabezado propio del panel
            urllib.request.urlopen(request, timeout=3)
        for path in ("/", "/ping?n=1", "/config.json", "/../config.json", "/static/index.html"):
            self.assertNotIn(self.config["key"].encode(), self.http_get(path)[1])

    def test_solo_atiende_a_la_red_de_la_casa(self):
        for address in ("192.168.1.8", "10.1.2.3", "172.16.0.9", "127.0.0.1", "169.254.3.3"):
            self.assertTrue(server.is_local(address))
        for address in ("8.8.8.8", "200.1.2.3", "172.32.0.1", "algo"):
            self.assertFalse(server.is_local(address))

    def test_la_pagina_queda_guardada_y_no_lleva_secretos(self):
        code, body, headers = self.http_get("/")
        self.assertEqual(code, 200)
        self.assertIn("max-age=31536000", headers["Cache-Control"])
        self.assertIn(f"const UI = '{self.app.ui}'".encode(), body)

    # --- órdenes ---
    def test_un_intento_con_https_se_corta_al_tiro(self):
        start = time.time()
        with self.assertRaises(OSError), socket.create_connection(("127.0.0.1", self.port), timeout=3) as plain:
            ssl._create_unverified_context().wrap_socket(plain)
        self.assertLess(time.time() - start, 0.5)

    def test_una_orden_repetida_se_ejecuta_una_vez(self):
        phone = self.connect("pagina")
        phone.do("key", n=7, key="f")
        again = self.connect("pagina")  # se cortó antes de la confirmación y el celular la reenvía
        again.do("key", n=7, key="f")
        again.do("key", n=8, key="esc")
        time.sleep(0.1)
        self.assertEqual(simulated.done, [("press", "f"), ("press", "esc")])

    def test_ordenes_mal_hechas_no_botan_la_conexion(self):
        phone = self.connect()
        for what, args in (("key", {"key": "rm -rf"}), ("key", {}), ("volume", {"level": "x"}), ("nada", {}),
                           ("button", {"button": "otro"}), ("tv", {"action": "_work"}), ("open", {"what": ""}),
                           ("power", {"action": "x"}), ("key", {"key": "f", "otro": 1})):
            phone.do(what, **args)
            self.assertTrue(phone.get("say")["bad"], (what, args))
        phone.do("key", key="ctrl+shift+t")
        time.sleep(0.1)
        self.assertEqual(simulated.done, [("press", "ctrl+shift+t")])

    def test_netflix_se_adelanta_con_flechas(self):
        pc, player = self.app.pc, self.app.pc.player
        pc.media("jump", 10)
        self.assertEqual(simulated.done[-1][0], "seek")
        real = player.now
        player.now = lambda: {**real(), "title": "Netflix"}
        pc.media("jump", -10)
        self.assertEqual(simulated.done[-1], ("press", "left"))
        self.assertFalse(pc.state()["media"]["seek"])

    def test_sin_control_directo_usa_las_teclas(self):
        pc = self.app.pc
        pc.player.toggle = pc.player.now = lambda: None
        pc.player.skip = pc.player.jump = lambda _: False
        for action, key in (("toggle", "play_pause"), ("next", "next"), ("prev", "prev")):
            pc.media(action)
            self.assertEqual(simulated.done[-1], ("press", key))
        pc.media("jump", 10)
        self.assertEqual(simulated.done[-1], ("press", "right"))
        self.assertIsNone(pc.state()["media"])

    def test_apagado_programado(self):
        pc = self.app.pc
        pc.power("timer", 30)
        self.assertAlmostEqual(pc.state()["timer"], 1800, delta=2)
        pc.sleep_at = time.time() - 1
        pc.tick()
        self.assertIn(("shutdown", 15), simulated.done)
        self.assertIsNotNone(pc.state()["closing"])
        pc.power("cancel")
        self.assertIn(("cancel_shutdown",), simulated.done)
        self.assertIsNone(pc.state()["closing"])

    def test_si_windows_no_deja_apagar_el_celular_lo_dice(self):
        def refuse(_):
            raise OSError("Windows no quiso: acceso denegado")
        original, simulated.shutdown = simulated.shutdown, refuse
        self.addCleanup(setattr, simulated, "shutdown", original)
        phone = self.connect()
        phone.do("power", action="shutdown")
        self.assertIn("acceso denegado", phone.get("say")["text"])
        self.assertIsNone(self.app.pc.state()["closing"])

    # --- conexión ---
    def test_responde_rapido(self):
        phone = self.connect()
        times = []
        for _ in range(100):
            start = time.perf_counter()
            phone.do("key", key="f")
            times.append(time.perf_counter() - start)
        self.assertLess(sorted(times)[50], 0.005, "cada orden debería tardar menos de 5 ms en el mismo PC")

    def test_si_el_audio_de_windows_se_pega_los_botones_siguen(self):
        stuck = threading.Event()
        self.addCleanup(stuck.set)
        self.app.pc.player.now = stuck.wait  # no contesta nunca
        threading.Thread(target=self.app.tick, daemon=True).start()
        phone = self.connect()
        time.sleep(1.2)
        phone.do("key", key="f")
        phone.send(t="ping")
        phone.get("pong")
        self.assertIn(("press", "f"), simulated.done)

    def test_mensajes_largos_partidos_y_basura(self):
        phone = self.connect()
        phone.do("type", text="á" * 1500)
        time.sleep(0.05)
        self.assertEqual(simulated.done[-1], ("type_text", "á" * 1500))
        # Un mensaje partido en tres trozos, con un ping en medio
        text = json.dumps({"t": "do", "n": 50, "do": "key", "key": "c"}).encode()
        send = phone.ws.sock.sendall
        phone.ws.sock.setblocking(True)

        def frame(first, data):
            return struct.pack(">BB", first, 0x80 | len(data)) + b"\0\0\0\0" + data

        for piece in (frame(0x01, text[:10]), frame(0x89, b"hola"), frame(0x00, text[10:20]), frame(0x80, text[20:])):
            for i in range(0, len(piece), 3):  # y además llega de a poquitos bytes
                send(piece[i:i + 3])
                time.sleep(0.001)
        phone.ws.sock.setblocking(False)
        phone.get("ack")
        time.sleep(0.05)
        self.assertEqual(simulated.done[-1], ("press", "c"))
        for garbage in (os.urandom(400), b"\x81\xff" + b"\xff" * 12, b"\x81\x05hola!", b"\x81\x82\0\0\0\0[]"):
            bad = self.connect("malo")
            bad.ws.sock.setblocking(True)
            bad.ws.sock.sendall(garbage)
            with self.assertRaises(ws.Closed):
                while True:
                    bad.ws.recv(3)
        self.connect().do("key", key="f")

    def test_celular_que_desaparece_no_afecta_a_los_demas(self):
        lost, phone = self.connect("a"), self.connect("b")
        lost.do("button", button="left", action="down")
        lost.ws.sock.shutdown(socket.SHUT_RDWR)
        time.sleep(0.2)
        self.assertEqual(simulated.done[-1], ("button", "left", "up"))
        self.assertEqual(len(self.app.phones), 1)
        phone.do("key", key="f")

    def test_la_configuracion_sobrevive(self):
        folder = self.config.path.parent
        self.config.update(tv={"host": "1.2.3.4"})
        again = Config(folder)
        self.assertEqual((again["key"], again["pin"], again["tv"]), (self.config["key"], self.config["pin"], {"host": "1.2.3.4"}))
        self.config.path.write_text("{roto", encoding="utf-8")
        self.assertTrue(Config(folder)["key"])


class NombreTest(unittest.TestCase):
    """Un Android pregunta «¿dónde está mipc.local?»"""

    @staticmethod
    def ask(name="MiPC", kind=1, flags=0, count=1, extra=b""):
        labels = b"".join(bytes([len(part)]) + part.encode() for part in (name, "local"))
        return struct.pack(">6H", 77, flags, count, 0, 0, 0) + labels + struct.pack(">BHH", 0, kind, 1) + extra

    def test_le_dice_donde_esta(self):
        query = self.ask()
        reply = mdns.answer(query, b"mipc.local", "192.168.1.10")
        self.assertEqual(struct.unpack(">6H", reply[:12]), (77, 0x8400, 1, 1, 0, 0))
        self.assertEqual(reply[12:len(query)], query[12:])  # repite la pregunta, como pide la norma
        self.assertEqual(reply[len(query):], struct.pack(">3HIH", 0xC00C, 1, 1, 10, 4) + bytes([192, 168, 1, 10]))

    def test_no_lo_deja_esperando_la_direccion_ipv6(self):
        for query in (self.ask(kind=28), self.ask(kind=65)):
            self.assertEqual(mdns.answer(query, b"mipc.local", None),
                             struct.pack(">6H", 77, 0x8400, 1, 0, 0, 0) + query[12:])

    def test_no_contesta_lo_que_no_le_preguntan(self):
        for query in (self.ask("otro"), self.ask("mipc2"), self.ask(flags=0x8400), self.ask(count=2), self.ask()[:-3],
                      self.ask()[:20], b"", b"\0" * 12, self.ask()[:12] + b"\xff" * 30):
            self.assertIsNone(mdns.answer(query, b"mipc.local", "192.168.1.10"), query)

    def test_sirve_con_cualquier_nombre_de_pc(self):
        for name, wanted in (("Ñandú", b"xn--and-6ma2c.local"), ("x" * 80, None), ("", None)):
            self.assertEqual(mdns.Responder(name, lambda: [], server.is_local).wanted, wanted)

    def test_contesta_solo_a_quien_pregunta_directo_y_desde_la_casa(self):
        responder = mdns.Responder("MiPC", lambda: [], server.is_local)
        for who, replies in ((("192.168.1.23", 40000), 1), (("192.168.1.23", 5353), 0), (("200.1.2.3", 40000), 0)):
            sock = mock.Mock(family=socket.AF_INET, recvfrom=lambda _: (self.ask(), who))
            with mock.patch.object(mdns, "towards", lambda host: "192.168.1.10"):
                responder._attend(sock)
            self.assertEqual(sock.sendto.call_count, replies, who)


if __name__ == "__main__":
    unittest.main()
