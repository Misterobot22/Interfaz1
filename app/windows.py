"""Teclado, mouse, volumen y energía de Windows, sin instalar nada (ctypes)."""
import ctypes
import os
import socket
import subprocess
import threading
import time
import winreg
from ctypes import POINTER, byref, sizeof
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
ole32 = ctypes.WinDLL("ole32")
iphlpapi = ctypes.WinDLL("iphlpapi")
dwmapi = ctypes.WinDLL("dwmapi")

NO_WINDOW = 0x08000000  # que los comandos no abran una ventana negra (sacaría al video de pantalla completa)


# --- Teclado y mouse ----------------------------------------------------------
class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD),
                ("dwFlags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", w.DWORD), ("u", _UNION)]


user32.SendInput.argtypes = [w.UINT, POINTER(_INPUT), ctypes.c_int]
user32.SendInput.restype = w.UINT
user32.VkKeyScanW.argtypes = [w.WCHAR]
user32.VkKeyScanW.restype = ctypes.c_short

_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11, "alt": 0x12,
    "esc": 0x1B, "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "delete": 0x2E, "win": 0x5B,
    "mute": 0xAD, "vol_down": 0xAE, "vol_up": 0xAF,
    "next": 0xB0, "prev": 0xB1, "stop": 0xB2, "play_pause": 0xB3, "plus": 0xBB, "minus": 0xBD,
    **{f"f{n}": 0x6F + n for n in range(1, 13)},
}
_EXTENDED = {*range(0x21, 0x29), 0x2E, 0x5B, *range(0xAD, 0xB4)}
_KEYUP, _UNICODE = 0x0002, 0x0004


class Blocked(Exception):
    """Windows rechazó la orden."""


def _send(*events):
    array = (_INPUT * len(events))(*events)
    if user32.SendInput(len(events), array, sizeof(_INPUT)) != len(events):
        raise Blocked("Windows no deja controlar el PC ahora: está bloqueado o mostrando un aviso de permisos")


def _mouse(flags, dx=0, dy=0, data=0):
    return _INPUT(type=0, mi=_MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0))


def _key(vk, up=False):
    flags = (0x0001 if vk in _EXTENDED else 0) | (_KEYUP if up else 0)
    return _INPUT(type=1, ki=_KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0))


def _vk(name):
    if name in _KEYS:
        return _KEYS[name]
    code = user32.VkKeyScanW(name) if len(name) == 1 else -1
    if code == -1:
        raise ValueError(f"tecla desconocida: {name}")
    return code & 0xFF


def move(dx, dy):
    _send(_mouse(0x0001, dx, dy))


def scroll(dx, dy):
    events = [_mouse(flag, data=value) for flag, value in ((0x1000, dx), (0x0800, dy)) if value]
    if events:
        _send(*events)


def button(name, action):
    down, up = _BUTTONS[name]
    if action in ("click", "down"):
        _send(_mouse(down))
    if action in ("click", "up"):
        _send(_mouse(up))


def press(combo):
    """Pulsa una tecla o combinación: 'f', 'ctrl+w', 'alt+left'."""
    if combo in ("alt+tab", "win+d") and blocked() == "admin":
        if not _leave_admin_window():
            raise Blocked("No encontré otra ventana a la que cambiar")
        if combo == "alt+tab":
            return
    codes = [_vk(part) for part in combo.split("+")]
    _send(*[_key(vk) for vk in codes])
    time.sleep(0.02)
    _send(*[_key(vk, up=True) for vk in reversed(codes)])


def type_text(text):
    for char in text.replace("\r\n", "\n"):
        if char in "\n\t":
            press("enter" if char == "\n" else "tab")
            continue
        raw = char.encode("utf-16-le")
        for unit in (int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)):
            _send(*[_INPUT(type=1, ki=_KEYBDINPUT(0, unit, _UNICODE | up, 0, 0)) for up in (0, _KEYUP)])


# --- ¿Windows deja controlar lo que está en pantalla? --------------------------
user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, POINTER(w.DWORD)]
user32.OpenInputDesktop.restype = w.HANDLE
user32.OpenInputDesktop.argtypes = [w.DWORD, w.BOOL, w.DWORD]
user32.CloseDesktop.argtypes = [w.HANDLE]
user32.GetUserObjectInformationW.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, POINTER(w.DWORD)]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.GetCurrentProcess.restype = w.HANDLE
kernel32.CloseHandle.argtypes = [w.HANDLE]
advapi32.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, POINTER(w.HANDLE)]
advapi32.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, POINTER(w.DWORD)]
advapi32.GetSidSubAuthorityCount.restype = POINTER(ctypes.c_ubyte)
advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
advapi32.GetSidSubAuthority.restype = POINTER(w.DWORD)
advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, w.DWORD]

_ADMIN_LEVEL = 0x3000


def _integrity(pid=None):
    """Nivel de permisos de un proceso (0x2000 normal, 0x3000 administrador)."""
    process = kernel32.GetCurrentProcess() if pid is None else kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return _ADMIN_LEVEL  # ni siquiera deja preguntar: está por encima de nosotros
    token = w.HANDLE()
    try:
        if not advapi32.OpenProcessToken(process, 0x0008, byref(token)):
            return _ADMIN_LEVEL
        buf, size = ctypes.create_string_buffer(256), w.DWORD()
        if not advapi32.GetTokenInformation(token, 25, buf, 256, byref(size)):
            return _ADMIN_LEVEL
        sid = ctypes.cast(buf, POINTER(ctypes.c_void_p))[0]
        return advapi32.GetSidSubAuthority(sid, advapi32.GetSidSubAuthorityCount(sid)[0] - 1)[0]
    finally:
        if token:
            kernel32.CloseHandle(token)
        if pid is not None:
            kernel32.CloseHandle(process)


def window_title():
    title = ctypes.create_unicode_buffer(300)
    user32.GetWindowTextW(user32.GetForegroundWindow(), title, 300)
    return title.value


def blocked():
    """None si se puede controlar; 'locked' o 'admin' si Windows no lo permite."""
    desktop = user32.OpenInputDesktop(0, False, 0x0001)
    if not desktop:
        return "locked"
    try:
        name = ctypes.create_unicode_buffer(64)
        if user32.GetUserObjectInformationW(desktop, 2, name, sizeof(name), byref(w.DWORD())):
            if name.value.lower() != "default":
                return "locked"
    finally:
        user32.CloseDesktop(desktop)
    return "admin" if _is_admin(user32.GetForegroundWindow()) else None


def _is_admin(window):
    """¿Es de un programa con más permisos que este? Windows ignora las teclas que le mandemos."""
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(window, byref(pid))
    return pid.value not in (0, os.getpid()) and _integrity(pid.value) > _integrity()


# --- Salir de una ventana de administrador ----------------------------------------
_CALLBACK = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
_NOT_IN_ALT_TAB = 0x80 | 0x08000000  # ventanas auxiliares, y las que nunca reciben el teclado
user32.EnumWindows.argtypes = [_CALLBACK, w.LPARAM]
user32.GetWindow.restype = w.HWND
user32.GetWindow.argtypes = [w.HWND, w.UINT]
user32.GetWindowLongW.argtypes = user32.ShowWindowAsync.argtypes = [w.HWND, ctypes.c_int]
for _function in (user32.IsWindowVisible, user32.IsIconic, user32.GetWindowTextLengthW):
    _function.argtypes = [w.HWND]
dwmapi.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD]


def _other_windows():
    """Las ventanas que sí se pueden controlar, de adelante hacia atrás."""
    found = []

    @_CALLBACK
    def check(window, _):
        hidden = w.DWORD()
        dwmapi.DwmGetWindowAttribute(window, 14, byref(hidden), 4)
        if (user32.IsWindowVisible(window) and not hidden.value and not user32.IsIconic(window)
                and user32.GetWindowTextLengthW(window) and not user32.GetWindow(window, 4)
                and not user32.GetWindowLongW(window, -20) & _NOT_IN_ALT_TAB and not _is_admin(window)):
            found.append(window)
        return True
    user32.EnumWindows(check, 0)
    return found


def _leave_admin_window():
    """Pone adelante la ventana que estaba detrás de una de administrador. False si no se pudo.

    A la de administrador no se le puede hacer nada, ni Windows deja quitarle el lugar. Pero
    cuando otra ventana se minimiza y vuelve, Windows la pone adelante.
    """
    for window in _other_windows()[:3]:
        user32.ShowWindowAsync(window, 6)
        _until(lambda: user32.IsIconic(window))
        user32.ShowWindowAsync(window, 9)
        if _until(_front_is_ours):
            return True
    return False


def _front_is_ours():
    """¿Se puede controlar lo de adelante? Mientras Windows cambia de ventana, no hay ninguna."""
    window = user32.GetForegroundWindow()
    return bool(window) and not _is_admin(window)


def _until(check, seconds=1.0):
    limit = time.time() + seconds
    while not check():
        if time.time() > limit:
            return False
        time.sleep(0.02)
    return True


# --- Volumen (Core Audio) -------------------------------------------------------
class _GUID(ctypes.Structure):
    _fields_ = [("a", w.DWORD), ("b", w.WORD), ("c", w.WORD), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(self))


_ENUMERATOR = _GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
_IENUMERATOR = _GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
_IVOLUME = _GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
_com = threading.local()


def _call(pointer, index, *args):
    """Llama al método número `index` de un objeto COM."""
    table = ctypes.cast(pointer, POINTER(POINTER(ctypes.c_void_p)))[0]
    types = [type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_void_p for a in args]
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[index])(pointer, *args)


def _release(pointer):
    if pointer:
        table = ctypes.cast(pointer, POINTER(POINTER(ctypes.c_void_p)))[0]
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(pointer)


class _Speaker:
    """Salida de audio predeterminada. Se abre en cada uso: así sigue a los audífonos."""

    def __enter__(self):
        if not getattr(_com, "ready", False):
            ole32.CoInitializeEx(None, 0)
            _com.ready = True
        enumerator, device, self.volume = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        try:
            hr = ole32.CoCreateInstance(byref(_ENUMERATOR), None, 23, byref(_IENUMERATOR), byref(enumerator))
            if hr < 0:
                raise OSError(hr)
            _call(enumerator, 4, ctypes.c_int(0), ctypes.c_int(1), byref(device))
            _call(device, 3, byref(_IVOLUME), w.DWORD(23), None, byref(self.volume))
        finally:
            _release(device)
            _release(enumerator)
        return self.volume

    def __exit__(self, *_):
        _release(self.volume)


def volume():
    """{'level': 0-100, 'mute': bool}, o None si no hay salida de audio."""
    try:
        with _Speaker() as speaker:
            level, mute = ctypes.c_float(), w.BOOL()
            _call(speaker, 9, byref(level))
            _call(speaker, 15, byref(mute))
            return {"level": round(level.value * 100), "mute": bool(mute.value)}
    except OSError:
        return None


def set_volume(level=None, mute=None):
    with _Speaker() as speaker:
        if level is not None:
            _call(speaker, 7, ctypes.c_float(max(0, min(100, level)) / 100), None)
        if mute is not None:
            _call(speaker, 14, w.BOOL(mute), None)


# --- Energía --------------------------------------------------------------------
def _shutdown(*options):
    result = subprocess.run(["shutdown", *options], capture_output=True, creationflags=NO_WINDOW, timeout=15)
    if result.returncode and options != ("/a",):  # cancelar cuando ya no hay nada pendiente no es un error
        raise OSError("Windows no quiso: " + result.stderr.decode("oem", "replace").strip())


def shutdown(seconds):
    _shutdown("/s", "/t", str(seconds))


def restart(seconds):
    _shutdown("/r", "/t", str(seconds))


def cancel_shutdown():
    _shutdown("/a")


def suspend():
    if not powrprof.SetSuspendState(False, False, False):
        screen_off()  # en equipos con "suspensión moderna", apagar la pantalla los duerme


def screen_off():
    user32.PostMessageW(w.HWND(0xFFFF), 0x0112, w.WPARAM(0xF170), w.LPARAM(2))


class _POWER(ctypes.Structure):
    _fields_ = [("ac", ctypes.c_ubyte), ("flag", ctypes.c_ubyte), ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte), ("left", w.DWORD), ("full", w.DWORD)]


def on_battery():
    status = _POWER()
    return bool(kernel32.GetSystemPowerStatus(byref(status))) and status.ac == 0


def keep_awake(active):
    """Evita que el PC se suspenda solo. Vale mientras viva el hilo que lo llama."""
    kernel32.SetThreadExecutionState(w.DWORD(0x80000000 | (0x00000001 if active else 0)))


class _THROTTLING(ctypes.Structure):
    _fields_ = [("version", w.DWORD), ("control", w.DWORD), ("state", w.DWORD)]


def stay_responsive():
    """Que Windows no frene este programa por estar oculto detrás de un video."""
    process = kernel32.GetCurrentProcess()
    kernel32.SetPriorityClass(w.HANDLE(process), w.DWORD(0x8000))
    setting = _THROTTLING(1, 0x1 | 0x4, 0)
    kernel32.SetProcessInformation(w.HANDLE(process), 4, byref(setting), sizeof(setting))


def open_url(url):
    # Windows solo deja traer una ventana al frente a quien envió la última entrada del
    # teclado o mouse: un movimiento vacío nos da ese permiso y se lo pasamos al navegador.
    if blocked() == "admin":
        _leave_admin_window()
    move(0, 0)
    user32.AllowSetForegroundWindow(w.DWORD(0xFFFFFFFF))
    os.startfile(url)


# --- Red --------------------------------------------------------------------------
class _IP(ctypes.Structure):
    pass


_IP._fields_ = [("next", POINTER(_IP)), ("ip", ctypes.c_char * 16), ("mask", ctypes.c_char * 16),
                ("context", w.DWORD)]


class _ADAPTER(ctypes.Structure):
    pass


_ADAPTER._fields_ = [
    ("next", POINTER(_ADAPTER)), ("combo", w.DWORD), ("name", ctypes.c_char * 260),
    ("description", ctypes.c_char * 132), ("address_length", w.UINT), ("address", ctypes.c_ubyte * 8),
    ("index", w.DWORD), ("type", w.UINT), ("dhcp", w.UINT), ("current", POINTER(_IP)),
    ("addresses", _IP), ("gateways", _IP), ("dhcp_server", _IP), ("wins", w.BOOL),
    ("wins1", _IP), ("wins2", _IP), ("obtained", ctypes.c_longlong), ("expires", ctypes.c_longlong)]


def adapters():
    """[(ip, descripción, tiene_salida, es_wifi)] de cada red del PC."""
    size = w.ULONG(0)
    iphlpapi.GetAdaptersInfo(None, byref(size))
    if not size.value:
        return []
    buf = ctypes.create_string_buffer(size.value)
    first = ctypes.cast(buf, POINTER(_ADAPTER))
    if iphlpapi.GetAdaptersInfo(first, byref(size)):
        return []
    found, node = [], first
    while node:
        item, address = node.contents, node.contents.addresses
        gateway = item.gateways.ip not in (b"", b"0.0.0.0")
        while True:
            if address.ip not in (b"", b"0.0.0.0"):
                found.append((address.ip.decode(), item.description.decode("mbcs", "replace"),
                              gateway, item.type == 71))
            if not address.next:
                break
            address = address.next.contents
        node = item.next
    return found


def mac_of(host):
    """Dirección MAC de un aparato de la red, o None."""
    mac, size = (ctypes.c_ubyte * 8)(), w.ULONG(8)
    target = int.from_bytes(socket.inet_aton(host), "little")
    if iphlpapi.SendARP(w.DWORD(target), 0, byref(mac), byref(size)) or size.value != 6:
        return None
    return ":".join(f"{b:02x}" for b in mac[:6])


def may_answer_name():
    """¿Dejó el instalador abierto el puerto para contestar por el nombre del PC (mdns.py)?

    Sin esa regla Windows mostraría el aviso del cortafuegos, y si la persona lo cierra, deja
    bloqueado a Python para todo lo demás.
    """
    rules = r"SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rules) as key:
            return bool(winreg.QueryValueEx(key, "ControlRemoto-8765-Nombre"))
    except OSError:
        return False
