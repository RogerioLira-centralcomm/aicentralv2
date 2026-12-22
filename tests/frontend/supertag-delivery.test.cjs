// What the public Super Tag must not lose (source and the minified file actually served): a page hidden and never closed
// (phones), time added after coming back, calls made before the configuration arrives, long Meta click codes, pages
// restored from the browser's memory, browsers without randomUUID, and a server that is failing.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const base = 'https://reports.example.test/connect/public/supertag/v1/delivery';
const cors = {'Access-Control-Allow-Origin': 'https://example.test', 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type'};
const PAGE = `<!doctype html><html><head><meta charset="utf-8"><title>Página</title></head><body><main style="height:3000px"><button id="b">Oi</button></main>
<script async src="https://reports.example.test/v1/supertag.js" data-cadu-site="delivery"></script></body></html>`;

async function open(browser, file, url, {init, configDelay = 0, status = () => 202, clock = false} = {}) {
  const context = await browser.newContext({viewport: {width: 800, height: 600}});
  const page = await context.newPage();
  const sent = [], posts = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  if (clock) await page.clock.install();
  if (init) await page.addInitScript(init);
  await context.route('https://example.test/**', route => route.fulfill({contentType: 'text/html', body: PAGE}));
  await context.route('https://reports.example.test/v1/supertag.js', route => route.fulfill({contentType: 'text/javascript',
    body: fs.readFileSync(path.join(root, 'aicentralv2/static/cadu_connect', file), 'utf8')}));
  await context.route(`${base}/config.json`, async route => {
    if (configDelay) await new Promise(resolve => setTimeout(resolve, configDelay));
    await route.fulfill({headers: cors, json: {site_id: 'delivery', config_version: 1, visibility_enabled: false, audience_days: 90}});
  });
  await context.route(`${base}/collect`, route => {
    const code = status(posts.length);
    posts.push(Date.now());
    if (code < 300) JSON.parse(route.request().postData()).events.forEach(item => sent.push(item));
    return route.fulfill({status: code, headers: cors, json: {}});
  });
  await page.goto(url);
  return {context, page, sent, posts, errors};
}

const ready = page => page.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());
const of = (events, kind) => events.filter(item => item.kind === kind);
async function until(check, message, limit = 4000) {
  for (let spent = 0; spent < limit; spent += 50) {
    if (check()) return;
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  assert.fail(message);
}
const visibility = (page, state) => page.evaluate(value => {
  Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => value});
  document.dispatchEvent(new Event('visibilitychange'));
}, state);

async function hiddenPage(browser, file) {
  const {context, page, sent, errors} = await open(browser, file, 'https://example.test/lp');
  await ready(page);
  await until(() => of(sent, 'page_view').length === 1, `${file}: a página vista sai logo, sem esperar 5 s`, 2500);
  await page.waitForTimeout(200);
  await visibility(page, 'hidden');
  await until(() => of(sent, 'page_leave').length === 1, `${file}: ocultar a página já envia a saída`);
  await visibility(page, 'visible');
  await until(() => of(sent, 'heartbeat').length === 1, `${file}: voltar à aba avisa que a pessoa está ali`, 7000);
  await page.waitForTimeout(300);
  await visibility(page, 'hidden');
  await until(() => of(sent, 'page_leave').length === 2, `${file}: sair de novo atualiza a saída`);
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
  await page.waitForTimeout(200);
  const [first, second, ...rest] = of(sent, 'page_leave');
  assert.equal(rest.length, 0, `${file}: fechar a página já oculta não repete a saída`);
  assert.equal(first.event_id, second.event_id, `${file}: a mesma página mantém o mesmo evento de saída`);
  assert.ok(second.data.duration_ms > first.data.duration_ms, `${file}: com o tempo somado`);
  assert.deepEqual(errors, []);
  // Restored from memory: a new view, with its own leave.
  await visibility(page, 'visible');
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true})));
  await until(() => of(sent, 'page_view').length === 2, `${file}: voltar pelo navegador conta a página`);
  await page.waitForTimeout(100);
  await visibility(page, 'hidden');
  await until(() => of(sent, 'page_leave').length === 3, `${file}: a volta tem a própria saída`);
  assert.notEqual(of(sent, 'page_leave')[2].event_id, first.event_id);
  await context.close();
}

async function earlyCalls(browser, file) {
  const {context, page, sent} = await open(browser, file, 'https://example.test/obrigado', {configDelay: 500});
  await page.waitForFunction(() => window.CaduSuperTag);
  const answers = await page.evaluate(() => [window.CaduSuperTag.getSessionId(), window.CaduSuperTag.trackConversion('lead', {value: 10}),
    window.CaduSuperTag.event('nome inválido')]);
  assert.deepEqual(answers, [null, true, false], `${file}: conversão antes da configuração é guardada`);
  await until(() => of(sent, 'conversion').length === 1, `${file}: e enviada depois`);
  assert.equal(of(sent, 'conversion')[0].data.value, 10);
  assert.equal(sent[0].kind, 'page_view', `${file}: depois da página vista`);
  await context.close();

  const refused = await open(browser, file, 'https://example.test/obrigado', {configDelay: 500});
  await refused.page.waitForFunction(() => window.CaduSuperTag);
  await refused.page.evaluate(() => { window.CaduSuperTag.trackConversion('lead'); window.CaduSuperTag.setConsent(false); });
  await refused.page.waitForTimeout(1000);
  assert.deepEqual(refused.sent, [], `${file}: quem recusa não tem nada enviado, nem o que esperava`);
  await refused.context.close();
}

async function clickCode(browser, file) {
  const code = 'IwY2xjaw' + 'x'.repeat(220);
  const {context, page, sent, errors} = await open(browser, file, `https://example.test/lp?utm_source=facebook&fbclid=${code}`,
    {init: () => { delete Crypto.prototype.randomUUID; }});
  await ready(page);
  await until(() => sent.length > 0, `${file}: funciona sem randomUUID`);
  assert.equal(sent[0].attribution.click_id, code, `${file}: código longo da Meta é guardado`);
  assert.match(sent[0].event_id, /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  assert.deepEqual(errors, []);
  await context.close();
}

async function idleAndFailures(browser, file) {
  const idle = await open(browser, file, 'https://example.test/lp', {clock: true});
  await ready(idle.page);
  await idle.page.clock.runFor(20 * 60 * 1000);
  await until(() => of(idle.sent, 'heartbeat').length > 0, `${file}: presença`);
  await idle.page.waitForTimeout(200);
  const quiet = of(idle.sent, 'heartbeat').length;
  assert.ok(quiet >= 8 && quiet <= 10, `${file}: a presença para depois de 5 minutos sem gesto (${quiet})`);
  await idle.page.mouse.move(50, 50);
  await idle.page.clock.runFor(65 * 1000);
  await until(() => of(idle.sent, 'heartbeat').length >= quiet + 2, `${file}: e volta com um gesto`);
  await idle.context.close();

  const failing = await open(browser, file, 'https://example.test/lp', {clock: true, status: index => index < 3 ? 500 : 202});
  await ready(failing.page);
  for (let step = 0; step < 100; step++) { await failing.page.clock.runFor(1000); await failing.page.waitForTimeout(10); }
  await until(() => of(failing.sent, 'page_view').length === 1, `${file}: o evento chega quando o servidor volta`);
  await failing.context.close();

  const down = await open(browser, file, 'https://example.test/lp', {clock: true, status: () => 503});
  await ready(down.page);
  for (let step = 0; step < 120; step++) { await down.page.clock.runFor(1000); await down.page.waitForTimeout(5); }
  assert.ok(down.posts.length >= 2 && down.posts.length <= 6, `${file}: servidor fora do ar recebe poucas tentativas (${down.posts.length} em 2 minutos)`);
  const attempts = down.posts.length;
  await visibility(down.page, 'hidden');
  await down.page.waitForTimeout(300);
  assert.equal(down.posts.length, attempts, `${file}: com o servidor falhando, ocultar a página não descarta a fila num beacon`);
  await down.context.close();
}

async function main() {
  execFileSync(process.execPath, [path.join(root, 'scripts/build_supertag.mjs'), '--check'], {stdio: 'inherit'});
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const checks = [hiddenPage, earlyCalls, clickCode, idleAndFailures];
  await Promise.all(['cadu-supertag-v1.js', 'cadu-supertag-v1.min.js'].map(async file => { for (const check of checks) await check(browser, file); }));
  await browser.close();
  console.log('supertag-delivery: ok');
}
main().catch(error => { console.error(error); process.exit(1); });
