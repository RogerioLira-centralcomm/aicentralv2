// The entrance of Visão geral: 5 seconds up to the real numbers, then only what is live or wrong keeps moving. Simulated APIs.
// Run after building Reports: [SCREENSHOT_DIR=<dir>] node tests/frontend/reports-overview-motion.test.cjs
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
  daily: [{date: day(2), sessions: 600, conversions: 60}, {date: day(1), sessions: 400, conversions: 40}], top_pages: [], devices: [],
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
  const open = async (changes = {}, reducedMotion = 'no-preference') => {
    const page = await browser.newPage({viewport: {width: 1440, height: 1500}, reducedMotion});
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    const answers = {...base, ...changes};
    page.answers = answers;
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
      calls.push(`${route.request().method()} ${name}`);
      if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x',
        clients: [{id: 1, name: 'Cliente'}], customers: changes.customers || [], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
      if (answers[name] === 'fail') return route.fulfill({status: 500, json: {error: 'falhou'}});
      return route.fulfill({json: answers[name] || {}});
    });
    await page.goto(`${origin}/connect/app`);
    await page.locator('.ov-page').waitFor();
    await page.locator('.ov-kpis__grid').waitFor();
    page.start = Date.now();
    return page;
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${name}.png`), fullPage: false}) : null;


  const at = (page, ms) => page.waitForTimeout(Math.max(0, page.start + ms - Date.now()));
  const kpi = page => page.locator('.ov-kpis__grid .ov-kpi__value').first().innerText();
  const read = text => Number(text.replaceAll('.', '').replace(',', '.'));
  // Total height of the first chart of the page, axes left out.
  const chartHeight = page => page.locator('.ov-online .apexcharts-area-series').first().evaluate(node => node.getBoundingClientRect().height);
  const running = (page, selector) => page.locator(selector).first().evaluate(node => node.getAnimations().map(item => item.animationName));

  const media = {'/metrics': {days: [mediaDay, {...mediaDay, date: day(2), clicks: 1500, cost: 2500}], totals: mediaDay, currency: 'BRL', by_platform: []}};
  const page = await open({...media, '/alerts': {alerts: [alert(1, 'high', 'Página indisponível'), alert(2, 'medium', 'Queda de conversões')]}});
  await at(page, 700);
  const early = read(await kpi(page)), low = await chartHeight(page);
  await shot(page, 'entrada-1');
  assert.match(await page.locator('.ov-online__now small').first().innerText(), /em 6 horas/, 'só o que é medida conta');
  assert.ok(early > 0 && early < 900, `os números sobem aos poucos (${early})`);
  await at(page, 2000);
  const middle = read(await kpi(page)), half = await chartHeight(page);
  await shot(page, 'entrada-2');
  assert.ok(middle > early && middle < 1000, `e continuam subindo (${middle})`);
  assert.ok(half > low, `o gráfico sobe junto (${low} → ${half})`);
  await at(page, 5700);
  assert.equal(await kpi(page), '1.000', 'em 5 segundos chegam ao valor real');
  assert.ok(await chartHeight(page) >= half);
  assert.equal(await page.locator('.is-rising').count(), 0);
  await shot(page, 'entrada-3');
  // What is wrong keeps asking for attention, and stops under the pointer.
  assert.deepEqual(await running(page, '.ov-alert-list li.is-high .ov-alert-list__icon'), ['ovFlag']);
  assert.deepEqual(await running(page, '.ov-alert-list li.is-medium .ov-alert-list__icon'), []);
  if (process.env.SCREENSHOT_DIR) await page.locator('.ov-alerts').evaluate(node => node.getAnimations({subtree: true}).forEach(item => {item.pause(); item.currentTime = 250;})).then(() => page.locator('.ov-trio').screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'bandeira.png')}));
  await page.locator('.ov-alert-list li.is-high').hover();
  assert.equal(await page.locator('.ov-alert-list li.is-high .ov-alert-list__icon').evaluate(node => getComputedStyle(node).animationPlayState), 'paused');

  // Live: a new reading rolls the number and moves the same chart instead of drawing it again.
  assert.deepEqual(await running(page, '.ov-online .apexcharts-series-markers .apexcharts-marker'), ['rs-live-point']);
  await page.locator('.ov-online svg').first().evaluate(node => {node.dataset.same = 'yes';});
  const line = () => page.locator('.ov-online .apexcharts-area-series path.apexcharts-area').first().getAttribute('d');
  const before = await line();
  page.answers['/overview/online'] = {...online, online: 40, people: 80, points: online.points.map((point, index) => ({...point, people: (index * 3) % 11}))};
  await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await page.waitForTimeout(500);
  const rolling = read(await page.locator('.ov-online__now strong').innerText()), moving = await line();
  await page.waitForTimeout(1600);
  assert.equal(await page.locator('.ov-online__now strong').innerText(), '40');
  assert.ok(rolling > 0 && rolling < 40, `o número ao vivo passa pelos valores do meio (${rolling})`);
  assert.ok(moving !== before && moving !== await line(), 'e a linha caminha até a nova leitura');
  assert.equal(await page.locator('.ov-online svg[data-same]').count(), 1, 'o gráfico é o mesmo');
  assert.deepEqual(await running(page, '.ov-online__now .is-on i'), ['ovLive']);

  // Coming back shows the numbers at once.
  await page.getByRole('link', {name: 'Clientes e contas'}).first().click();
  await page.locator('.ov-page').waitFor({state: 'detached'});
  await page.getByRole('link', {name: 'Visão geral'}).first().click();
  await page.locator('.ov-kpis__grid').waitFor();
  assert.equal(await kpi(page), '1.000');
  assert.equal(await page.locator('.is-entering').count(), 0);
  await page.close();

  // Under the pointer from the start, a page that is down still appears; and a reading that arrives during the entrance does not restart it.
  const early2 = await open({});
  await early2.locator('.ov-pages__grid').hover();
  await at(early2, 2200);
  assert.equal(await early2.locator('.ov-pages__grid i.is-critical').first().evaluate(node => getComputedStyle(node).opacity), '1');
  const risen = await chartHeight(early2);
  early2.answers['/overview/online'] = {...online, points: online.points.map((point, index) => ({...point, people: (index + 1) % 7}))};
  await early2.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
  await early2.waitForTimeout(400);
  assert.ok(await chartHeight(early2) >= risen * .9, 'a linha não volta ao zero');
  await early2.close();

  // Whoever asked the system for less motion gets everything still.
  const still = await open({'/alerts': {alerts: [alert(1, 'high', 'Página indisponível')]}}, 'reduce');
  assert.equal(await kpi(still), '1.000');
  await still.locator('.ov-alert-list li').waitFor();
  assert.deepEqual(await running(still, '.ov-alert-list__icon'), []);
  await still.close();

  assert.deepEqual(errors, []);
  await browser.close();
  server.close();
  console.log('reports-overview-motion: ok');
}

main().catch(error => {console.error(error); process.exit(1);});
