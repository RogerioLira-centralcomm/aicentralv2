// Renders the Visão geral against simulated APIs. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> node tests/frontend/reports-overview-origins.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const clientId = 1000000000;
const siteId = '8f1f2c3a-0000-4000-8000-000000000001';
const html = `<!doctype html><html data-cadu-theme="light" data-cadu-skin="workspace"><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"></head><body class="portal--workspace"><div id="cadu-reports-v1-root" data-user-name="Teste"></div><script src="/static/js/vendor/apexcharts.min.js"></script><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>`;
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  if (url.pathname === '/static/js/vendor/apexcharts.min.js') {
    res.writeHead(200, {'Content-Type': 'text/javascript'});
    return res.end(fs.readFileSync(path.join(root, 'aicentralv2/static/js/vendor/apexcharts.min.js')));
  }
  if (url.pathname.startsWith('/static/cadu_connect/react/')) {
    const file = path.join(buildDir, url.pathname.slice('/static/cadu_connect/react/'.length));
    res.writeHead(200, {'Content-Type': file.endsWith('.css') ? 'text/css' : 'text/javascript'});
    return res.end(fs.readFileSync(file));
  }
  res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  res.end(html);
});

// OVERVIEW_FIXTURE=<json {domains, compare}> shows other numbers (for screenshots); the checks then only cover the layout.
const fixture = process.env.OVERVIEW_FIXTURE ? JSON.parse(fs.readFileSync(process.env.OVERVIEW_FIXTURE, 'utf8')) : null;
const day = offset => new Date(Date.now() - offset * 86400000).toISOString().slice(0, 10);
const domains = {previous_available: true, domains: [{site_id: siteId, label: 'Site', host: 'exemplo.com.br', enabled: true,
  metrics: {sessions: 1000, visitors: 900, views: 1200, conversions: 100}, previous: {sessions: 800, visitors: 700, views: 900, conversions: 80}, change: {},
  daily: [{date: day(2), sessions: 600, conversions: 60}, {date: day(1), sessions: 400, conversions: 40}], top_pages: [], devices: [],
  sources: [{platform: 'meta', label: 'Meta Ads', sessions: 600, conversions: 20}, {platform: 'google', label: 'Google Ads', sessions: 300, conversions: 75}]}]};
const windowKeys = ['period', 'period_previous', 'week1', 'week2', 'week3', 'week4', 'week5', 'week6'];
const compare = {currency: null, media_source: null, media: null, previous_daily: {media: [], site: []},
  windows: Object.fromEntries(windowKeys.map(key => [key, {start: day(9), end: day(1)}])),
  site: Object.fromEntries(windowKeys.map(key => [key, {sessions: 1000, visitors: 900, conversions: 100}]))};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const page = await browser.newPage({viewport: {width: 1440, height: 900}, reducedMotion: 'reduce'});
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
  await page.route('**/connect/api/v2/reports/**', route => {
    const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
    if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: clientId, client_name: 'Cliente', role: 'admin'}, csrf: 'x',
      clients: [{id: clientId, name: 'Cliente'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
    if (name === '/pages/domains') return route.fulfill({json: fixture?.domains || domains});
    if (name === '/overview/compare') return route.fulfill({json: fixture?.compare || compare});
    if (name === '/supertag/sites') return route.fulfill({json: {sites: [{id: siteId, label: 'Site', allowed_host: 'exemplo.com.br'}]}});
    return route.fulfill({json: {}});
  });
  await page.goto(`${base}/connect/app`);
  await page.getByRole('heading', {name: 'Tráfego × conversão por origem'}).waitFor();
  const titles = await page.locator('.rs-trends__grid h3').allInnerTexts();
  assert.equal(titles[2], 'Tráfego × conversão por origem', 'é o 3º relatório da tendência diária');
  if (!fixture) {
    const rows = await page.locator('.ov-origins li').allInnerTexts();
    assert.equal(rows.length, 3, 'as duas origens e o que falta para o total');
    assert.ok(!rows[2].includes('converte'), 'o que falta para o total não tem taxa: inclui conversões de visitas de antes do período');
    for (const [index, expected] of [[0, 'Meta Ads'], [0, '60%'], [0, '20%'], [1, 'Google Ads'], [1, '75%'], [1, '25% converte'], [2, 'Outras origens'], [2, '100']]) assert.ok(rows[index].includes(expected), `a origem ${index} deve mostrar "${expected}": ${rows[index]}`);
  }
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'overview.png')});
  await page.setViewportSize({width: 390, height: 844});
  assert.ok(await page.locator('.ov-origins').evaluate(node => node.scrollWidth <= node.clientWidth), 'cabe no celular');
  if (process.env.SCREENSHOT_DIR) {await page.locator('.ov-origins').scrollIntoViewIfNeeded(); await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'overview-mobile.png')});}
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-overview-origins: ok');
}
main().then(() => process.exit(0), error => {console.error(error); process.exit(1);});
