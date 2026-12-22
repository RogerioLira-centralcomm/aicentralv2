// Fluxos: visão geral do fluxo base, abrir o mapa completo e voltar, sem fluxos auxiliares.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const shots = process.env.WIZARD_SHOTS || '';
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/reports_clients_accounts.json'), 'utf8'));
const html = '<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"><link rel="stylesheet" href="/static/cadu_connect/react/untitled.css"></head><body class="portal portal--connect"><div id="cadu-reports-v1-root"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
const types = {'.css': 'text/css', '.js': 'text/javascript', '.webp': 'image/webp', '.png': 'image/png', '.svg': 'image/svg+xml'};
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://x').pathname;
  if (pathname.startsWith('/static/')) {
    const file = path.join(root, 'aicentralv2', pathname);
    if (!file.startsWith(path.join(root, 'aicentralv2', 'static')) || !fs.existsSync(file)) {res.statusCode = 404; return res.end();}
    res.setHeader('content-type', types[path.extname(file)] || 'text/javascript');
    return fs.createReadStream(file).pipe(res);
  }
  res.setHeader('content-type', 'text/html'); res.end(html);
});
const boot = {ready: true, features: {}, csrf: 't', reports: [], link_tests: [], workspace_projects: [], clients: [{client_id: 1, client_name: 'Cliente Teste'}],
  ...fixture.bootstrap, client: {client_id: 1, role: 'admin', client_name: 'Cliente Teste'}, can_manage_clients: true};
const ID = '11111111-1111-4111-8111-111111111111';
const SITE = {id: ID, label: 'Padaria Sol', allowed_host: 'padaria.test', enabled: true, config: {}, config_version: 1, customer_id: 10};
const card = (id, column, type, sessions, extra = {}) => ({id, column, type, sessions, returning: 0, converted: 0, exits: 0, title: id, ...extra});
const BASE = days => ({status: 'ready', site: {id: ID, host: 'padaria.test'}, period_days: days, generated_at: new Date().toISOString(), robots: 7,
  columns: [['source', 'Origens'], ['p1', '1ª página'], ['p2', '2ª página'], ['p3', '3ª página'], ['signal', 'Conversões']].map(([key, label]) => ({key, label})),
  totals: {sessions: 200, returning: 22, converted: 10, rate: 5},
  origins: [{platform: 'direct', label: 'Acesso direto', sessions: 120, converted: 8, rate: 6.7}, {platform: 'google', label: 'Google', sessions: 80, converted: 2, rate: 2.5}],
  nodes: [card('origin:direct', 'source', 'source', 120, {platform: 'direct', title: 'Acesso direto', converted: 8, rate: 6.7}), card('origin:google', 'source', 'source', 80, {platform: 'google', title: 'Google', converted: 2, rate: 2.5}),
    card('p1:/', 'p1', 'page', 150, {path: '/', title: 'Início', exits: 100, converted: 9, has_screen: false}), card('p1:other', 'p1', 'other', 50, {path: '', title: 'Outras páginas', exits: 30, converted: 1}),
    card('p2:/pao', 'p2', 'page', 70, {path: '/pao', title: 'Pão', exits: 40, has_screen: false}), card('p3:/contato', 'p3', 'page', 30, {path: '/contato', title: 'Contato', exits: 30, has_screen: false}),
    card('signal:whatsapp', 'signal', 'signal', 10, {title: 'WhatsApp', by_origin: [{platform: 'direct', label: 'Acesso direto', sessions: 8, share: 80, rate: 6.7}]})],
  edges: [['origin:direct', 'p1:/', 120], ['origin:google', 'p1:/', 30], ['origin:google', 'p1:other', 50], ['p1:/', 'p2:/pao', 70], ['p2:/pao', 'p3:/contato', 30], ['p3:/contato', 'signal:whatsapp', 10]].map(([from, to, sessions]) => ({from, to, sessions, returning: 2}))});

(async () => {
  const {flowBaseSummary} = await import(path.join(root, 'frontend/reports-v1/flowBaseSummary.js'));
  const summary = flowBaseSummary(BASE(30));
  assert.equal(summary.onePage, 130, 'saídas da 1ª página são as visitas de uma página só');
  assert.deepEqual(summary.depth.map(step => step.sessions), [200, 70, 30]);
  assert.equal(summary.entries[0].rate, 6);
  assert.deepEqual(flowBaseSummary({...BASE(30), nodes: [], totals: {sessions: 0, returning: 0, converted: 0}}).depth.map(step => step.share), [0, 0, 0]);

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
    page.setDefaultTimeout(8000);
    const reads = [], errors = [];
    let mode = 'ok';
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/connect/api/**', route => {
      const url = new URL(route.request().url()), pathname = url.pathname.replace('/connect/api/v2/reports', '');
      reads.push(pathname + url.search);
      if (pathname === '/bootstrap') return route.fulfill({json: boot});
      if (pathname === '/supertag/sites') return route.fulfill({json: {sites: [SITE]}});
      if (pathname === `/flow/sites/${ID}/base`) {
        const body = BASE(Number(url.searchParams.get('days')));
        if (mode === 'error') return route.fulfill({status: 404, json: {error: 'Site não encontrado neste cliente.'}});
        return route.fulfill({json: mode === 'empty' ? {...body, totals: {sessions: 0, returning: 0, converted: 0, rate: null}, nodes: [], edges: [], origins: []} : body});
      }
      return route.fulfill({json: {}});
    });
    const address = `http://127.0.0.1:${server.address().port}/connect/app/journey/flows?customer=10&scope_site=${ID}`;
    await page.goto(address);
    const home = page.getByRole('region', {name: 'Visão geral do fluxo base'});
    await home.getByText('Até onde as visitas vão').waitFor();
    for (const gone of ['Novo fluxo', 'Gerar fluxo', 'Revisar e publicar']) assert.equal(await page.getByRole('button', {name: gone}).count(), 0, gone);
    for (const gone of ['Publicados', 'Rascunhos e arquivados', 'Modelos']) assert.equal(await page.getByText(gone, {exact: true}).count(), 0, gone);
    assert.ok(await home.getByText('130 visitas').isVisible());
    assert.ok((await home.getByRole('link', {name: 'Início'}).getAttribute('href')).includes('path=%2F'));
    if (shots) await page.screenshot({path: path.join(shots, 'home-1440.png'), fullPage: true});
    if (shots) {
      for (const [name, width] of [['tablet', 820], ['phone', 390]]) {
        await page.setViewportSize({width, height: 900}); await page.waitForTimeout(150);
        await page.screenshot({path: path.join(shots, `home-${name}.png`), fullPage: true});
      }
    }
    await page.setViewportSize({width: 390, height: 844}); await page.waitForTimeout(100);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'sem rolagem horizontal no celular');
    await page.setViewportSize({width: 1440, height: 1000});

    // O período escolhido vale para a visão geral e para o mapa, que abre sem ler de novo.
    await home.getByLabel('Período').selectOption('7');
    await home.getByText('últimos 7 dias').waitFor();
    const before = reads.filter(item => item.includes('/base')).length;
    await home.getByRole('button', {name: 'Abrir fluxo completo'}).click();
    await page.locator('.flow-base-map .flow-base-dots circle').first().waitFor({state: 'attached'});
    assert.equal(reads.filter(item => item.includes('/base')).length, before);
    assert.equal(await page.getByLabel('Período').inputValue(), '7');
    if (shots) await page.screenshot({path: path.join(shots, 'map-1440.png')});
    await page.goBack();
    await home.waitFor();
    await page.goForward();
    await page.getByRole('button', {name: 'Visão geral'}).click();
    await home.waitFor();

    mode = 'empty'; await page.goto(address);
    await page.getByText('Nenhuma visita neste período').waitFor();
    mode = 'error'; await page.goto(address);
    await page.getByText('Site não encontrado neste cliente.').waitFor();
    assert.deepEqual(errors, []);
    console.log('ok');
  } finally {await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exit(1);});
