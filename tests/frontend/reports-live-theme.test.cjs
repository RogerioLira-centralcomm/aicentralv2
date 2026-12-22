// The 3D view of Ao vivo: the sounds follow someone from the entrance to the conversion, the conversion is announced, and
// the look chosen in "Configurações" is saved. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> node tests/frontend/reports-live-theme.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const buildDir = process.env.REPORTS_BUILD_DIR || path.resolve(__dirname, '../../aicentralv2/static/cadu_connect/react');
const site = '8f1f2c3a-0000-4000-8000-000000000001';
const html = '<!doctype html><html data-cadu-skin="workspace"><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"></head><body class="portal--workspace"><div id="cadu-reports-v1-root" data-user-name="Teste"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
const server = http.createServer((req, res) => {
  const {pathname} = new URL(req.url, 'http://127.0.0.1');
  const file = pathname.startsWith('/static/cadu_connect/react/') && path.join(buildDir, pathname.slice(27));
  const found = file && fs.existsSync(file);
  res.writeHead(200, {'Content-Type': !found ? 'text/html; charset=utf-8' : file.endsWith('.css') ? 'text/css' : 'text/javascript'});
  res.end(found ? fs.readFileSync(file) : html);
});
const at = seconds => new Date(Date.now() - seconds * 1000).toISOString();
/** Someone on the site now who went through every stage and called on WhatsApp. */
const converted = id => ({session_id: id, started_at: at(20), last_seen_at: at(1), active: true, current_path: '/contato', origin: 'google', origin_label: 'Google Ads', campaign: null,
  remarketing: false, device: {os: 'Android', browser: 'Chrome', width: 390}, pages: 2, signals: [{kind: 'whatsapp', label: 'Chamou no WhatsApp'}], bot: null, context: {}, engaged_seconds: 9, max_scroll: 70,
  steps: [{kind: 'page_view', path: '/', at: at(20), scroll: 70}, {kind: 'page_view', path: '/contato', at: at(9)}, {kind: 'whatsapp_click', path: '/contato', at: at(3), signal: 'whatsapp'}]});

async function main() {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const page = await browser.newPage({viewport: {width: 1440, height: 900}});
  const errors = [], notes = () => page.evaluate(() => window.notes);
  let arrived = false, saved = null, idle = false, hiddenOne = false, release = null, older = false;
  page.on('pageerror', error => errors.push(error.message));
  await page.addInitScript(() => {
    window.notes = [];
    const create = AudioContext.prototype.createOscillator;
    AudioContext.prototype.createOscillator = function () {
      const oscillator = create.call(this), start = oscillator.start;
      oscillator.start = function (when) { window.notes.push(Math.round(oscillator.frequency.value)); return start.call(this, when); };
      return oscillator;
    };
  });
  await page.route('**/workspace/api/**', route => route.fulfill({json: {}}));
  await page.route('**/connect/api/v2/reports/**', route => {
    const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
    if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x', clients: [{id: 1, name: 'Cliente'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
    if (name === '/supertag/sites') return route.fulfill({json: {sites: [{id: site, label: 'Site', allowed_host: 'escola.com.br'}]}});
    if (name.endsWith('/live/theme/background')) {
      if (route.request().method() !== 'POST') return route.fulfill({status: 404, json: {}});
      return new Promise(done => {release = () => done(route.fulfill({status: 201, json: {id: 'a'.repeat(32)}}));});
    }
    if (name.endsWith('/live/theme')) {
      if (route.request().method() === 'PUT') saved = {csrf: route.request().headers()['x-csrf-token'], ...route.request().postDataJSON()};
      return route.fulfill({json: {site_id: site, theme: saved?.theme || {}}});
    }
    if (name.endsWith('/live')) {
      const sessions = [converted('antiga'), ...(arrived ? [converted('nova')] : []), ...(hiddenOne ? [converted('escondida')] : [])];
      // Converted two hours ago, outside the window until now.
      if (older) sessions.push({...converted('retorno'), started_at: at(7300), steps: converted('retorno').steps.map(step => ({...step, at: at(7200)}))});
      // Away long enough to be off the board.
      if (idle) Object.assign(sessions[0], {active: false, started_at: at(900), last_seen_at: at(600)});
      return route.fulfill({json: {generated_at: at(0), window_minutes: 60, site: {id: site, host: 'escola.com.br'}, offset: 0, page_size: 300, pages: {}, sessions, robots: [], truncated: false,
        totals: {people: sessions.length, people_active: sessions.length, people_with_signal: sessions.length, people_remarketing: 0, people_returning: 0, robots: 0, robots_active: 0}}});
    }
    return route.fulfill({json: {}});
  });
  await page.goto(`http://127.0.0.1:${server.address().port}/connect/app/journey/live?scope_site=${site}`);
  await page.locator('.live-world__canvas canvas').waitFor();
  assert.deepEqual(await notes(), [], 'o som começa desligado');
  await page.getByRole('button', {name: 'Ligar som'}).click();
  await page.getByRole('button', {name: 'Som ligado', exact: true}).waitFor();
  await page.waitForTimeout(400);
  assert.equal(await page.locator('.live-world__wins li').count(), 0, 'quem já estava no site não é anunciado de novo');
  await page.evaluate(() => {window.notes = [];});
  arrived = true;
  await page.locator('.live-world__wins li').waitFor({timeout: 45000});
  assert.match(await page.locator('.live-world__wins').innerText(), /Nova conversão\s*WhatsApp · Google Ads/);
  const played = await notes();
  let last = -1;
  for (const note of [523, 659, 784]) { const place = played.indexOf(note, last + 1); assert.ok(place > last, `entrada e etapas em ordem: ${played}`); last = place; }
  assert.ok(played.includes(1319), 'e o floreio da conversão');

  // Someone who had converted leaves and comes back: the same conversion is not news.
  const wins = async () => (await notes()).filter(note => note === 1319).length;
  await page.waitForTimeout(6000);
  await page.evaluate(() => {window.notes = [];});
  idle = true;
  await page.waitForTimeout(11000);
  idle = false;
  older = true;
  await page.waitForTimeout(29000);
  assert.ok((await notes()).includes(784), 'quem voltou percorre o funil de novo');
  assert.equal(await wins(), 0, 'sem anunciar a conversão antiga');
  // In a background tab nothing is drawn: the sound comes with the data, once.
  await page.evaluate(() => {
    Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
    window.realFrame = window.requestAnimationFrame; window.held = [];
    window.requestAnimationFrame = run => {window.held.push(run); return 0;};
  });
  hiddenOne = true;
  await page.waitForFunction(() => window.notes.includes(1319), null, {timeout: 25000, polling: 300});
  const heard = await wins();
  await page.evaluate(() => {
    delete document.hidden; window.requestAnimationFrame = window.realFrame; window.held.forEach(run => window.requestAnimationFrame(run));
  });
  await page.waitForTimeout(26000);
  assert.equal(await wins(), heard, 'e não repete quando a aba volta');

  await page.getByRole('button', {name: "Configurações"}).click();
  // What is chosen while a picture is on its way stays when it arrives.
  await page.locator('.live-theme input[type=file]').setInputFiles({name: 'a.png', mimeType: 'image/png', buffer: Buffer.from('x')});
  await page.getByRole('button', {name: 'Enviando…'}).waitFor();
  await page.getByRole('radio', {name: 'Escada'}).click();
  release();
  await page.getByRole('button', {name: 'Enviada'}).waitFor();
  assert.equal(await page.getByRole('radio', {name: 'Escada'}).getAttribute('aria-checked'), 'true', 'a imagem não desfaz a escolha');
  await page.getByRole('button', {name: 'Pacientes'}).click();
  await page.getByRole('radio', {name: 'Vidro'}).click();
  await page.keyboard.press('Escape');
  await page.locator('.live-theme').waitFor({state: 'detached'});
  assert.equal(saved, null, 'fechar não salva');
  await page.getByRole('button', {name: "Configurações"}).click();
  assert.equal(await page.getByRole('button', {name: 'Pacientes'}).getAttribute('aria-pressed'), 'false', 'e volta ao que estava salvo');
  await page.getByRole('button', {name: 'Pacientes'}).click();
  await page.getByRole('radio', {name: 'Neon'}).click();
  await page.getByRole('button', {name: 'Salvar', exact: true}).click();
  await page.locator('.live-theme').waitFor({state: 'detached'});
  assert.equal(saved.csrf, 'x');
  assert.deepEqual([saved.theme.characters, saved.theme.funnel, saved.theme.scene], [['people', 'patients'], 'neon', 'night']);
  assert.ok(await page.locator('.live-world__frame.is-dark').count(), 'a cena fica com o que foi salvo');

  // "Neste aparelho": kept without saving, and the screen opens with it.
  const open = () => page.getByRole('button', {name: 'Configurações'}).click();
  await open();
  await page.getByRole('tab', {name: 'Neste aparelho'}).click();
  const sound = page.getByRole('switch', {name: 'Som ligado'});
  assert.ok(await sound.isChecked(), 'o mesmo som do botão da cena');
  await sound.uncheck();
  await page.locator('.live-world__tools').getByRole('button', {name: 'Ligar som'}).waitFor();
  await page.getByLabel('Volume').fill('30');
  await page.getByRole('radio', {name: 'Só conversões'}).click();
  await page.getByLabel('Economizar bateria').check();
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'settings-device.png')});
  await page.getByRole('radio', {name: 'Telas'}).click();
  await page.locator('.live-theme__select select').selectOption('30');
  await page.reload();
  await page.locator('.live-stage').waitFor();
  assert.equal(await page.getByRole('tab', {name: 'Telas'}).getAttribute('aria-selected'), 'true', 'abre na vista escolhida');
  assert.equal(await page.locator('.live-summary select').inputValue(), '30', 'e na janela escolhida');
  await open();
  await page.getByRole('tab', {name: 'Neste aparelho'}).click();
  assert.deepEqual([await page.getByLabel('Volume').inputValue(), await sound.isChecked()], ['30', false]);
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-live-theme: ok');
}
main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => { server.close(); setTimeout(() => process.exit(), 200); });
