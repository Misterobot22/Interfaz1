"""Lo que se está reproduciendo en Windows (YouTube, Netflix, Spotify, VLC…).

Habla directo con el reproductor a través de los controles multimedia de Windows, así
que da lo mismo qué ventana esté delante o si el video está en pantalla completa.
Usa los paquetes `winrt-*`; si no están, `Media.ready` es False y pc.py recurre a teclas.
"""
import asyncio
import logging
import threading
import time

try:
    import winrt.windows.foundation  # noqa: F401  (tipos que devuelven las llamadas)
    import winrt.windows.foundation.collections  # noqa: F401
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
    )
except Exception as exc:  # no instalado, o hecho para otra versión de Python
    SessionManager = None
    logging.info("Sin control multimedia directo (%s); se usarán teclas", exc)

PLAYING = 4
TICKS = 10_000_000  # Windows cuenta el tiempo en décimas de microsegundo


class Media:
    def __init__(self):
        self.ready = SessionManager is not None
        self._manager = None
        self._last_app = None  # el último reproductor que se controló desde el celular
        if self.ready:
            self._loop = asyncio.new_event_loop()
            threading.Thread(target=self._loop.run_forever, daemon=True, name="media").start()

    def _run(self, action, default):
        """Ejecuta `action(sesión)` y devuelve su resultado, o `default` si no se pudo."""
        if not self.ready:
            return default

        async def task():
            if self._manager is None:
                self._manager = await SessionManager.request_async()
            session = self._pick()
            return default if session is None else await action(session)

        future = asyncio.run_coroutine_threadsafe(task(), self._loop)
        try:
            return future.result(2)
        except Exception as exc:
            future.cancel()
            self._manager = None  # la próxima vez se pide de nuevo
            logging.info("Control multimedia: %r", exc)
            return default

    def _pick(self):
        """El que está sonando; si no, el último que se pausó desde aquí; si no, el que diga Windows."""
        current = self._manager.get_current_session()
        sessions = list(self._manager.get_sessions())
        for session in [current, *sessions]:
            if session and int(session.get_playback_info().playback_status) == PLAYING:
                return session
        for session in sessions:
            if session.source_app_user_model_id == self._last_app:
                return session
        return current

    @staticmethod
    def _position(session):
        """(posición, duración) en segundos, contando lo que avanzó desde el último aviso."""
        line, info = session.get_timeline_properties(), session.get_playback_info()
        position, end = line.position.total_seconds(), line.end_time.total_seconds()
        if int(info.playback_status) == PLAYING:
            rate = info.playback_rate
            ago = time.time() - line.last_updated_time.timestamp()
            if 0 < ago < 24 * 3600:
                position += ago * (1.0 if rate is None else rate)
        return max(0.0, min(position, end) if end else position), end

    def now(self):
        """Título, artista, si está sonando y por dónde va. None si no hay nada."""
        async def read(session):
            info = session.get_playback_info()
            properties = await session.try_get_media_properties_async()
            position, end = self._position(session)
            return {
                "title": properties.title or "", "artist": properties.artist or "",
                "playing": int(info.playback_status) == PLAYING,
                "pos": round(position, 1), "dur": round(end, 1),
                "seek": bool(info.controls.is_playback_position_enabled and end > 0),
            }
        return self._run(read, None)

    def toggle(self):
        async def action(session):
            self._last_app = session.source_app_user_model_id
            return await session.try_toggle_play_pause_async()
        return self._run(action, False)

    def skip(self, forward):
        async def action(session):
            return await (session.try_skip_next_async() if forward else session.try_skip_previous_async())
        return self._run(action, False)

    def seek(self, position):
        async def action(session):
            if not session.get_playback_info().controls.is_playback_position_enabled:
                return False
            return await session.try_change_playback_position_async(int(max(0, position) * TICKS))
        return self._run(action, False)

    def jump(self, seconds):
        """Adelanta o retrocede unos segundos."""
        async def action(session):
            position, end = self._position(session)
            if not (end and session.get_playback_info().controls.is_playback_position_enabled):
                return False
            target = max(0.0, min(position + seconds, end - 1))
            return await session.try_change_playback_position_async(int(target * TICKS))
        return self._run(action, False)
