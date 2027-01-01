"""PC de mentira para probar sin Windows: anota las acciones en vez de ejecutarlas."""
import logging
import time

done = []  # todo lo que se pidió, para revisarlo en las pruebas
blocked_by = None
_volume = {"level": 40, "mute": False}


def _log(name, *args):
    done.append((name, *args))
    logging.info("[simulación] %s %s", name, args)


def _action(name):
    return lambda *args: _log(name, *args)


for _name in ("move", "scroll", "button", "press", "type_text", "open_url", "suspend",
              "shutdown", "restart", "cancel_shutdown", "keep_awake"):
    globals()[_name] = _action(_name)


def window_title():
    return "Prueba"


def blocked():
    return blocked_by


def volume():
    return dict(_volume)


def set_volume(level=None, mute=None):
    _log("set_volume", level, mute)
    _volume.update({k: v for k, v in (("level", level), ("mute", mute)) if v is not None})


def on_battery():
    return False


def stay_responsive():
    pass


def adapters():
    return []


def mac_of(host):
    return None


def may_answer_name():
    return True


class Media:
    """Un video de 45 minutos que avanza solo."""

    def __init__(self):
        self.playing, self._pos, self._at = True, 754.0, time.time()

    def _position(self):
        return self._pos + (time.time() - self._at if self.playing else 0)

    def now(self):
        return {"title": "Capítulo 4 — La tormenta", "artist": "Serie de prueba", "playing": self.playing,
                "pos": round(self._position(), 1), "dur": 2700.0, "seek": True}

    def seek(self, position):
        _log("seek", round(position))
        self._pos, self._at = position, time.time()
        return True

    def jump(self, seconds):
        return self.seek(max(0, self._position() + seconds))

    def toggle(self):
        _log("toggle")
        self._pos, self._at, self.playing = self._position(), time.time(), not self.playing
        return True

    def skip(self, forward):
        _log("skip", forward)
        return True
