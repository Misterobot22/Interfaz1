"""Una tele LG de mentira que contesta como las de verdad (necesita `pip install websockets`).

Modelos: "pin" (muestra un código), "prompt" (pide aceptar en la tele), "nueva" (rechaza la firma
antigua, como el firmware de 2026) y "antigua" (sin conexión cifrada, no conoce el código).
"""
import asyncio
import json
import ssl
import subprocess
import tempfile
import threading
from pathlib import Path

from websockets.asyncio.server import serve

CODE = "12345678"


def certificate():
    folder = Path(tempfile.mkdtemp())
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=LG",
                    "-keyout", str(folder / "k.pem"), "-out", str(folder / "c.pem")], check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(folder / "c.pem", folder / "k.pem")
    return context


class FakeTV:
    def __init__(self, host, model="pin", uuid="uuid-de-mi-tele"):
        self.host, self.model, self.uuid = host, model, uuid
        self.keys = {"clave-1"} if model == "vinculada" else set()
        self.log = []  # todo lo que recibió
        self.state = "Active"
        self.accept = threading.Event()  # alguien acepta el aviso en la tele
        self.sockets = set()
        self._ready = threading.Event()
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=lambda: self.loop.run_until_complete(self._main()), daemon=True).start()
        assert self._ready.wait(10)

    async def _main(self):
        self._stop = asyncio.Event()
        servers = [await serve(self._client, self.host, 3000)]
        if self.model != "antigua":
            servers.append(await serve(self._client, self.host, 3001, ssl=certificate()))
        self._ready.set()
        await self._stop.wait()
        for server in servers:
            server.close()
            await server.wait_closed()

    def stop(self):
        self.loop.call_soon_threadsafe(self._stop.set)

    def cut(self):
        """Corta todas las conexiones, como cuando la tele se apaga."""
        for sock in list(self.sockets):
            asyncio.run_coroutine_threadsafe(sock.close(), self.loop)

    async def _client(self, sock):
        self.sockets.add(sock)
        try:
            async for text in sock:
                if "pointer" in sock.request.path:
                    self.log.append(dict(line.split(":", 1) for line in text.split("\n") if line))
                else:
                    await self._message(sock, json.loads(text))
        except Exception as exc:  # noqa: BLE001 (se corta la conexión: normal en la prueba)
            self.log.append({"cierre": repr(exc)})
        finally:
            self.sockets.discard(sock)

    async def _message(self, sock, m):
        async def reply(payload=None, kind="response", number=None, **extra):
            await sock.send(json.dumps({"type": kind, "id": number or m["id"], "payload": payload or {}, **extra}))

        uri, data = m.get("uri", "")[7:], m.get("payload", {})
        self.log.append({"tipo": m["type"], "uri": uri, "datos": data})
        if m["type"] == "hello":
            return await reply({"deviceOS": "webOS", "deviceType": "tv", "deviceUUID": self.uuid}, "hello")
        if m["type"] == "register":
            manifest = data["manifest"]
            if self.model == "nueva" and "signatures" in manifest:
                return await reply(kind="error", error="403 Pairing rejected: blacklisted certificate detected")
            if data.get("client-key") in self.keys:
                sock.registered = True
                return await reply({"client-key": data["client-key"]}, "registered")
            pin = data["pairingType"] == "PIN" and self.model not in ("prompt", "antigua")
            sock.pairing = m["id"]
            await reply({"pairingType": "PIN" if pin else "PROMPT", "returnValue": True})
            if not pin:
                while not self.accept.is_set():
                    await asyncio.sleep(0.05)
                await self._registered(sock, reply)
            return None
        if uri == "system/getSystemInfo":
            return await reply({"returnValue": True, "modelName": "OLED55C8PLA"})
        if uri == "pairing/setPin":
            if data["pin"] != CODE:
                return await reply(kind="error", error="403 Error!! invalid pin")
            await reply({"returnValue": True})
            return await self._registered(sock, reply)
        if not getattr(sock, "registered", False):
            return await reply(kind="error", error="401 insufficient permissions (not registered)")
        answers = {
            "com.webos.service.tvpower/power/getPowerState": {"state": self.state},
            "com.webos.service.connectionmanager/getinfo": {
                "wiredInfo": {"macAddress": "aa:bb:cc:00:11:22"}, "wifiInfo": {"macAddress": "aa:bb:cc:33:44:55"}},
            "com.webos.applicationManager/listLaunchPoints": {"launchPoints": [
                {"id": "com.webos.app.hdmi1", "title": "HDMI 1"}, {"id": "netflix", "title": "Netflix"},
                {"id": "youtube.leanback.v4", "title": "YouTube"}]},
            "com.webos.service.networkinput/getPointerInputSocket": {"socketPath": "{}://{}:{}/resources/1/netinput.pointer.sock".format(
                *(("ws", self.host, 3000) if self.model == "antigua" else ("wss", self.host, 3001)))},
        }
        if self.model == "antigua" and "tvpower" in uri:
            return await reply(kind="error", error="404 no such service or method")
        await reply({"returnValue": True, **answers.get(uri, {})})
        return None

    async def _registered(self, sock, reply):
        key = f"clave-{len(self.keys) + 1}"
        self.keys.add(key)
        sock.registered = True
        await reply({"client-key": key}, "registered", sock.pairing)
