"""Lo que se puede hacer en el PC desde el celular."""
import logging
import re
import threading
import time
from urllib.parse import quote_plus

SITES = {
    "youtube": "https://www.youtube.com/",
    "netflix": "https://www.netflix.com/browse",
    "disney": "https://www.disneyplus.com/home",
    "prime": "https://www.primevideo.com/",
    "max": "https://play.hbomax.com/",
    "twitch": "https://www.twitch.tv/",
}
SHUTDOWN_DELAY = 15  # segundos para arrepentirse
AWAKE_HOURS = 2  # sin usar el celular este tiempo, el PC vuelve a poder suspenderse solo


class PC:
    """`system` es el módulo windows.py; `player` es media.Media. En las pruebas son simulados."""

    def __init__(self, system, player):
        self.system = system
        self.player = player
        self.held = set()  # botones del mouse que quedaron apretados
        self.sleep_at = None  # hora del apagado programado
        self.closing_at = None  # hora en que se apaga o reinicia (se puede cancelar)
        self.last_use = time.time()
        self._awake = None

    # --- mouse y teclado --------------------------------------------------------
    def move(self, x, y):
        self.system.move(_int(x, 3000), _int(y, 3000))

    def scroll(self, x, y):
        self.system.scroll(_int(x, 5000), _int(y, 5000))

    def button(self, button="left", action="click"):
        if button not in ("left", "right", "middle") or action not in ("click", "double", "down", "up"):
            raise ValueError("clic desconocido")
        if action == "double":
            self.system.button(button, "click")
            action = "click"
        if action == "down":
            self.held.add(button)
        else:
            self.held.discard(button)
        self.system.button(button, action)

    def release(self):
        """Suelta lo que quedó apretado si el celular se desconectó a medio arrastrar."""
        for button in list(self.held):
            self.button(button, "up")

    def key(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9_]+(\+[a-z0-9_]+){0,3}", key):
            raise ValueError("tecla desconocida")
        self.system.press(key)

    def type(self, text, enter=False):
        if not isinstance(text, str) or len(text) > 2000:
            raise ValueError("texto demasiado largo")
        self.system.type_text(text)
        if enter:
            self.system.press("enter")

    def open(self, what):
        """Abre un sitio conocido, un enlace, o busca el texto en YouTube."""
        what = str(what).strip()[:2000]
        if what in SITES:
            url = SITES[what]
        elif re.match(r"https?://\S+$", what, re.I):
            url = what
        elif re.fullmatch(r"[\w-]+(\.[\w-]+)*\.[a-z]{2,}(/\S*)?", what, re.I):
            url = "https://" + what
        elif what:
            url = "https://www.youtube.com/results?search_query=" + quote_plus(what)
        else:
            raise ValueError("Escribe qué quieres abrir")
        self.system.open_url(url)

    # --- reproductor --------------------------------------------------------------
    def media(self, action, value=0):
        if action == "toggle":
            if not self.player.toggle():
                self.system.press("play_pause")
        elif action in ("next", "prev"):
            if not self.player.skip(action == "next"):
                self.system.press(action)
        elif action == "jump":
            seconds = _int(value, 600)
            if self._arrows_only() or not self.player.jump(seconds):
                self.system.press("right" if seconds > 0 else "left")
        elif action == "seek":
            self.player.seek(float(value))
        else:
            raise ValueError("acción desconocida")

    def _arrows_only(self, now=None):
        """Netflix se cae si se le cambia la posición por fuera; con las flechas funciona bien."""
        now = now or self.player.now() or {}
        text = f"{now.get('title')} {now.get('artist')} {self.system.window_title()}"
        return "netflix" in text.lower()

    def volume(self, level=None, delta=0, mute=None):
        now = self.system.volume()
        if now is None:  # sin acceso al volumen: teclas del teclado
            self.system.press("mute" if mute is not None else "vol_up" if delta > 0 else "vol_down")
            return
        if mute is not None:
            self.system.set_volume(mute=not now["mute"])
            return
        target = now["level"] + _int(delta, 100) if level is None else _int(level, 100)
        self.system.set_volume(level=max(0, target), mute=False if now["mute"] and target > 0 else None)

    # --- energía --------------------------------------------------------------------
    def power(self, action, minutes=0):
        if action == "cancel":
            self.sleep_at = None
            if self.closing_at:
                self.closing_at = None
                self.system.cancel_shutdown()
            return "Cancelado"
        if action == "timer":
            self.sleep_at = time.time() + max(1, _int(minutes, 600)) * 60
            return None
        if action in ("shutdown", "restart"):
            self.sleep_at = None
            getattr(self.system, action)(SHUTDOWN_DELAY)
            self.closing_at = time.time() + SHUTDOWN_DELAY
            return None
        if action == "suspend":
            # Se responde primero al celular: al suspender se corta la conexión
            threading.Timer(1, self.system.suspend).start()
            return "Suspendiendo el PC…"
        raise ValueError("acción desconocida")

    # --- cada segundo ----------------------------------------------------------------
    def tick(self):
        now = time.time()
        if self.sleep_at and now >= self.sleep_at:
            logging.info("Se cumplió el apagado programado")
            self.power("shutdown")
        if self.closing_at and now > self.closing_at + 30:
            self.closing_at = None  # Windows no se apagó: alguien lo canceló en el PC
        awake = now - self.last_use < AWAKE_HOURS * 3600 and not self.system.on_battery()
        if awake != self._awake:
            self._awake = awake
            self.system.keep_awake(awake)

    def state(self):
        """Lo que el celular muestra en pantalla."""
        now, clock = self.player.now(), time.time()
        if now and now["seek"] and self._arrows_only(now):
            now["seek"] = False
        return {
            "media": now,
            "volume": self.system.volume(),
            "blocked": self.system.blocked(),
            "timer": max(0, round(self.sleep_at - clock)) if self.sleep_at else None,
            "closing": max(0, round(self.closing_at - clock)) if self.closing_at else None,
        }


def _int(value, limit):
    return max(-limit, min(limit, int(value)))
