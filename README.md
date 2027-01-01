# Control remoto para el PC y la tele LG

Tu celular maneja el PC desde la cama: pausa, adelantar, volumen, pantalla completa, mouse,
teclado, cerrar pestañas y apagar. También maneja una tele LG. En el celular no se instala
nada, es una página. Solo hace falta que los dos estén en la **misma WiFi**.

## Instalar (Windows 10 u 11)

1. Ten instalado [Python](https://www.python.org/downloads/) 3.9 o más nuevo.
2. En esta página: botón verde **Code → Download ZIP**.
3. Clic derecho en el archivo descargado → **Extraer todo**.
4. En la carpeta nueva, doble clic en **INSTALAR**.
   - Si sale un aviso azul («Windows protegió su PC»): *Más información → Ejecutar de todas formas*.
   - Si Windows pregunta si permites cambios: **Sí**. Es lo que deja entrar al celular, y lo que abre
     el control apenas prendes el PC.
5. Se abre una página con un código. Escanéalo con la cámara del celular y, cuando el punto de
   arriba se ponga **verde**, guarda la página en **favoritos** o en la **pantalla de inicio**.

Se hace una sola vez. Desde ahí funciona solo cada vez que prendes el PC, sin ventanas, y la
carpeta descargada se puede borrar.

- **Ver el código o el PIN otra vez:** ícono *Control remoto* del escritorio.
- **Actualizar:** repite los pasos 2 a 4. El celular sigue vinculado.
- **Quitarlo:** Configuración → Aplicaciones → *Control remoto* → Desinstalar.

## Vincular la tele LG

No se necesita el control de la tele.

1. Enciéndela con el botón que trae la misma tele (abajo del logo LG o por atrás). Tiene que
   estar en la misma WiFi que el PC.
2. En el celular, pestaña **Tele** → **Buscar mi tele**.
3. Escribe en el celular el código que aparece en la tele.

**¿La tele no está en la WiFi?** Enchúfale un mouse USB (sirve el del PC, no uno Bluetooth) y
aprieta una vez el botón de la tele. Con el puntero entra al engranaje → *Todos los ajustes* →
*General* → *Red* → *Conexión a Internet* → *Conexión Wi-Fi* (en teles de 2020 o antes, *Conexión*
o *Red* → *Conexión Wi-Fi*), elige tu red y escribe la clave en la pantalla. O conéctala al router
con un cable de red: así se conecta sola, sin entrar a los menús.

Sirve para teles LG con webOS (2014 en adelante). Algunas antiguas no muestran un código sino un
aviso para aceptar: si el control no funciona, se puede aceptar con un mouse USB conectado a la tele.

Para poder **encenderla** desde el celular, activa una vez en la tele *Encender mediante WiFi*
(Ajustes → General → Dispositivos → Administración de TV; en otras, Ajustes → General → Red). A
esos menús puedes llegar con el mismo celular.

## Si algo no funciona

| Qué pasa | Qué hacer |
|---|---|
| El celular se queda buscando el PC | Se conecta solo apenas lo encuentra, aunque haya cambiado de dirección. Si no aparece, revisa que el PC esté prendido y con tu sesión abierta, y los dos en la misma WiFi (no en la red de invitados). |
| Sigue sin conectar | Abre el ícono *Control remoto* del escritorio. Si no basta, abre **INSTALAR** otra vez y responde **Sí** al permiso. |
| Entra, pero siempre demora varios segundos | El acceso que guardaste es antiguo: bórralo, escanea el código una vez más y guárdalo de nuevo. |
| Tienes otro antivirus además del de Windows | Permite «Python» en su cortafuegos. |
| Avisa que el PC está bloqueado | Windows no deja controlar la pantalla de bloqueo desde afuera. Hay que poner la clave en el PC. |
| Avisa que hay una ventana de administrador | Windows no deja usar el mouse ni el teclado sobre ella. Toca **Salir de ella** y vuelves a tu video. |

El PC no se duerme durante las 2 horas siguientes a la última vez que usaste el control (salvo
que funcione con batería).

## Seguridad

- Solo atiende a equipos de la red de tu casa.
- Cada celular entra con la clave larga del código, o con el PIN, que se bloquea si alguien
  prueba varias veces.
- Para quitarle el acceso a todos los celulares: ícono *Control remoto* → *Quitar el acceso*.
- Lo que escribes viaja sin cifrar por tu WiFi: en una red compartida, no escribas contraseñas.
- No abras el puerto 8765 en el router.

## Cómo está hecho

| Archivo | Qué hace |
|---|---|
| `INSTALAR.bat`, `app/instalar.ps1` | Instala, actualiza y desinstala. Queda en `%USERPROFILE%\ControlRemoto` |
| `app/server.py` | Atiende al celular por una conexión permanente (WebSocket) y se vuelve a levantar si se cae |
| `app/pc.py`, `app/windows.py` | Mouse, teclado, volumen y energía, hablando directo con Windows |
| `app/media.py` | Pausa y adelanta en el reproductor mismo, sin importar qué ventana esté adelante |
| `app/mdns.py` | El celular encuentra al PC por su nombre, aunque el router le cambie la dirección |
| `app/tv.py` | Tele LG |
| `app/static/index.html` | La página del celular |

Está en Python, sin librerías obligatorias; `app/requisitos.txt` son las que usa el instalador
para el control directo del reproductor. Para verlo sin tocar el PC (sirve en cualquier sistema):

```bash
python app/server.py --simulate --panel
```

Pruebas (`tests/`; en GitHub se corren solas con cada cambio, también en Windows):

```bash
pip install websockets && python -m unittest discover -s tests
npm install --no-save playwright && node tests/celular.test.js
sudo node tests/casa.test.js   # el PC cambia de dirección en una red de casa (solo Linux)
```

El modo de vincular la tele con código se basa en
[aiowebostv](https://github.com/home-assistant-libs/aiowebostv) (Apache 2.0).
