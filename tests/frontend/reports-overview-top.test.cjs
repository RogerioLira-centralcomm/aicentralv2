// Top of the Visão geral (data health, six indicators, monitored pages) against simulated APIs. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> [SCREENSHOT_DIR=<dir>] node tests/frontend/reports-overview-top.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const SITE = '8f1f2c3a-0000-4000-8000-000000000001', OTHER = '8f1f2c3a-0000-4000-8000-000000000002';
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

const ago = minutes => new Date(Date.now() - minutes * 60000).toISOString();
const day = offset => ago(offset * 1440).slice(0, 10);
const siteRow = (id, host) => ({id, label: host, allowed_host: host, customer_id: 7, enabled: true, last_event_at: ago(5)});
const domainRow = (id, host) => ({site_id: id, label: host, host, enabled: true, metrics: {sessions: 1000, visitors: 900, views: 1200, conversions: 100}, previous: null, change: {},
  daily: [{date: day(2), sessions: 600, visitors: 500, conversions: 60}, {date: day(1), sessions: 400, visitors: 380, conversions: 40}], top_pages: [], devices: [],
  sources: [{platform: 'meta', label: 'Meta Ads', sessions: 600, conversions: 20}, {platform: 'google', label: 'Google Ads', sessions: 300, conversions: 75}]});
const keys = ['period', 'period_previous', 'week1', 'week2', 'week3', 'week4', 'week5', 'week6'];
const windows = value => Object.fromEntries(keys.map(key => [key, value]));
const compare = {currency: null, media: null, previous_daily: {media: [], site: []}, windows: {...windows({start: day(9), end: day(1)}), week1: {start: '2026-12-14', end: '2026-12-20'}, week2: {start: '2026-12-07', end: '2026-12-13'},
    week3: {start: '2026-11-30', end: '2026-12-06'}, week4: {start: '2026-11-23', end: '2026-11-29'}, week5: {start: '2026-11-16', end: '2026-11-22'}},
  site: {...windows({sessions: 1000, visitors: 900, conversions: 100}), period_previous: {sessions: 1000, visitors: 900, conversions: 80},
    week1: {sessions: 1200, visitors: 900, conversions: 150}, week2: {sessions: 800, visitors: 700, conversions: 100}}};
const alert = (id, severity, title) => ({id, severity, title, status: 'open', allowed_host: 'exemplo.com.br', page_path: `/pagina-${id}`, site_id: SITE});
const pageRow = (index, vital = 'stable', extra = {}) => ({host: 'exemplo.com.br', path: `/curso-${index}`, label: `Curso ${index}`, vital, reason: null, average_ms: 700, uptime: 100, http_status: 200, last_checked_at: ago(4), ...extra});
const board = pages => {
  const count = vital => pages.filter(item => item.vital === vital).length;
  return {pages, average_ms: 800, last_checked_at: pages[0]?.last_checked_at || null,
    summary: {critical: count('critical'), attention: count('attention'), stale: count('stale'), stable: count('stable'), total: pages.length}};
};
const stable = count => Array.from({length: count}, (_, index) => pageRow(index));
const forecast = {ready: true, can_run: true, current: null, latest: {data_day: day(1), result: {forecast: {horizons: {30: {conversions: {total: 118, range80: [96.4, 141.2]}}}}}}};
const online = {generated_at: ago(0), online: 0, people: 41, peak: 6, hours: 6, slot_minutes: 5, active_seconds: 90,
  points: Array.from({length: 72}, (_, index) => ({at: ago((71 - index) * 5), people: index % 7}))};
const base = {
  '/overview/online': online,
  '/pages/domains': {domains: [domainRow(SITE, 'exemplo.com.br')]}, '/overview/compare': compare, '/supertag/sites': {sites: [siteRow(SITE, 'exemplo.com.br')]}, '/ingest-keys': {keys: []},
  '/alerts': {alerts: []}, '/alerts/summary': {lost_conversions: 12, tabs: {incidents: 0, monitors: 23, opportunities: 0}}, '/forecast': forecast,
  '/alerts/pages': board([pageRow('a', 'critical', {path: '/matricula', reason: 'offline', http_status: 503}), pageRow('b', 'attention', {path: '/cursos', reason: 'slow', average_ms: 3400}), ...stable(20)]),
  '/alerts/monitors': {urls: [], monitors: [], summary: {}, rules: []},
};
const mediaDay = {date: day(1), impressions: 90000, clicks: 3000, cost: 4500, conversions: 60};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [], calls = [];
  let hold = false;
  const open = async (changes = {}, viewport = {width: 1440, height: 1000}) => {
    const page = await browser.newPage({viewport, reducedMotion: 'reduce'});
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    const answers = {...base, ...changes};
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
      calls.push(`${route.request().method()} ${name}`);
      if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x',
        clients: [{id: 1, name: 'Cliente'}], customers: changes.customers || [], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
      if (hold && new URL(route.request().url()).searchParams.get('customer_id') === '2') return undefined;   // never answers
      if (answers[name] === 'fail') return route.fulfill({status: 500, json: {error: 'falhou'}});
      return route.fulfill({json: answers[name] || {}});
    });
    await page.goto(`${origin}/connect/app`);
    await page.locator('.ov-page').waitFor();
    await page.locator('.ov-datahealth').waitFor();
    await page.waitForLoadState('networkidle');
    return page;
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${name}.png`), fullPage: true}) : null;
  const has = (text, ...expected) => expected.forEach(item => assert.ok(text.includes(item), `deve mostrar "${item}": ${text}`));

  let page = await open();
  const cards = await page.locator('.ov-kpis__grid .ov-kpi').allInnerTexts();
  assert.equal(cards.length, 6, 'sem mídia são seis indicadores');
  has(cards[2], 'Taxa de conversão', '10%', 'antes: 8%');
  has(cards[3], 'Google Ads', '75% das conversões');
  has(cards[4], 'Conversões em risco', '12');
  has(cards[5], '118', '96 a 141');
  has(await page.locator('.ov-pages').innerText(), '20 de 22', '/matricula', 'erro 503', '/cursos', '3,4 s');
  assert.equal(await page.locator('.ov-pages__grid i').count(), 22);
  // Nobody at this very moment is normal on a small site: the last 6 hours stay next to the zero, above the visitors of each day of the period.
  await page.locator('.ov-online__now').waitFor();
  has(await page.locator('.ov-online').innerText(), 'Online agora', '0', 'pessoas online', '41 pessoas nas últimas 6 horas', 'visitantes por dia de');
  assert.match(await page.locator('.ov-online__chart').getAttribute('aria-label'), /com 500\./, 'visitantes, não visitas');
  await page.locator('.ov-online .apexcharts-area-series path').first().waitFor({state: 'attached'});
  assert.ok((await page.locator('.ov-online a').getAttribute('href')).includes(`journey/live?scope_site=${SITE}`), 'abre o Ao vivo do site');
  // The last whole week against the one before (+50%) and the average of the four before it: (800 + 3 × 1000) / 4 = 950.
  const week = await page.locator('.ov-weeks').innerText();
  has(week, 'Semana a semana', 'De segunda a domingo, 14–20 dez 2026', '1.200', '50%', '26,3%', 'Anterior: 7–13 dez 2026. Média: 4 semanas antes.', 'era 10,5%');
  assert.equal(await page.locator('.ov-weeks__chart li').count(), 5);
  await page.locator('.ov-pages__grid').focus();
  await page.keyboard.press('ArrowRight');
  has(await page.locator('.ov-pages__readout').innerText(), '/matricula', 'fora do ar');
  await shot(page, 'overview');
  const boxes = await page.locator('.ov-trio').evaluate(node => [...node.children].map(child => child.getBoundingClientRect().toJSON()));
  assert.equal(boxes.length, 3);
  boxes.forEach(box => assert.ok(Math.abs(box.width - boxes[0].width) < 1 && Math.abs(box.height - boxes[0].height) < 1 && box.top === boxes[0].top, 'três colunas iguais'));
  has(await page.locator('.ov-datahealth').innerText(), 'Dados em dia');
  await page.locator('.ov-datahealth').click();
  has(await page.locator('.ov-datahealth__dialog').innerText(), 'exemplo.com.br');
  await shot(page, 'overview-health');
  await page.keyboard.press('Escape');
  await page.getByRole('link', {name: 'Ver monitores'}).click();
  await page.locator('[data-cadu-tab="monitors"].is-active').waitFor();
  await page.close();

  // Alerts: the worst first, three at most, without a colored background; a new site has nothing to compare with yet.
  const nothing = {sessions: 0, visitors: 0, conversions: 0};
  page = await open({'/alerts': {alerts: [alert(1, 'low', 'Aviso'), alert(2, 'high', 'Página indisponível'), alert(3, 'high', 'Página lenta para o visitante'), alert(4, 'medium', 'Queda de conversões')]},
    '/overview/compare': {...compare, site: {...compare.site, week2: {...nothing, sessions: 90}, week3: nothing, week4: nothing, week5: nothing, week6: nothing}}});
  assert.deepEqual((await page.locator('.ov-alert-list strong').allInnerTexts()).map(text => text.replace(/\s+/g, ' ')), ['Severidade alta: Página indisponível', 'Severidade alta: Página lenta para o visitante', 'Severidade média: Queda de conversões']);
  assert.equal(await page.locator('.ov-alert-list li').first().evaluate(node => getComputedStyle(node).backgroundColor), 'rgba(0, 0, 0, 0)');
  has(await page.locator('.ov-alerts').innerText(), 'Ver todos os 4');
  has(await page.locator('.ov-weeks').innerText(), 'A comparação aparece quando houver uma semana anterior inteira');
  await shot(page, 'overview-alerts');
  await page.close();

  page = await open({'/alerts/pages': board(stable(22)), '/alerts/summary': {lost_conversions: 0}, '/forecast': {ready: true, can_run: true, latest: null},
    '/ingest-keys': {keys: [{id: 1, label: 'Google Ads', source_kind: 'google_ads_script', last_used_at: ago(5000)}]},
    '/metrics': {days: [mediaDay], totals: mediaDay, currency: 'BRL', by_platform: []}});
  has(await page.locator('.ov-pages').innerText(), '22 de 22', 'páginas estáveis');
  assert.equal(await page.locator('.ov-pages__problems').count(), 0);
  assert.equal(await page.locator('.ov-kpis__row .ov-kpi').count(), 5, 'com mídia, a faixa de campanhas vem abaixo');
  await shot(page, 'overview-media');
  has(await page.locator('.ov-kpis__grid').innerText(), 'Gerar previsão', 'Nenhuma perda medida nos alertas abertos');
  has(await page.locator('.ov-datahealth').innerText(), '1 fonte atrasada');
  await page.close();

  page = await open({'/alerts/pages': board(stable(3).map(item => ({...item, vital: 'stale', reason: 'stale', last_checked_at: ago(300)}))), '/ingest-keys': 'fail', '/alerts/summary': 'fail', '/forecast': 'fail',
    '/supertag/sites': {sites: [siteRow(SITE, 'exemplo.com.br')]}});
  const stopped = await page.locator('.ov-pages').innerText();
  has(stopped, 'Sem leitura recente');
  assert.ok(!/est[áa]ve/.test(stopped), 'monitor parado nunca parece saudável');
  has(await page.locator('.ov-datahealth').innerText(), 'indisponível');
  has(await page.locator('.ov-kpis__grid').innerText(), 'Não foi possível ler os alertas', 'Previsão indisponível');
  await page.close();

  // A refresh that fails keeps the last reading on screen.
  page = await open();
  await page.locator('.ov-online__now').waitFor();
  await page.route('**/overview/online*', route => route.fulfill({status: 502, json: {error: 'falhou'}}));
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.locator('.ov-online__stale').waitFor();
  has(await page.locator('.ov-online').innerText(), '41 pessoas nas últimas 6 horas', 'Sem atualizar desde');
  assert.equal(await page.locator('.ov-online .rs-error').count(), 0, 'a última leitura fica na tela');
  await page.close();

  // Another period: the days on screen stay as they are until its own numbers arrive, never the old days on the new dates.
  page = await open();
  await page.locator('.ov-online__chart svg').waitFor();
  const card = () => page.locator('.ov-online').innerText();
  const first = await card();
  let release;
  const held = new Promise(resolve => {release = resolve;});
  await page.route('**/pages/domains*', async route => {await held; await route.fallback();});
  await page.evaluate(() => {history.pushState({}, '', '/connect/app?period=last-month'); dispatchEvent(new PopStateEvent('popstate'));});
  await page.waitForTimeout(500);
  assert.equal(await card(), first, 'nada muda enquanto o novo período carrega');
  release();
  await page.waitForFunction(text => document.querySelector('.ov-online').innerText !== text, first);
  await page.close();

  page = await open({'/overview/online': 'fail'});
  await page.locator('.ov-online').getByText('Não foi possível ler quem está online agora').waitFor();
  assert.equal(await page.locator('.ov-kpis__grid .ov-kpi').count(), 6, 'o resto da página continua');
  await page.close();

  page = await open({'/alerts/pages': board([pageRow('pdf', 'critical', {reason: 'offline', http_status: 200})])});
  has(await page.locator('.ov-pages').innerText(), 'responde, mas não com uma página');
  await page.close();

  page = await open({'/alerts/pages': board([]), '/supertag/sites': {sites: [siteRow(SITE, 'exemplo.com.br'), siteRow(OTHER, 'outro.com.br')]},
    '/pages/domains': {domains: [domainRow(SITE, 'exemplo.com.br'), domainRow(OTHER, 'outro.com.br')]}});
  has(await page.locator('.ov-pages').innerText(), 'Nenhuma página monitorada ainda');
  has(await page.locator('.ov-kpis__grid').innerText(), 'Escolher site');
  await page.close();

  // Switching client: nothing of the previous one stays on screen while the new one loads.
  page = await open({customers: [{id: 1, name: 'Um'}, {id: 2, name: 'Dois'}],
    '/supertag/sites': {sites: [{...siteRow(SITE, 'exemplo.com.br'), customer_id: 1}, {...siteRow(OTHER, 'outro.com.br'), customer_id: 2}]}});
  await page.evaluate(() => {history.pushState({}, '', '/connect/app?customer=1'); dispatchEvent(new PopStateEvent('popstate'));});
  await page.getByText('/matricula').first().waitFor();
  hold = true;
  await page.evaluate(() => {history.pushState({}, '', '/connect/app?customer=2'); dispatchEvent(new PopStateEvent('popstate'));});
  await page.getByText('/matricula').first().waitFor({state: 'detached'});
  assert.equal(await page.locator('.ov-datahealth').count(), 0, 'o selo espera as fontes do novo cliente');
  hold = false;
  await page.close();

  for (const width of [390, 820, 1180]) {
    page = await open({}, {width, height: 900});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `cabe em ${width}px`);
    await shot(page, `overview-${width}`);
    await page.close();
  }
  assert.ok(!calls.some(call => call.startsWith('POST')), 'abrir a Visão geral nunca inicia uma previsão');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-overview-top: ok');
}
main().then(() => process.exit(0), error => {console.error(error); process.exit(1);});
