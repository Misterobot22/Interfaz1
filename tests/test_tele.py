"""Prueba el módulo de la tele contra una LG falsa:  python -m unittest tests/test_tele.py"""
import logging
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app"), str(HERE)]
logging.disable(logging.CRITICAL)

import tv  # noqa: E402
from config import Config  # noqa: E402
from tele_falsa import CODE, FakeTV  # noqa: E402

HOST = "127.0.0.50"


class TeleTest(unittest.TestCase):
    def setUp(self):
        self.config = Config(tempfile.mkdtemp())
        self.fake = None

    def tearDown(self):
        if self.fake:
            self.fake.cut()
            self.fake.stop()
            time.sleep(0.2)

    def start(self, model="pin", **kw):
        self.fake = FakeTV(HOST, model, **kw)
        return self.remote()

    def remote(self):
        self.tv = tv.TV(self.config, lambda: None, lambda: ["127.0.0.1"], lambda host: "de:ad:be:ef:00:01")
        return self.tv

    def until(self, check, seconds=6):
        end = time.time() + seconds
        while time.time() < end:
            if check():
                return
            time.sleep(0.02)
        self.fail(f"no ocurrió; estado: {self.tv.state()} registro: {self.fake and self.fake.log[-4:]}")

    def step(self, name, seconds=6):
        self.until(lambda: self.tv.step == name, seconds)

    def got(self, **fields):
        return [m for m in self.fake.log if all(m.get(k) == v for k, v in fields.items())]

    def pair(self):
        self.tv.do("pair", HOST)
        self.step("code")
        self.tv.do("code", "1234 5678")
        self.step("ready")

    def test_vincular_con_codigo_y_usar(self):
        self.start()
        self.pair()
        state = self.tv.state()
        self.assertEqual(state["name"], "LG OLED55C8PLA")
        self.assertIn({"id": "netflix", "name": "Netflix"}, state["apps"])
        self.assertEqual(self.config.get("tv")["macs"], ["aa:bb:cc:00:11:22", "aa:bb:cc:33:44:55"])
        for name in ("VOLUMEUP", "HOME", "ENTER"):
            self.tv.do("button", name)
        self.until(lambda: [m["name"] for m in self.got(type="button")] == ["VOLUMEUP", "HOME", "ENTER"])
        self.tv.point("move", 12, -5)
        self.tv.point("click")
        self.until(lambda: self.got(type="click"))
        self.assertEqual(self.got(type="move")[0], {"type": "move", "dx": "12", "dy": "-5", "down": "0"})
        self.tv.do("app", "netflix")
        self.until(lambda: self.got(uri="system.launcher/launch", datos={"id": "netflix"}))
        self.tv.do("type", "la casa de papel")
        self.until(lambda: self.got(uri="com.webos.service.ime/sendEnterKey"))
        self.assertEqual(self.got(uri="com.webos.service.ime/insertText")[0]["datos"]["text"], "la casa de papel")

    def test_codigo_equivocado_y_reintento(self):
        self.start()
        self.tv.do("pair", HOST)
        self.step("code")
        self.tv.do("code", "99999999")
        self.until(lambda: self.tv.step == "none" and self.tv.error)
        self.assertIn("no aceptó", self.tv.error)
        self.pair()

    def test_cancelar(self):
        self.start()
        self.tv.do("pair", HOST)
        self.step("code")
        self.tv.do("cancel")
        self.step("none")

    def test_modelo_nuevo_que_rechaza_la_firma(self):
        self.start("nueva")
        self.pair()
        self.assertTrue(self.config.get("tv")["unsigned"])
        self.fake.log.clear()
        self.remote().do("open")  # como si el PC se hubiera reiniciado
        self.step("ready")
        self.assertEqual(len(self.got(tipo="register")), 1, "debe recordar que este modelo no usa firma")

    def test_modelo_antiguo_que_pide_aceptar(self):
        self.start("antigua")
        self.tv.do("pair", HOST)
        self.step("prompt")
        self.fake.accept.set()
        self.step("ready")
        self.tv.do("button", "MUTE")
        self.until(lambda: self.got(type="button", name="MUTE"))

    def test_reconecta_sola_y_nota_si_se_apaga(self):
        self.start()
        self.pair()
        self.fake.cut()
        time.sleep(0.2)
        self.tv.do("button", "PAUSE")
        self.until(lambda: self.got(type="button", name="PAUSE"))
        self.assertEqual(len(self.fake.keys), 1, "no debe pedir vincular de nuevo")
        self.fake.cut()
        self.fake.stop()
        time.sleep(0.3)
        self.tv.do("button", "PAUSE")
        self.step("off", 8)
        self.assertIn("apagada", self.tv.error)
        self.fake = FakeTV(HOST)
        self.fake.keys.add("clave-1")
        self.tv.do("open")
        self.step("ready")

    def test_tele_en_reposo_cuenta_como_apagada_y_se_enciende(self):
        self.start()
        self.pair()
        self.tv.do("off")
        self.step("off")
        self.assertTrue(self.got(uri="system/turnOff"))
        self.fake.state = "Active Standby"
        self.fake.log.clear()
        self.tv.do("open")
        time.sleep(1)
        self.assertEqual(self.tv.step, "off")
        self.tv.do("off")
        time.sleep(0.6)
        self.assertFalse(self.got(uri="system/turnOff"), "apagarla estando apagada la encendería")
        listener = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            listener.bind((HOST, 9))
        except PermissionError:
            listener.close()
            listener = None
        self.tv.do("on")
        self.step("waking")
        if listener:
            listener.settimeout(3)
            packet = listener.recv(200)
            listener.close()
            self.assertEqual(packet, b"\xff" * 6 + bytes.fromhex("aabbcc001122") * 16)
        self.fake.state = "Active"
        self.step("ready", 8)

    def test_si_la_tele_olvida_el_pc_pide_vincular(self):
        self.start()
        self.pair()
        self.fake.keys.clear()
        self.fake.cut()
        time.sleep(0.2)
        self.tv.do("open")
        self.step("none")
        self.assertIn("vincularla otra vez", self.tv.error)

    def test_la_encuentra_en_la_red(self):
        self.start()
        self.tv.do("search")
        self.step("searching")
        self.step("none", 20)
        self.assertEqual(self.tv.state()["found"], [{"host": HOST, "name": "Tele LG"}])

    def test_direccion_mal_escrita(self):
        self.remote().do("pair", "hola")
        self.until(lambda: self.tv.error)
        self.assertIn("192.168.1.50", self.tv.error)


class BusquedaTest(unittest.TestCase):
    def test_responde_a_la_pregunta_de_red(self):
        """La respuesta de las teles reales trae el nombre en un encabezado propio de LG."""
        server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            server.bind(("", 1900))
            server.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                              struct.pack("4s4s", socket.inet_aton("239.255.255.250"), socket.inet_aton("127.0.0.1")))
        except OSError as exc:
            self.skipTest(f"sin multicast aquí: {exc}")

        def answer():
            data, peer = server.recvfrom(2048)
            if b"M-SEARCH" in data and tv.SEARCH_TYPE.encode() in data:
                server.sendto(("HTTP/1.1 200 OK\r\nST: " + tv.SEARCH_TYPE + "\r\nDLNADeviceName.lge.com: "
                               "%5bLG%5d%20webOS%20TV%20Living\r\n\r\n").encode(), peer)

        threading.Thread(target=answer, daemon=True).start()
        found = tv._ssdp(["127.0.0.1"], 1.5)
        server.close()
        self.assertEqual([t["name"] for t in found], ["[LG] webOS TV Living"])


if __name__ == "__main__":
    unittest.main()
