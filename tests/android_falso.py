"""Busca nombres como un Android, para casa.test.js: es el servidor DNS de ese celular.

Por un nombre «.local» le pregunta una vez a toda la red, desde un puerto cualquiera, y escucha
solo lo que le contesten directamente a él. Con SIGUSR1 deja de encontrar nombres.
"""
import signal
import socket
import threading
import time

GROUPS = {1: (socket.AF_INET, "224.0.0.251"), 28: (socket.AF_INET6, "ff02::fb")}
deaf = threading.Event()
signal.signal(signal.SIGUSR1, lambda *_: deaf.set())
server = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
server.bind(("127.0.0.1", 53))


def look(query, who):
    end = query.index(0, 12) + 1
    family, group = GROUPS.get(int.from_bytes(query[end:end + 2], "big"), GROUPS[1])
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        sock.settimeout(2)
        try:
            if deaf.is_set():
                time.sleep(2)
                raise OSError
            sock.sendto(query, (group, 5353))
            reply = sock.recv(4000)
        except OSError:
            reply = query[:2] + b"\x81\x82" + query[4:]  # no se pudo
    server.sendto(reply, who)


print("Listo", flush=True)
while True:
    threading.Thread(target=look, args=server.recvfrom(4000), daemon=True).start()
