// Ao vivo on each kind of screen while a conversion happens: the flow lies down on computer, tablet and phone, the phone
// held upright asks to be turned, and each result makes its cards and its person glow. Run after building the screen:
//   npm run build --prefix frontend/supertag-ao-vivo && node tests/frontend/reports-live-screens.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {busyLive, FLOW} = require('./fixtures-live-busy.cjs');

const statics = '/static/cadu_connect/ao_vivo/';
const build = path.resolve(__dirname, '../../aicentralv2/static/cadu_connect/ao_vivo');
const base = '/connect/public/live/tok/';
const site = JSON.stringify([{id: 's-1', name: 'Escola', domain: 'escola.com.br'}]).replace(/"/g, '&quot;');
const html = `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="${statics}app.css"></head><body><div id="app" data-site-id="s-1" data-sites="${site}" data-public-base="${base}" data-expires-at="2027-01-20T12:00:00Z"></div><script type="module" src="${statics}app.js"></script></body></html>`;
const opened = Date.now();
const server = http.createServer((req, res) => {
  const {pathname, searchParams} = new URL(req.url, 'http://127.0.0.1');
  const file = pathname.startsWith(statics) && path.join(build, pathname.slice(statics.length));
  if (file && fs.existsSync(file)) {
    res.writeHead(200, {'Content-Type': {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml'}[path.extname(file)] || 'application/octet-stream'});
    return res.end(fs.readFileSync(file));
  }
  const name = pathname.startsWith(base) && pathname.slice(base.length);
  if (!name) { res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'}); return res.end(html); }
  // The hour stays where it was when the test began: every screen meets the same conversion, a few seconds after opening.
  const answer = name === 'live' ? {...busyLive({now: opened, convertAt: -7}), generated_at: new Date().toISOString(), window: searchParams.get('window')}
    : name === 'live/day' ? {sessions: 748, confirmed: 86} : {flows: [FLOW]};
  res.writeHead(200, {'Content-Type': 'application/json'});
  res.end(JSON.stringify(answer));
});

const errors = [];
let browser, url;
async function open(name, width, height, options = {}) {
  const context = await browser.newContext({viewport: {width, height}, hasTouch: name !== 'desktop', isMobile: name !== 'desktop', ...options});
  const page = await context.newPage();
  page.on('pageerror', error => errors.push(`${name}: ${error}`));
  await page.goto(url);
  await page.locator('.liveFunnel').waitFor({timeout: 15000});
  return page;
}
const shot = (page, name) => process.env.SCREENSHOT_DIR && page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, name)});
const fits = async (page, name) => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 1, `${name}: sem rolagem lateral`);
const lying = page => page.locator('.liveFunnel.horizontal').count();

async function celebrates(page, name) {
  await page.locator('.confirmed.glowing').waitFor({timeout: 20000});
  assert.ok(await page.locator('.level.glowing.Conversão').count(), `${name}: a etapa da conversão brilha`);
  assert.ok(await page.locator('.person.glowing.Conversão').count(), `${name}: quem converteu fica marcado`);
  assert.ok((await page.locator('.lastResult').innerText()).match(/Última conversão[\s\S]*(Inscrição enviada|WhatsApp)/), `${name}: mostra a última conversão`);
  await shot(page, `${name}.png`);
}

async function computer() {
  const page = await open('desktop', 1440, 900);
  assert.equal(await lying(page), 1, 'computador: fluxo deitado');
  assert.equal(await page.locator('.rotateNotice').count(), 0, 'computador: sem aviso de virar');
  await celebrates(page, 'desktop');
  assert.ok(await page.locator('.metrics .glowing.Conversão').count(), 'o card de conversões de hoje brilha');
  await page.getByRole('button', {name: 'Mapa 3D'}).click();
  assert.ok(await page.locator('.wires .gold').count(), 'o caminho de quem converteu acende no mapa');
  assert.ok(await page.locator('.place.glowing').count(), 'o resultado acende no mapa');
  await shot(page, 'desktop-mapa.png');
  await page.waitForFunction(() => !document.querySelector('.glowing'), null, {timeout: 12000});    // it ends by itself
  await page.locator('.lastResult').click();
  await page.locator('article.session').waitFor();
  assert.ok((await page.locator('article.session').innerText()).match(/0000050[01]/), 'o card abre a sessão que converteu');
}
async function tablet() {
  const page = await open('tablet', 1024, 768);
  assert.equal(await lying(page), 1, 'tablet deitado: fluxo deitado');
  await celebrates(page, 'tablet');
  await fits(page, 'tablet deitado');
  await page.setViewportSize({width: 768, height: 1024});
  await page.locator('.liveFunnel:not(.horizontal)').waitFor();
  assert.equal(await page.locator('.rotateNotice').count(), 0, 'tablet em pé: o fluxo cabe, sem aviso');
  await fits(page, 'tablet em pé');
}
async function phone() {
  const page = await open('phone', 390, 844);
  await page.getByText('Vire o celular para ver o fluxo animado').waitFor();
  await fits(page, 'celular em pé');
  await shot(page, 'phone-em-pe.png');
  await page.setViewportSize({width: 844, height: 390});
  await page.locator('.center.flat .liveFunnel.horizontal').waitFor();
  assert.equal(await page.locator('.rotateNotice').count(), 0, 'celular deitado: o aviso some');
  await celebrates(page, 'phone');
  await fits(page, 'celular deitado');
  const bottom = await page.locator('.liveFunnel').evaluate(flow => flow.getBoundingClientRect().bottom);
  assert.ok(bottom <= 390, `celular deitado: o fluxo inteiro cabe na tela (vai até ${bottom})`);
  await page.getByRole('button', {name: 'Mapa 3D'}).click();
  await page.waitForTimeout(500);
  await shot(page, 'phone-mapa.png');
  await page.setViewportSize({width: 390, height: 844});
  await page.getByRole('button', {name: 'Ver em pé mesmo'}).click();
  await page.reload();
  await page.locator('.mapFrame').waitFor();      // the screen keeps the view that was open
  assert.equal(await page.locator('.rotateNotice').count(), 0, 'quem dispensou o aviso não o vê de novo');
}
async function still() {
  const page = await open('desktop', 1280, 800, {reducedMotion: 'reduce'});
  await page.locator('.confirmed.glowing').waitFor({timeout: 20000});
  const style = await page.locator('.confirmed.glowing').evaluate(card => [getComputedStyle(card).animationName, getComputedStyle(card).boxShadow]);
  assert.equal(style[0], 'none', 'movimento reduzido: sem animação');
  assert.notEqual(style[1], 'none', 'movimento reduzido: o destaque continua');
}

async function main() {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  url = `http://127.0.0.1:${server.address().port}${base}`;
  browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  await Promise.all([computer(), tablet(), phone(), still()]);
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-live-screens: ok');
}
main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => { server.close(); setTimeout(() => process.exit(), 200); });
