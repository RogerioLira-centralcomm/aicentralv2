// One loading for every screen: a single circle, blocks that keep their place, parts read only when the person scrolls to them
// and the last numbers at once when coming back. Simulated APIs, answered one by one. Run after building Reports:
//   [SCREENSHOT_DIR=<dir>] node tests/frontend/reports-loading.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {behaviour} = require('./reports-behaviour.fixture.cjs');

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

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [];
  const answers = {...base, '/alerts': {alerts: [alert(1, 'high', 'Página indisponível')]},
    '/journey/overview': behaviour(SITE),
    '/journey/channels': {channels: Array.from({length: 7}, (_, index) => ({origin: `o${index}`, label: `Origem ${index}`, sessions: 100, converted_sessions: 10, conversion_rate: 10, views_per_session: 1.2,
      single_page_rate: 50, daily: [50, 50], devices: [], campaigns: [], landings: [], types: []})), days: [day(2), day(1)], totals: {sessions: 700, converted_sessions: 70, conversion_rate: 10}, previous: null, changes: null,
      quality: {min_sessions: 30, rate_min_base: 10, gaps: []}, tech: {sessions: 0, coverage: 0, os: [], browser: [], resolution: []}}};
  /** `held` readings only answer after release(name); `counts` says how many times each one was asked for. */
  const open = async (address, held, viewport = {width: 1440, height: 900}) => {
    const page = await browser.newPage({viewport, reducedMotion: 'reduce'});
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    const waiting = new Map(held.map(name => [name, []])), counts = {};
    // Every frame: how many circles are on screen at the same time.
    await page.addInitScript(() => {
      window.mostCircles = 0;
      const look = () => {
        const shown = [...document.querySelectorAll('.rs-spinner')].filter(node => node.getClientRects().length).length;
        window.mostCircles = Math.max(window.mostCircles, shown);
        requestAnimationFrame(look);
      };
      requestAnimationFrame(look);
    });
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', async route => {
      const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
      counts[name] = (counts[name] || 0) + 1;
      if (waiting.has(name)) await new Promise(resolve => waiting.get(name).push(resolve));
      const json = name === '/bootstrap' ? {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x', clients: [{id: 1, name: 'Cliente'}],
        customers: [{id: 7, name: 'Cliente', status: 'active'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}} : answers[name] || {};
      return route.fulfill({json}).catch(() => {});
    });
    await page.goto(`${origin}/connect/app${address}`);
    const release = name => {const resolves = waiting.get(name); waiting.delete(name); resolves.forEach(resolve => resolve());};
    const hold = name => waiting.set(name, []);
    return {page, release, hold, counts};
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${name}.png`)}) : null;
  const oneCircle = async (page, where) => assert.equal(await page.evaluate(() => window.mostCircles), 1, `${where}: um círculo por vez`);

  for (const [device, viewport] of [['computador', {width: 1440, height: 900}], ['tablet', {width: 820, height: 1100}], ['celular', {width: 390, height: 844}]]) {
    const {page, release} = await open('', ['/bootstrap', '/pages/domains', '/alerts/pages', '/alerts', '/alerts/summary', '/overview/compare', '/overview/online'], viewport);
    // Nothing yet: the title is already there and one circle waits for the whole screen, without starting again at each step.
    const circle = page.locator('.rs-page-loading .rs-spinner');
    await circle.waitFor();
    await page.getByRole('heading', {level: 1, name: 'Visão geral'}).waitFor();
    const before = await circle.boundingBox();
    const wait = await page.locator('.rs-picker-wait').first().boundingBox();
    release('/bootstrap');
    await page.waitForFunction(() => document.querySelector('.cadu-solution-sidebar')?.innerText.includes('exemplo.com.br') || innerWidth < 1101);
    await page.waitForTimeout(400);
    const pickers = await page.locator('.rs-sidebar-client .rs-picker__trigger').evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().height));
    pickers.slice(0, 1).forEach(height => assert.ok(!wait || Math.abs(height - wait.height) <= 2, `${device}: o seletor chega no espaço reservado (${height} e ${wait.height})`));
    const after = await circle.boundingBox();
    assert.ok(Math.abs(before.x - after.x) < 14 && Math.abs(before.y - after.y) < 40, `${device}: o círculo fica no lugar (${JSON.stringify([before, after])})`);
    await shot(page, `carregando-1-${device}`);
    // The fast part arrives: it shows, the slow numbers keep their place, and the circle goes to the side of the title.
    release('/alerts/summary'); release('/alerts');
    await page.locator('.ov-alert-list li').first().waitFor();
    await page.locator('.rs-busy .rs-spinner').waitFor();
    assert.equal(await page.locator('.rs-page-loading').count(), 0);
    assert.ok(await page.locator('.ov-top.is-waiting .rs-placeholder').count() >= 1, 'os números guardam o lugar');
    await page.waitForTimeout(500);
    await shot(page, `carregando-2-${device}`);
    const trio = await page.locator('.ov-trio').boundingBox();
    ['/pages/domains', '/alerts/pages', '/overview/compare', '/overview/online'].forEach(release);
    await page.locator('.ov-weeks__table').waitFor();
    await page.locator('.ov-online__now').waitFor();
    await page.locator('.rs-busy .rs-spinner').waitFor({state: 'detached'});
    assert.equal(await page.locator('.rs-placeholder').count(), 0);
    if (device === 'computador') {
      const moved = Math.abs((await page.locator('.ov-trio').boundingBox()).y - trio.y);
      assert.ok(moved < 60, `os blocos de baixo quase não saem do lugar (${moved}px)`);
    }
    await shot(page, `carregando-3-${device}`);
    await oneCircle(page, device);
    await page.close();
  }

  // Coming back to a screen shows the last numbers at once, while the new ones are read.
  const {page, hold, release, counts} = await open('', []);
  await page.locator('.ov-kpis__grid').waitFor();
  await page.getByRole('link', {name: 'Relatórios'}).first().click();
  await page.locator('.ov-page').waitFor({state: 'detached'});
  const asked = counts['/pages/domains'];
  hold('/pages/domains');
  await page.getByRole('link', {name: 'Visão geral'}).first().click();
  await page.locator('.ov-kpis__grid').waitFor();
  assert.equal(await page.locator('.rs-page-loading').count(), 0, 'voltar não mostra a tela vazia');
  assert.equal(counts['/pages/domains'], asked + 1, 'e mesmo assim lê os números novos');
  release('/pages/domains');
  await page.locator('.rs-busy .rs-spinner').waitFor({state: 'detached'});
  // Something saved: what was read before may be out of date, so nothing old shows.
  await page.locator('.ov-alert-list button').first().click();
  await page.waitForLoadState('networkidle');
  assert.ok(counts['/alerts/1/acknowledge'], 'o alerta foi atualizado');
  await page.getByRole('link', {name: 'Relatórios'}).first().click();
  await page.locator('.ov-page').waitFor({state: 'detached'});
  hold('/pages/domains');
  await page.getByRole('link', {name: 'Visão geral'}).first().click();
  await page.locator('.ov-top.is-waiting').waitFor();
  await page.close();

  // Comportamento: the blocks are there before the numbers, with one circle by the title, and all of them come in one reading.
  const behave = await open('/journey', ['/journey/overview']);
  await behave.page.getByRole('heading', {name: 'Onde entram e onde desistem'}).waitFor();
  await behave.page.locator('.rs-busy .rs-spinner').waitFor();
  await oneCircle(behave.page, 'comportamento');
  behave.release('/journey/overview');
  await behave.page.locator('.rs-behave__week').waitFor();
  assert.equal(behave.counts['/journey/overview'], 1);
  for (const name of ['/pages/domains', '/journey/navigation', '/journey/content']) assert.equal(behave.counts[name], undefined, `${name} não é lido nesta tela`);
  await behave.page.close();

  // What is below the fold is asked for only on the way to it.
  const below = await open('/journey/channels', [], {width: 1280, height: 300});
  await below.page.locator('.rs-chan__table').waitFor();
  await below.page.waitForTimeout(300);
  assert.equal(below.counts['/journey/attribution'], undefined, 'a atribuição espera a rolagem');
  await below.page.locator('.rs-later').last().scrollIntoViewIfNeeded();
  await below.page.waitForFunction(() => !document.querySelector('.rs-later'));
  await below.page.waitForTimeout(200);
  assert.equal(below.counts['/journey/attribution'], 1);
  await below.page.close();

  // A reading asked for before something was saved is not shared with the screen opened after it.
  const race = await open('', []);
  await race.page.locator('.ov-alert-list li').first().waitFor();
  await race.page.getByRole('link', {name: 'Relatórios'}).first().click();
  await race.page.locator('.ov-page').waitFor({state: 'detached'});
  race.hold('/pages/domains');
  await race.page.getByRole('link', {name: 'Visão geral'}).first().click();
  await race.page.locator('.ov-alert-list button').first().click();
  await race.page.waitForTimeout(400);
  const before = race.counts['/pages/domains'];
  await race.page.getByRole('link', {name: 'Relatórios'}).first().click();
  await race.page.locator('.ov-page').waitFor({state: 'detached'});
  await race.page.getByRole('link', {name: 'Visão geral'}).first().click();
  await race.page.locator('.ov-page').waitFor();
  await race.page.waitForTimeout(300);
  assert.equal(race.counts['/pages/domains'], before + 1, 'depois de salvar, a leitura é pedida de novo');
  await race.page.close();

  // Without a connection a screen not downloaded yet says so, the app stays, and "Tentar de novo" works when it is back.
  const lost = await open('', []);
  await lost.page.locator('.ov-page').waitFor();
  await lost.page.context().setOffline(true);
  await lost.page.getByRole('link', {name: 'Clientes e contas'}).first().click();
  await lost.page.getByText('Não foi possível exibir esta tela').waitFor();
  assert.ok(await lost.page.locator('.cadu-solution-sidebar').isVisible(), 'o menu continua');
  await lost.page.context().setOffline(false);
  await lost.page.getByRole('button', {name: 'Tentar de novo'}).click();
  await lost.page.getByText('Não foi possível exibir esta tela').waitFor({state: 'detached'});
  await lost.page.waitForTimeout(500);
  assert.equal(await lost.page.getByText('Não foi possível exibir').count(), 0, 'a tela abre quando a conexão volta');
  await lost.page.close();

  // A header button that cannot be downloaded is left out; the screen stays.
  const part = await browser.newPage({viewport: {width: 1440, height: 900}, reducedMotion: 'reduce'});
  await part.route('**/connect/api/v2/reports/**', route => {
    const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
    return route.fulfill({json: name === '/bootstrap' ? {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x', clients: [{id: 1, name: 'Cliente'}],
      customers: [{id: 7, name: 'Cliente', status: 'active'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}} : answers[name] || {}});
  });
  await part.route(/ReportsLibraryList-[^/]*\.js/, route => route.abort());
  await part.goto(`${origin}/connect/app/reports`);
  await part.waitForTimeout(2500);
  assert.ok(await part.locator('.cadu-solution-sidebar').isVisible(), 'o menu continua sem o botão');
  assert.equal(await part.getByText('Não foi possível exibir o Reports').count(), 0);
  await part.close();

  // The app itself cannot be downloaded: the first circle gives way to a message.
  const dead = await browser.newPage();
  await dead.route(/assets\/main-[^/]*\.js/, route => route.abort());
  await dead.route('**/connect/app', route => route.fulfill({contentType: 'text/html', body: html.replace('data-user-name="Teste">', 'data-user-name="Teste"><div class="rs-boot"><div class="rs-page-loading" role="status"><i class="rs-spinner is-large"></i><span>Carregando…</span></div></div>')}));
  await dead.goto(`${origin}/connect/app`);
  await dead.getByRole('button', {name: 'Tentar de novo'}).waitFor();
  assert.equal(await dead.locator('.rs-spinner').count(), 0, 'nenhum círculo sem fim');
  await shot(dead, 'app-sem-conexao');
  await dead.close();

  assert.deepEqual(errors, []);
  await browser.close();
  server.close();
  console.log('Carregamento único ok');
}

main().catch(error => {console.error(error); process.exit(1);});
