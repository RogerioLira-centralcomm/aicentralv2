// Before the first site opens: connect it, install the tag, then 24 hours of signals. Simulated APIs.
// Run after building Reports: [SCREENSHOT_DIR=<dir>] node tests/frontend/reports-site-start.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const SITE = '8f1f2c3a-0000-4000-8000-000000000001';
// The same style sheets, in the same order, as cadu_portals/base.html plus app_v1.html.
const styles = ['css/cadu-portals.css', 'css/cadu-shell-tokens.css', 'css/cadu-product-switch.css', 'css/cadu-nav-compact.css', 'css/cadu-app-sidebar.css', 'cadu_connect/react/app.css', 'cadu_connect/react/untitled.css'];
const html = `<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">${styles.map(file => `<link rel="stylesheet" href="/static/${file}">`).join('')}</head><body class="portal portal--connect"><div id="cadu-reports-v1-root" data-user-name="Teste"></div><script src="/static/js/vendor/apexcharts.min.js"></script><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>`;
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  const file = url.pathname.startsWith('/static/cadu_connect/react/') ? path.join(buildDir, url.pathname.slice('/static/cadu_connect/react/'.length))
    : url.pathname.startsWith('/static/') ? path.join(root, 'aicentralv2', url.pathname) : '';
  if (file && fs.existsSync(file)) {
    res.writeHead(200, {'Content-Type': file.endsWith('.css') ? 'text/css' : file.endsWith('.js') ? 'text/javascript' : 'application/octet-stream'});
    return res.end(fs.readFileSync(file));
  }
  res.writeHead(file ? 404 : 200, {'Content-Type': 'text/html; charset=utf-8'});
  return res.end(file ? '' : html);
});


const from = hours => new Date(Date.now() + hours * 3600000).toISOString();
const row = extra => ({id: SITE, label: 'Data Life', allowed_host: 'datalife.com.br', enabled: true, customer_id: 7, sessions_needed: 30, sessions_30d: 4, setup: null, ...extra});
const collecting = row({stage: 'collecting', last_event_at: from(0), opens_at: from(18.5)});
const signals = {collecting: true, now: from(0), first_at: from(-5.5), opens_at: from(18.5), last_at: from(0), signals: 1284,
  kinds: {pages: 210, clicks: 340, scroll: 690, contacts: 12, others: 32}, hours: [40, 180, 320, 260, 390, 94, ...Array(18).fill(0)]};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [];
  const open = async (address, {sites = [], extra = {}, answers = {}, width = 1440} = {}) => {
    const page = await browser.newPage({viewport: {width, height: 900}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    page.calls = []; page.state = {sites, collecting: signals};
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
      page.calls.push(name);
      if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Agência', role: 'admin'}, csrf: 'x', can_manage_access: true, clients: [{id: 1, name: 'Agência'}],
        customers: [{id: 7, name: 'Data Life', status: 'active'}, {id: 8, name: 'Outro', status: 'active'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}, ...extra}});
      if (name === '/supertag/sites') return route.fulfill({json: {sites: page.state.sites}});
      if (name.endsWith('/collecting')) return page.state.collecting ? route.fulfill({json: page.state.collecting}) : route.fulfill({status: 500, json: {error: 'fora'}});
      if (name.endsWith('/verify-install')) return route.fulfill({json: {state: 'waiting'}});
      return route.fulfill({json: answers[name] || {}});
    });
    await page.goto(`${origin}/connect/app/${address}`);
    return page;
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${name}.png`)}) : null;
  const menu = page => page.locator('.cadu-solution-sidebar__nav a').allInnerTexts();
  const SHORT = ['Visão geral', 'Sites e domínios', 'Clientes e contas', 'Conta'];

  // No site: connecting it is the only step, on every screen about the site, and media or campaigns are not mentioned.
  for (const address of ['overview?customer=7', 'journey/live?customer=7', 'alerts?customer=7', 'reports?customer=7']) {
    const page = await open(address);
    await page.getByRole('heading', {name: 'Conecte o site para começar'}).waitFor();
    assert.deepEqual(await menu(page), SHORT);
    assert.equal(await page.locator('main').getByText(/mídia|campanha/i).count(), 0);
    assert.ok(!page.calls.some(name => name.startsWith('/overview')), 'nada é lido à toa');
    if (address.startsWith('overview')) {
      await shot(page, 'inicio-sem-site');
      await page.getByRole('button', {name: 'Conectar site'}).click();
      await page.getByRole('dialog', {name: 'Novo site'}).waitFor();
    }
    await page.close();
  }
  // Clientes e contas opens the same form, not a small one of its own.
  const accounts = await open('settings/accounts?customer=7');
  await accounts.getByRole('region', {name: 'Sites'}).getByRole('button', {name: 'Conectar site'}).click();
  await accounts.getByRole('dialog', {name: 'Novo site'}).waitFor();
  assert.equal(await accounts.getByText('Validar domínio').count(), 0);
  await shot(accounts, 'inicio-clientes-contas');
  await accounts.close();

  // Sites e domínios with other clients' sites on the list still offers to connect this client's own.
  const domains = await open('supertag?customer=7', {sites: [row({customer_id: 8, stage: null})]});
  await domains.getByRole('button', {name: 'Conectar site'}).click();
  await domains.getByRole('dialog', {name: 'Novo site'}).waitFor();
  await domains.close();
  // Fontes de dados is about media, files and CRM; the site has its own group in the menu.
  const sources = await open('data-sources?customer=7', {sites: [row({stage: null, last_event_at: from(0)})], answers: {'/ingest-keys': {keys: []}, '/imports': {imports: []}}});
  await sources.getByRole('heading', {name: 'Arquivos'}).waitFor();
  assert.deepEqual(await sources.locator('main h2').allInnerTexts(), ['Mídia', 'Arquivos', 'Negócio']);
  assert.deepEqual(await sources.locator('.cadu-solution-sidebar__group-label').allInnerTexts().then(list => list.map(text => text.toLowerCase())), ['jornadas', 'site', 'mídia', 'planejamento', 'configurações']);
  await shot(sources, 'inicio-fontes');
  await sources.close();

  // Registered, no signal yet.
  const waiting = await open('overview?customer=7', {sites: [row({stage: 'installing', last_event_at: null})]});
  await waiting.getByRole('heading', {name: 'Aguardando a Super Tag'}).waitFor();
  assert.deepEqual(await menu(waiting), SHORT);
  await shot(waiting, 'inicio-instalacao');
  await waiting.close();

  // First 24 hours: the clock runs, the count follows, and nothing about pages or flows is asked for.
  const page = await open('overview?customer=7', {sites: [collecting]});
  await page.getByRole('heading', {name: 'Conhecendo datalife.com.br'}).waitFor();
  assert.equal(await page.getByRole('heading', {level: 1}).innerText(), 'Primeiras 24 horas');
  const timer = page.getByRole('timer'), before = await timer.innerText();
  assert.match(before, /^18:(30|29):\d\d$/);
  assert.ok((await page.locator('.co-pair').innerText()).includes('1.284'));
  assert.equal(await page.locator('.co-hours i').count(), 24); assert.equal(await page.locator('.co-hours b').count(), 6);
  await shot(page, 'inicio-24h');
  await page.waitForTimeout(1200);
  assert.notEqual(await timer.innerText(), before);
  assert.deepEqual(await menu(page), SHORT);
  assert.ok(!page.calls.some(name => /overview|pages|flow\//.test(name)), page.calls.join(' '));
  const again = () => page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  page.state.collecting = {...signals, signals: 1300}; await again();
  await page.locator('.co-pair').getByText('1.300').waitFor();
  // A failed reading keeps the last count and says so.
  page.state.collecting = null; await again();
  await page.getByText('Sem conexão. Tentando de novo.').waitFor({timeout: 20000});
  assert.ok((await page.locator('.co-pair').innerText()).includes('1.300'));
  // The 24 hours end: the app opens by itself.
  page.state.sites = [row({stage: 'first', last_event_at: from(0)})]; page.state.collecting = {collecting: false, now: from(0)}; await again();
  await page.locator('.co').waitFor({state: 'detached'});
  await page.getByRole('link', {name: 'Fluxos'}).waitFor();
  await page.getByText('Primeiras visitas chegando').waitFor();
  await page.close();

  // Few sessions: said on top of every data screen and next to each chart about the site, with no variation.
  const few = {'/pages/domains': {domains: [{site_id: SITE, label: 'datalife.com.br', host: 'datalife.com.br', enabled: true, metrics: {sessions: 4, visitors: 4, views: 9, conversions: 0}, previous: null, change: {},
    daily: [{date: from(-48).slice(0, 10), sessions: 1, conversions: 0}, {date: from(-24).slice(0, 10), sessions: 3, conversions: 0}], top_pages: [], devices: [], sources: []}]},
    '/overview/compare': {windows: Object.fromEntries(['period', 'period_previous', 'week1', 'week2', 'week3', 'week4', 'week5'].map(key => [key, {start: from(-72).slice(0, 10), end: from(-24).slice(0, 10)}])), site: {period: {sessions: 4, conversions: 0}, period_previous: {sessions: 2, conversions: 0}}, previous_daily: {media: [], site: []}}};
  const first = {sites: [row({stage: 'first', last_event_at: from(0)})], answers: few};
  const early = await open('overview?customer=7', first);
  await early.getByText('4 de 30 sessões para começar a comparar', {exact: false}).waitFor();
  await early.getByText('Poucos dados para comparar').first().waitFor();
  await shot(early, 'inicio-poucos-dados');
  await early.locator('main').hover();
  for (let step = 0; step < 20 && !await early.locator('.rs-trends .rs-few').count(); step++) {await early.mouse.wheel(0, 600); await early.waitForTimeout(150);}
  await early.locator('.rs-trends .rs-few').first().waitFor();
  assert.equal(await early.locator('.rs-few').first().innerText(), 'Poucos dados: 4 de 30 sessões');
  await early.getByText('Poucos dados para comparar').first().waitFor();
  assert.equal(await early.locator('.ov-online .rs-few').count(), 0);
  await early.locator('.rs-trends').scrollIntoViewIfNeeded(); await early.waitForTimeout(400);
  await shot(early, 'inicio-poucos-dados-graficos');
  await early.close();
  for (const address of ['alerts?customer=7', 'events?customer=7']) {
    const other = await open(address, first);
    await other.getByText('Primeiras visitas chegando').waitFor({timeout: 5000}).catch(async () => assert.fail(`${address}: ${(await other.locator('main').innerText()).slice(0, 300)}`));
    await other.close();
  }

  const phone = await open('overview?customer=7', {sites: [collecting], width: 390});
  await phone.getByRole('timer').waitFor();
  assert.ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'cabe no celular');
  await shot(phone, 'inicio-24h-celular');
  await phone.close();

  // Another site already open: only the new one's own screens wait.
  const both = await open(`journey?customer=7&scope_site=${SITE}`, {sites: [collecting, row({id: `${SITE.slice(0, -1)}2`, allowed_host: 'outro.com.br', stage: null, last_event_at: from(0)})]});
  await both.getByRole('timer').waitFor();
  assert.ok((await menu(both)).includes('Fluxos'));
  await both.close();
  assert.deepEqual(errors, []);
  await browser.close(); server.close();
  console.log('reports-site-start: ok');
}
main().catch(error => {console.error(error); process.exit(1);});
