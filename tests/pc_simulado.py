"""Levanta el servidor real con un PC simulado en una dirección elegida (la usa celular.test.js).

    python tests/pc_simulado.py 127.0.0.77 8765
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
import server  # noqa: E402

address, port = sys.argv[1], int(sys.argv[2])
logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
server.App.addresses = lambda self: [address]
server.listen = lambda _: server.Server((address, port), server.Handler)
server.Config().update(port=port)
server.serve(simulate=True)
