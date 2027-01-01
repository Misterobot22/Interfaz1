"""Levanta el servidor real con un PC simulado en una dirección elegida (la usa celular.test.js).

    python tests/pc_simulado.py 127.0.0.77 8765
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402
import simulated  # noqa: E402


def press(combo, original=simulated.press):
    """F1 y F2 simulan que adelante quedó una ventana de administrador o la pantalla de bloqueo."""
    simulated.blocked_by = {"f1": "admin", "f2": "locked"}.get(combo)
    original(combo)


simulated.press = press
address, port = sys.argv[1], int(sys.argv[2])
logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
server.App.addresses = lambda self, *_, **__: [address]
server.listen = lambda _: server.Server((address, port), server.Handler)
server.Config().update(port=port)
server.serve(simulate=True)
