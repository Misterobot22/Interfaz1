"""Reproductor de prueba: una página con un "video" que anota todo lo que le llega.

Sirve para comprobar en un navegador real (Edge/Chrome) si las órdenes del control
remoto llegan de verdad: movimientos del mouse, clics, teclas, pausa, pantalla completa.
Teclas de la página: f = pantalla completa, espacio = pausa, flechas = 5 s, i = cuadro de texto.
"""
import io
import json
import math
import os
import re
import struct
import subprocess
import tempfile
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html><meta charset="utf-8"><title>Video de prueba</title>
<style>
 html,body{margin:0;height:100%;background:#123;color:#fff}
 #box{position:relative;width:640px;height:360px;background:#000}
 #box:fullscreen{width:100vw;height:100vh}
 .quieto{cursor:none}
</style>
<div id="box"><video id="v" src="/tono.wav" autoplay loop style="width:100%;height:100%"></video></div>
<input id="caja" size="40">
<div style="height:3000px">contenido</div>
<script>
const log=(t,d={})=>fetch('/ev',{method:'POST',body:JSON.stringify({t,fs:!!document.fullscreenElement,...d})}).catch(()=>{});
const v=document.getElementById('v'), box=document.getElementById('box');
for (const e of ['play','pause','seeked','ended','error']) v.addEventListener(e,()=>log(e,{ct:v.currentTime}));
let idle;
addEventListener('mousemove',e=>{
  box.classList.remove('quieto'); clearTimeout(idle); idle=setTimeout(()=>box.classList.add('quieto'),800);
  log('mousemove',{x:e.screenX,y:e.screenY});
});
addEventListener('mousedown',e=>log('mousedown',{b:e.button}));
addEventListener('mouseup',e=>log('mouseup',{b:e.button}));
addEventListener('wheel',e=>log('wheel',{dy:e.deltaY}));
const caja=document.getElementById('caja');
caja.addEventListener('input',()=>log('texto',{v:caja.value}));
addEventListener('pagehide',()=>navigator.sendBeacon('/ev',JSON.stringify({t:'cerrada'})));
addEventListener('keydown',e=>{
  log('keydown',{k:e.key,c:e.ctrlKey,a:e.altKey});
  if(e.key==='Escape') caja.blur();
  if(e.target===caja) return;
  if(e.key==='i'){e.preventDefault(); caja.value=''; caja.focus(); log('caja')}
  if(e.key==='f'){document.fullscreenElement?document.exitFullscreen():box.requestFullscreen()}
  if(e.key===' '){e.preventDefault(); v.paused?v.play():v.pause()}
  if(e.key==='ArrowRight') v.currentTime+=5;
  if(e.key==='ArrowLeft') v.currentTime=Math.max(0,v.currentTime-5);
});
document.addEventListener('fullscreenchange',()=>log('fullscreen',{on:!!document.fullscreenElement}));
navigator.mediaSession.metadata=new MediaMetadata({title:'Capitulo de prueba',artist:'Serie de prueba'});
log('listo',{w:innerWidth,h:innerHeight,sw:screen.width,sh:screen.height,dpr:devicePixelRatio});
</script>"""


def _tono(segundos=180, hz=8000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(hz)
        ciclo = b"".join(
            struct.pack("<h", int(6000 * math.sin(2 * math.pi * 200 * i / hz))) for i in range(hz)
        )
        w.writeframes(ciclo * segundos)
    return buf.getvalue()


class Reproductor:
    """Servidor de la página + registro de eventos + navegador."""

    def __init__(self, puerto=9001):
        self.puerto = puerto
        self.eventos = []
        self.tono = _tono()
        self.proc = None
        padre = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _resp(self, code, body, ctype, extra=()):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path.startswith("/tono.wav"):
                    m = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                    total = len(padre.tono)
                    if m:
                        a = int(m[1])
                        b = min(int(m[2] or total - 1), total - 1)
                        return self._resp(206, padre.tono[a:b + 1], "audio/wav", [
                            ("Accept-Ranges", "bytes"),
                            ("Content-Range", f"bytes {a}-{b}/{total}")])
                    return self._resp(200, padre.tono, "audio/wav", [("Accept-Ranges", "bytes")])
                self._resp(200, PAGE.encode(), "text/html; charset=utf-8")

            def do_POST(self):
                cuerpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                ev = json.loads(cuerpo or b"{}")
                ev["ts"] = time.time()
                padre.eventos.append(ev)
                self._resp(200, b"{}", "application/json")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", puerto), H)
        self.httpd.daemon_threads = True
        self.httpd.handle_error = lambda *_: None  # el navegador corta conexiones al cerrarse
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    # --- navegador --------------------------------------------------------
    NAVEGADORES = {
        "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
        "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                   r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
    }

    def abrir(self, nombre):
        exe = next(p for p in self.NAVEGADORES[nombre] if os.path.exists(p))
        perfil = tempfile.mkdtemp(prefix=f"perfil-{nombre}-")
        self.orden = [
            exe, f"--user-data-dir={perfil}", "--no-first-run", "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required", "--disable-sync",
            "--disable-features=msEdgeSidebarV2,msHubApps,EdgeFirstRun"]
        marca = self.marca()
        self.proc = subprocess.Popen([
            *self.orden, "--window-position=0,0", "--window-size=1000,700", "--new-window",
            f"http://127.0.0.1:{self.puerto}/"])
        return self.esperar("listo", marca, 40)

    def otra_pestaña(self):
        marca = self.marca()
        subprocess.Popen([*self.orden, f"http://127.0.0.1:{self.puerto}/?anuncio"])
        return self.esperar("listo", marca, 20)

    def cerrar(self):
        if self.proc:
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            self.proc = None

    # --- eventos ----------------------------------------------------------
    def marca(self):
        return len(self.eventos)

    def desde(self, marca, tipo=None):
        return [e for e in self.eventos[marca:] if tipo is None or e["t"] == tipo]

    def esperar(self, tipo, marca, segundos=3, cumple=lambda e: True):
        fin = time.time() + segundos
        while time.time() < fin:
            for e in self.desde(marca, tipo):
                if cumple(e):
                    return e
            time.sleep(0.03)
        return None
