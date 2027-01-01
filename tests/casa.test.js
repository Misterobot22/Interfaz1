// El acceso directo del celular en una red de casa de verdad: router, PC y celular con direcciones
// 192.168. En un número donde no hay nadie, una conexión demora segundos en fallar, y eso es lo que
// pasa cuando el router le cambia la dirección al PC.
//   sudo node tests/casa.test.js      (solo Linux: cada equipo es un espacio de red aparte)
const { chromium, devices } = require(process.env.PLAYWRIGHT || 'playwright');
const { spawn, spawnSync, execSync } = require('child_process');
const assert = require('assert'), fs = require('fs'), os = require('os'), path = require('path');

const PC = 'cr-pc', PHONE = 'cr-celu', ROUTER = 'cr-router', ETC = `/etc/netns/${PHONE}`;
const PYTHON = process.env.PYTHON || 'python3', NAME = os.hostname().toLowerCase() + '.local';
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const run = (...lines) => lines.forEach((line) => execSync(line, { stdio: 'pipe' }));

function build() {
  for (const n of [ROUTER, PC, PHONE]) run(`ip netns add ${n}`, `ip -n ${n} link set lo up`);
  run(`ip -n ${ROUTER} link add br0 type bridge`, `ip -n ${ROUTER} addr add 192.168.1.1/24 dev br0`, `ip -n ${ROUTER} link set br0 up`);
  for (const n of [PC, PHONE]) {
    run(`ip link add ${n} type veth peer name eth0 netns ${n}`, `ip link set ${n} netns ${ROUTER}`,
      `ip -n ${ROUTER} link set ${n} master br0 up`, `ip -n ${n} link set eth0 up`);
  }
  run(`ip -n ${PHONE} addr add 192.168.1.23/24 dev eth0`, `ip -n ${PHONE} route add default via 192.168.1.1`);
  fs.mkdirSync(ETC, { recursive: true });  // el celular busca los nombres como un Android
  fs.writeFileSync(`${ETC}/resolv.conf`, 'nameserver 127.0.0.1\noptions attempts:1\n');
  fs.writeFileSync(`${ETC}/nsswitch.conf`, 'hosts: files dns\n'); fs.writeFileSync(`${ETC}/hosts`, '127.0.0.1 localhost\n');
}
function demolish() {
  for (const n of [ROUTER, PC, PHONE]) spawnSync('ip', ['netns', 'del', n]);
  fs.rmSync(ETC, { recursive: true, force: true });
}

const data = fs.mkdtempSync(path.join(os.tmpdir(), 'casa-')), profile = path.join(data, 'perfil');
let pc, context;
/* Le da una dirección al PC. No tiene puerta de enlace, así que él mismo no sabe cuál es: tiene que
   bastar con la que le contestó al celular. */
function address(ip) {
  run(`ip -n ${PC} addr flush dev eth0`, `ip -n ${PC} addr add ${ip}/24 dev eth0`, `ip -n ${PC} route add 224.0.0.0/4 dev eth0`,
    `ip -n ${PHONE} neigh flush all`);
}
async function start() {
  let log = '';
  pc = spawn('ip', ['netns', 'exec', PC, PYTHON, path.join(__dirname, '../app/server.py'), '--simulate', '--worker'],
    { env: { ...process.env, CONTROL_REMOTO_DATA: data, PYTHONUNBUFFERED: '1', PYTHONUTF8: '1' } });
  pc.stderr.on('data', (d) => { log += d; });
  while (!log.includes('Listo')) { assert(pc.exitCode === null, log); await wait(20); }
}
const stop = () => pc && new Promise((r) => { pc.on('exit', r); pc.kill('SIGKILL'); pc = null; });
const code = () => `http://192.168.1.10:8765/#k=${JSON.parse(fs.readFileSync(path.join(data, 'config.json'))).key}`;

/* Abre el navegador del celular desde cero en esa dirección. Devuelve cuánto demoró en conectar. */
async function open(url) {
  if (context) await context.close();
  context = await chromium.launchPersistentContext(profile, { ...devices['Pixel 7'], args: ['--proxy-server=direct://'] });
  const page = context.pages()[0], begin = Date.now();
  page.goto(url).catch((e) => { page.failed = e.message.split('\n')[0]; });
  page.connected = async (limit, from = begin) => {
    while (!await page.evaluate(() => document.body.classList.contains('on')).catch(() => false)) {
      assert(Date.now() - from < limit, `no entró en ${limit} ms${page.failed ? ': ' + page.failed : ''}`);
      await wait(20);
    }
    return Date.now() - from;
  };
  return page;
}

const tests = {
  async 'el router le cambió la dirección al PC: entra, y la próxima vez ya lo sabe'() {
    address('192.168.1.10'); await start(); const shortcut = code();
    await (await open(shortcut)).connected(3000);
    const times = [];
    for (const ip of ['192.168.1.37', '192.168.1.231']) {
      await stop(); address(ip); await start();
      times.push(await (await open(shortcut)).connected(5000), await (await open(shortcut)).connected(1500));
    }
    return times.join(', ') + ' ms';
  },
  async 'el PC está recién prendido y el programa todavía no se abre'() {
    await stop(); address('192.168.1.52');
    const page = await open(code()); await page.waitForSelector('#lost:not([hidden])', { timeout: 12000 });
    await start(); return `${await page.connected(7000, Date.now())} ms después de abrirse`;
  },
  async 'un Android se queda con el nombre del PC, y ya no depende de su dirección'() {
    const android = spawn(PYTHON, [path.join(__dirname, 'android_falso.py')]);
    await new Promise((r) => android.stdout.once('data', r));
    try {
      await stop(); address('192.168.1.10'); await start();
      const page = await open(code()); await page.waitForURL(`http://${NAME}:8765/#k=*`, { timeout: 5000 }); await page.connected(3000);
      const shortcut = page.url();
      await stop(); address('192.168.1.77'); await start();
      const moved = await (await open(shortcut)).connected(1500);
      await context.close(); context = null; fs.rmSync(profile, { recursive: true });  // borró todo lo guardado
      const empty = await (await open(shortcut)).connected(2500);
      await stop(); address('192.168.1.78'); await start(); android.kill('SIGUSR1');
      return `${moved} ms; con el celular limpio, ${empty} ms; si el nombre falla, ${await (await open(shortcut)).connected(6000)} ms`;
    } finally { android.kill('SIGKILL'); }
  },
};

async function inside() {
  let failed = 0;
  for (const [name, test] of Object.entries(tests)) {
    try { console.log(`  ✔ ${name} (${await test()})`); } catch (e) { failed++; console.log(`  ✘ ${name}\n${e.message}`); }
  }
  if (context) await context.close();
  await stop(); fs.rmSync(data, { recursive: true });
  return failed;
}

if (process.argv[2] === 'celular') {
  inside().then((failed) => process.exit(failed ? 1 : 0));
} else {
  demolish(); let result = { status: 1 };
  try { build(); result = spawnSync('ip', ['netns', 'exec', PHONE, process.execPath, __filename, 'celular'], { stdio: 'inherit' }); } finally { demolish(); }
  process.exit(result.status === null ? 1 : result.status);
}
