"""Datos que se conservan entre reinicios y actualizaciones.

Se guardan en la carpeta del usuario, no junto al programa: así, al instalar una
versión nueva, el celular y la tele siguen vinculados.
"""
import json
import logging
import os
import secrets
import threading
from pathlib import Path

DEFAULT_PORT = 8765


def data_dir():
    # No se usa AppData: el Python de la tienda de Windows guarda ahí una copia aparte,
    # que los demás programas no ven.
    return Path(os.environ.get("CONTROL_REMOTO_DATA") or Path.home() / "ControlRemoto")


def new_pin():
    return f"{secrets.randbelow(10 ** 6):06d}"


class Config:
    """Diccionario guardado en config.json. `key` es la clave que va dentro del QR."""

    def __init__(self, folder=None):
        self.path = Path(folder or data_dir()) / "config.json"
        self._lock = threading.RLock()
        self.data = self._load()
        defaults = {
            "id": secrets.token_hex(4),
            "key": secrets.token_urlsafe(16),
            "pin": new_pin(),
            "port": DEFAULT_PORT,
        }
        missing = {k: v for k, v in defaults.items() if not self.data.get(k)}
        if missing:
            self.update(**missing)

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logging.warning("No pude leer %s (%s); empiezo de cero", self.path, exc)
            return {}

    def __getitem__(self, name):
        return self.data[name]

    def get(self, name, default=None):
        return self.data.get(name, default)

    def update(self, **values):
        """Guarda los cambios; un valor None borra la entrada."""
        with self._lock:
            for name, value in values.items():
                if value is None:
                    self.data.pop(name, None)
                else:
                    self.data[name] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, 0o600)  # contiene la clave de acceso
            os.replace(tmp, self.path)

    def reset_key(self):
        """Clave y PIN nuevos: los celulares vinculados dejan de tener acceso."""
        self.update(key=secrets.token_urlsafe(16), pin=new_pin())
