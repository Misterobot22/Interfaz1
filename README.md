# Control remoto PC ↔ celular

Usa tu celular como control remoto del PC: pausa, volumen, saltar 10 s, pantalla
completa, mouse táctil, teclado y apagar el PC. **No hay que instalar nada en el
celular**: se abre desde el navegador.

## Instalación (Windows)

1. Instala [Python 3](https://www.python.org/downloads/) (marca *Add Python to PATH*).
2. Haz doble clic en `iniciar.bat`. La primera vez instala lo necesario.
3. En la ventana aparecen una **dirección** (`http://192.168.x.x:8765`) y un **PIN**.
4. En el celular (misma WiFi) abre esa dirección y escribe el PIN.
   Si Windows pregunta por el Firewall, permite el acceso en **redes privadas**.

Tip: en el navegador del celular usa *Añadir a pantalla de inicio* para tenerlo
como una app.

### Mac / Linux

```bash
pip install -r requirements.txt
python3 server.py
```

En Linux funciona con X11 (en Wayland el mouse y las teclas pueden no responder).

## En segundo plano, sin ventana negra (Windows)

- **`iniciar_oculto.vbs`** (doble clic): arranca el control remoto sin ventana.
- **`ver_acceso.bat`**: abre `acceso.txt` con la dirección y el PIN.
- **`detener.bat`**: lo detiene.
- Los mensajes de error se guardan en `control_remoto.log`.

### Que se abra solo al encender el PC

Haz doble clic en `instalar_inicio_automatico.bat`. Desde entonces arranca solo y
sin ventana cada vez que enciendes el PC. No muevas ni borres la carpeta.
Para desactivarlo: `quitar_inicio_automatico.bat`.

Tip: si la dirección cambia de vez en cuando, en el router puedes reservar una IP fija
para tu PC.

## Tele LG (webOS)

La pestaña **Tele** controla una tele LG: encender/apagar, volumen, canales, flechas y OK,
Netflix/YouTube/Prime/Disney+ y escribir en el buscador.

1. Tele encendida y en la **misma WiFi** que el PC.
2. En la tele: *Ajustes → General → Dispositivos externos → Encender con WiFi* (o *Mobile TV On*).
   Así también se puede encender desde el celular.
3. En la pestaña Tele toca **Buscar mi tele LG** (o escribe su IP, que está en
   *Ajustes → Red*).
4. La primera vez la tele muestra un aviso: acepta con su control. Queda guardada en `tv.json`.

## Opciones

```bash
python server.py --port 9000        # otro puerto
python server.py --pin 4821         # PIN fijo (por defecto uno aleatorio guardado en .pin)
python server.py --dry-run          # prueba: muestra las acciones sin ejecutarlas
```

## Seguridad

- Solo acepta conexiones desde la **red local** (nunca desde internet).
- Pide un PIN y bloquea 60 s tras 5 intentos fallidos.
- Apagar, suspender y reiniciar piden confirmación. Al apagar hay unos segundos
  para cancelar desde la pestaña *Energía*.
- No expongas el puerto en tu router. Para usarlo fuera de casa usa una VPN
  como Tailscale.

## Cómo funciona

`server.py` es un servidor HTTP pequeño. Recibe las pulsaciones de la página
`static/index.html` y las convierte en teclas multimedia, movimientos de mouse y
comandos de energía con la librería `pynput`.
