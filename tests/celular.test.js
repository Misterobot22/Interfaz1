// Prueba la página del celular en un navegador real contra el servidor real (con un PC simulado).
//   node tests/celular.test.js                    Chrome (Android)
//   BROWSER=webkit node tests/celular.test.js     Safari (iPhone)
const playwright = require(process.env.PLAYWRIGHT || 'playwright');
const { spawn } = require('child_process');
const assert = require('assert');
const fs = require('fs'), net = require('net'), os = require('os'), path = require('path');

const BROWSER = process.env.BROWSER || 'chromium';
const PHONE = playwright.devices[BROWSER === 'webkit' ? 'iPhone 13' : 'Pixel 7'];
const HOME = '127.0.0.1', MOVED = '127.0.0.77', NEWER = '127.0.0.140';
// Sin proxy, que algunos equipos de prueba tienen. Chrome, además, permite inventar el nombre de red del PC
const ARGS = BROWSER === 'chromium' ? ['--proxy-server=direct://'] : [];
const NAMED = [...ARGS, `--host-resolver-rules=MAP *.local ${HOME}`];
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

/* El PC: un proceso con el servidor de verdad, que anota lo que se le pide. */
class PC {
  constructor(port) { this.port = port; this.log = ''; this.data = fs.mkdtempSync(path.join(os.tmpdir(), 'control-')); }
  get config() { return JSON.parse(fs.readFileSync(path.join(this.data, 'config.json'))); }
  async start(address = HOME) {
    this.process = spawn(process.env.PYTHON || 'python3', [path.join(__dirname, 'pc_simulado.py'), address, this.port],
      { env: { ...process.env, CONTROL_REMOTO_DATA: this.data, PYTHONUNBUFFERED: '1', PYTHONUTF8: '1' } });
    const before = this.log.length;
    for (const s of [this.process.stdout, this.process.stderr]) s.on('data', (d) => { this.log += d; });
    await this.until('que arranque', () => this.log.slice(before).includes('Listo en'));
  }
  stop() {
    if (this.process.exitCode !== null || this.process.signalCode) return null;
    return new Promise((r) => { this.process.on('exit', r); this.process.kill('SIGKILL'); });
  }
  async until(what, check, ms = 5000) {
    const start = Date.now();
    while (Date.now() - start < ms) { if (await check()) return Date.now() - start; await wait(25); }
    throw new Error('No ocurrió: ' + what + '\n' + this.log.slice(-1500));
  }
  count(text) { return this.log.split(text).length - 1; }
  done(text, times = 1) { return this.until(text, () => this.count(text) === times); }
}

/* Una dirección de la que no llega respuesta: lo que pasa en una WiFi si ahí ya no hay nadie. */
async function silence(address, port) {
  const open = new Set(), server = net.createServer((s) => { open.add(s); s.on('error', () => {}); });
  await new Promise((r) => server.listen(port, address, r));
  return () => new Promise((r) => { server.close(r); open.forEach((s) => s.destroy()); });
}

const buttons = {
  async 'escanear el código conecta al tiro'({ pc, page }) {
    await page.goto(`http://${HOME}:${pc.port}/#k=${pc.config.key}`);
    await pc.until('conectar', () => page.$('body.on'));
  },
  async 'los botones hacen lo que dicen'({ pc, page }) {
    pc.log = '';
    await page.click('[data-media=toggle]'); await pc.done('toggle ()');
    await pc.until('ícono de reproducir', async () => (await page.getAttribute('#playIcon', 'href')) === '#i-play');
    await page.click('[data-media=jump][data-value="10"]'); await pc.done('seek (7');
    await page.click('[data-vol="4"]'); await pc.done('set_volume (44, None)');
    await pc.until('volumen en pantalla', async () => (await page.textContent('#level')) === '44');
    await page.click('#mute'); await pc.done('set_volume (None, True)');
    await page.click('[data-key=f]'); await pc.done("press ('f',)");
    await page.click('[data-key="ctrl+w"]'); await pc.done("press ('ctrl+w',)");
    await page.fill('#openText', 'gatos & perros'); await page.press('#openText', 'Enter');
    await pc.done('results?search_query=gatos+%26+perros');
    await page.fill('#openText', 'www.ejemplo.cl/serie'); await page.press('#openText', 'Enter');
    await pc.done("open_url ('https://www.ejemplo.cl/serie',)");
    await page.click('nav [data-tab=keys]');
    await page.fill('#typeText', 'ñandú 😀'); await page.click('#typeForm button');
    await pc.done("type_text ('ñandú 😀',)"); await pc.done("press ('enter',)");
  },
  async 'mantener apretado repite, y un toque es uno solo'({ pc, page }) {
    pc.log = '';
    const box = await page.locator('#tab-keys [data-key=backspace]').boundingBox();
    await page.mouse.move(box.x + 20, box.y + 20); await page.mouse.down(); await wait(900); await page.mouse.up();
    await wait(300);
    const held = pc.count("press ('backspace',)");
    assert(held >= 3 && held <= 6, `se repitió ${held} veces`);
    await page.click('#tab-keys [data-key=backspace]'); await wait(200);
    assert.equal(pc.count("press ('backspace',)"), held + 1);
  },
  async 'el panel táctil mueve, hace clic, baja la página y arrastra'({ pc, page, touch }) {
    await page.click('nav [data-tab=mouse]');
    const box = await page.locator('#pad').boundingBox(), x = box.x + 60, y = box.y + 80;
    pc.log = ''; await touch('Start', [[x, y]]);
    for (let i = 1; i <= 20; i++) { await touch('Move', [[x + i * 8, y + i * 3]]); await wait(10); }
    await touch('End', []); await wait(200);
    const moved = [...pc.log.matchAll(/move \((-?\d+), (-?\d+)\)/g)].reduce((s, m) => [s[0] + +m[1], s[1] + +m[2]], [0, 0]);
    assert(moved[0] > 160 && moved[1] > 60 && moved[0] > moved[1], 'movimiento: ' + moved);
    assert.equal(pc.count('button ('), 0, 'deslizar no debe hacer clic');
    pc.log = ''; await touch('Start', [[x, y]]); await wait(40); await touch('End', []); await pc.done("button ('left', 'click')");
    pc.log = ''; await touch('Start', [[x, y], [x + 80, y]]); await wait(40); await touch('End', []); await pc.done("button ('right', 'click')");
    pc.log = ''; await touch('Start', [[x, y], [x + 80, y]]);
    for (let i = 1; i <= 15; i++) { await touch('Move', [[x, y + i * 8], [x + 80, y + i * 8]]); await wait(10); }
    await touch('End', []); await wait(200);
    assert(pc.count('scroll (0, 120)') + pc.count('scroll (0, 240)') >= 3, 'no bajó la página: ' + pc.log);
    assert.equal(pc.count('move ('), 0, 'dos dedos no deben mover el mouse');
    pc.log = ''; const hold = await page.locator('[data-hold=left]').boundingBox();
    await touch('Start', [[hold.x + 30, hold.y + 20]]); await pc.done("button ('left', 'down')");
    await touch('End', []); await pc.done("button ('left', 'up')");
  },
  async 'apagar se puede cancelar y el apagado programado se ve'({ pc, page }) {
    await page.click('nav [data-tab=pc]'); pc.log = '';
    await page.click('[data-power=shutdown]'); await pc.done('shutdown (15,)');
    await page.click('#noteClosing button'); await pc.done('cancel_shutdown ()');
    await pc.until('que se vaya el aviso', async () => !(await page.isVisible('#noteClosing')));
    await page.click('[data-timer="30"]');
    await pc.until('aviso del apagado', async () => /(30:00|29:5\d)/.test(await page.textContent('#noteTimer')));
    await page.click('#noteTimer button');
    await pc.until('cancelado', async () => !(await page.isVisible('#noteTimer')));
  },
  async 'avisa cuando Windows no deja controlar lo de adelante'({ pc, page }) {
    const note = () => page.textContent('#noteBlocked'), visible = (what) => page.isVisible(what);
    await page.evaluate("act('key', { key: 'f1' })");
    await pc.until('aviso', async () => await visible('#noteBlocked') && (await note()).includes('administrador'));
    pc.log = ''; await page.click('#noteBlocked button'); await pc.done("press ('alt+tab',)");
    await pc.until('que se vaya el aviso', async () => !(await visible('#noteBlocked')));
    await page.evaluate("act('key', { key: 'f2' })");
    await pc.until('aviso', async () => await visible('#noteBlocked') && (await note()).includes('desbloquearlo'));
    assert(!(await visible('#noteBlocked button')), 'de la pantalla de bloqueo no se puede salir desde el celular');
    await page.evaluate("act('key', { key: 'f' })");
    await pc.until('que se vaya el aviso', async () => !(await visible('#noteBlocked')));
  },
  async 'un celular nuevo entra con el PIN y queda vinculado'({ pc }) {
    const browser = await playwright[BROWSER].launch({ args: ARGS }), page = await (await browser.newContext(PHONE)).newPage();
    await page.goto(`http://${HOME}:${pc.port}/`); await page.waitForSelector('#login:not([hidden])');
    await page.fill('#pin', pc.config.pin === '111111' ? '222222' : '111111'); await page.click('#pinForm button');
    await pc.until('rechazo', async () => (await page.textContent('#pinError')).includes('incorrecto'));
    await page.fill('#pin', pc.config.pin); await page.click('#pinForm button');
    await pc.until('conectar', () => page.$('body.on'));
    await page.reload(); await pc.until('conectar sin PIN', () => page.$('body.on'));
    await browser.close();
  },
  async 'el celular se queda con el nombre del PC, y si así no conecta vuelve al número'({ pc }) {
    if (BROWSER !== 'chromium') return 'se prueba en Chrome, que permite inventar nombres de red';
    const browser = await playwright.chromium.launch({ args: NAMED });
    const number = `http://${HOME}:${pc.port}/#k=${pc.config.key}`;
    await Promise.all(['Pixel 7', 'iPhone 13'].flatMap((phone) => [true, false].map(async (works) => {
      const page = await (await browser.newContext(playwright.devices[phone])).newPage();
      if (!works) await page.routeWebSocket(/\.local/, (ws) => ws.close());
      let pages = 0; page.on('load', () => pages++);
      await page.goto(number); await page.waitForURL(/\.local/);
      if (!works) await page.waitForURL(number);
      await page.waitForSelector('body.on'); await wait(1500);
      assert.equal(pages, works ? 2 : 3, 'no debe seguir saltando de una dirección a otra');
      assert(page.url().endsWith('/#k=' + pc.config.key), 'la dirección debe quedar limpia, para guardarla: ' + page.url());
    })));
    const page = await (await browser.newContext(PHONE)).newPage();
    await page.route(/\.local/, async (route) => { await wait(600); await route.continue(); });
    await page.goto(number); await page.waitForSelector('body.on'); pc.log = '';
    await page.click('nav [data-tab=pc]'); await wait(1200);
    assert(page.url().startsWith(`http://${HOME}`), 'si ya la está usando, no debe cambiarle la página');
    await browser.close();
    return null;
  },
  async 'desvincular corta el acceso'({ pc, page }) {
    const old = pc.config.key;  // el panel solo atiende a este mismo PC, que aquí es el que prueba
    const reply = await page.request.post(`http://${HOME}:${pc.port}/pc/unlink`, { headers: { 'X-Panel': '1' } });
    assert.equal(reply.status(), 200); assert.notEqual(pc.config.key, old);
    await pc.until('pedir PIN', () => page.isVisible('#login'));
  },
};

const connection = {
  'escanear el código conecta al tiro': buttons['escanear el código conecta al tiro'],
  async 'si el PC se reinicia, vuelve solo; lo que se toca en el corte llega una vez'({ pc, page }) {
    await pc.stop(); await pc.until('notar el corte', async () => !(await page.$('body.on')));
    await wait(1200); pc.log = '';
    const start = pc.start(); await page.click('[data-media=toggle]'); await start;
    await pc.until('reconectar', () => page.$('body.on'), 8000);
    await pc.done('toggle ()'); await wait(1800);
    assert.equal(pc.count('toggle ()'), 1);
  },
  async 'al desconectarse a medio arrastrar, el PC suelta el botón'({ pc, page, touch }) {
    await page.click('nav [data-tab=mouse]'); pc.log = '';
    const hold = await page.locator('[data-hold=left]').boundingBox();
    await touch('Start', [[hold.x + 30, hold.y + 20]]); await pc.done("button ('left', 'down')");
    await page.evaluate(() => { ws.close(); }); await pc.done("button ('left', 'up')");
    await touch('End', []); await pc.until('reconectar', () => page.$('body.on'));
  },
  async 'si el PC cambia de dirección, el acceso de siempre lo encuentra, y lo recuerda'({ pc, context }) {
    await pc.stop(); const dead = await silence(HOME, pc.port); await pc.start(MOVED);
    const times = [];
    for (const limit of [4000, 1500]) {
      const page = await context.newPage();  // el favorito guardado, sin clave en la dirección
      const start = Date.now(); await page.goto(`http://${HOME}:${pc.port}/`, { waitUntil: 'commit' });
      await page.waitForURL(`http://${MOVED}:${pc.port}/#k=${pc.config.key}`, { timeout: 15000 });
      await page.waitForSelector('body.on'); times.push(Date.now() - start);
      assert(times.at(-1) < limit, `demoró ${times.at(-1)} ms`);
      pc.log = ''; await page.click('[data-media=toggle]'); await pc.done('toggle ()');
    }
    await dead();
    return times.join(' y ') + ' ms';
  },
  async 'abierta como app, lo encuentra sin salir de la app'({ pc, context }) {
    const dead = await silence(HOME, pc.port), page = await context.newPage();
    await page.addInitScript(() => Object.defineProperty(navigator, 'standalone', { value: true }));
    await page.goto(`http://${HOME}:${pc.port}/`, { waitUntil: 'commit' }); await page.waitForSelector('body.on');
    assert(page.url().startsWith(`http://${HOME}`)); pc.log = '';
    await page.click('[data-media=toggle]'); await pc.done('toggle ()');
    await dead();
  },
  async 'con el PC recién prendido, entra apenas parte el programa'({ pc, context }) {
    await pc.stop(); const dead = await silence(HOME, pc.port), page = await context.newPage();
    await page.goto(`http://${HOME}:${pc.port}/`, { waitUntil: 'commit' });
    await pc.until('aviso', () => page.isVisible('#lost'), 12000);
    await pc.start(NEWER); const start = Date.now();
    await page.waitForURL(new RegExp(NEWER), { timeout: 12000 }); await page.waitForSelector('body.on');
    await dead();
    return `${Date.now() - start} ms después`;
  },
  async 'al mirar el celular después de horas, conecta sin mostrar el aviso'({ pc, context }) {
    const page = context.pages().at(-1);
    await page.evaluate(() => {
      const real = performance.now.bind(performance); let ahead = 0;
      performance.now = () => real() + ahead;
      window.look = (yes) => {  // guardar el celular en el bolsillo, y volver a mirarlo 9 horas después
        Object.defineProperty(document, 'hidden', { value: !yes, configurable: true });
        if (yes) ahead = 9 * 3600e3;
        document.dispatchEvent(new Event('visibilitychange'));
      };
      look(false);
      new MutationObserver(() => { window.warned = window.warned || !document.querySelector('#lost').hidden; })
        .observe(document.querySelector('#lost'), { attributes: true });
    });
    await pc.stop(); await wait(300); await pc.start(NEWER); await wait(300);
    await page.evaluate(() => look(true)); await page.waitForSelector('body.on', { timeout: 3000 });
    assert(!(await page.evaluate(() => window.warned)), 'no debe aparecer el aviso grande');
  },
  async 'sin PC avisa qué revisar, y se recupera al volver'({ pc, context }) {
    const page = context.pages().at(-1);
    await pc.stop(); await pc.until('aviso', () => page.isVisible('#lost'), 12000);
    await pc.start(NEWER); await pc.until('reconectar', () => page.$('body.on'), 12000);
    assert(!(await page.isVisible('#lost')));
  },
};

/* Dedos de verdad en Chrome; en Safari, Playwright solo permite simular los eventos. */
async function fingers(context, page) {
  if (BROWSER === 'chromium') {
    const cdp = await context.newCDPSession(page);
    return (type, points) => cdp.send('Input.dispatchTouchEvent',
      { type: 'touch' + type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
  }
  return (type, points) => page.evaluate(([kind, list]) => {
    const send = (name, id, [x, y]) => window.target.dispatchEvent(new PointerEvent('pointer' + name,
      { pointerId: id + 5, clientX: x, clientY: y, bubbles: true, pointerType: 'touch', isPrimary: !id }));
    if (kind === 'Start') window.target = document.elementFromPoint(...list[0]);
    if (kind !== 'End') { window.last = list; list.forEach((p, id) => send(kind === 'Start' ? 'down' : 'move', id, p)); }
    else window.last.forEach((p, id) => send('up', id, p));
  }, [type, points]);
}

async function group(tests, port) {
  // Perfil permanente, como el de un celular: conserva la página guardada
  const pc = new PC(port), context = await playwright[BROWSER].launchPersistentContext(path.join(pc.data, 'perfil'),
    { ...PHONE, args: ARGS });
  context.setDefaultTimeout(4000);
  let failed = 0;
  const watch = (p) => {
    p.on('pageerror', (e) => { failed++; console.log('  ✘ ERROR en la página:', e); });
    p.on('dialog', (d) => d.accept());
  };
  context.on('page', watch);
  await pc.start();
  const page = await context.newPage(), touch = await fingers(context, page);
  for (const [name, test] of Object.entries(tests)) {
    const late = wait(40000).then(() => { throw new Error('se quedó pegada'); });
    late.catch(() => {});
    try { const note = await Promise.race([test({ pc, page, context, touch }), late]); console.log(`  ✔ ${name}${note ? ` (${note})` : ''}`); }
    catch (e) { failed++; console.log(`  ✘ ${name}\n${e.message}`); }
  }
  await context.close(); await pc.stop(); fs.rmSync(pc.data, { recursive: true });
  return failed;
}

(async () => {
  const failed = (await Promise.all([group(buttons, 8791), group(connection, 8792)])).reduce((a, b) => a + b);
  console.log(failed ? `${failed} pruebas fallaron` : `Todo bien en ${BROWSER}`);
  process.exit(failed ? 1 : 0);
})();
