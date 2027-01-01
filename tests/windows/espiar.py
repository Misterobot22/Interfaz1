"""Experimento temporal: que el programa anote qué hace al abrir un sitio."""
p = "app/windows.py"
s = open(p, encoding="utf-8").read()
def cambia(a, b):
    global s
    assert s.count(a) == 1, a
    s = s.replace(a, b)
cambia("    user32.AllowSetForegroundWindow(w.DWORD(0xFFFFFFFF))\n    os.startfile(url)\n", """    import logging
    permiso = user32.AllowSetForegroundWindow(w.DWORD(0xFFFFFFFF))
    antes = (window_title(), blocked())
    os.startfile(url)
    logging.info('ESPIA abrir: permiso=%s antes=%s despues=%s', permiso, antes, window_title())
    def mirar():
        visto, hasta = None, time.time() + 6
        while time.time() < hasta:
            ahora = (user32.GetForegroundWindow(), window_title())
            if ahora != visto:
                visto = ahora
                logging.info('ESPIA adelante: %s', ahora)
            time.sleep(0.01)
    threading.Thread(target=mirar, daemon=True).start()
""")
cambia("    for window in _other_windows()[:3]:\n", """    import logging
    for window in _other_windows()[:3]:
        titulo = ctypes.create_unicode_buffer(200); user32.GetWindowTextW(window, titulo, 200)
        logging.info('ESPIA saco adelante: %s', titulo.value)
""")
open(p, "w", encoding="utf-8").write(s)
