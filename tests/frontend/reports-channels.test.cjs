// Renders Comportamento do site > Canais against simulated APIs. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> node tests/frontend/reports-channels.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const clientId = 1000000000;
const siteId = '8f1f2c3a-0000-4000-8000-000000000001';
const html = `<!doctype html><html data-cadu-theme="light" data-cadu-skin="workspace"><head><meta charset="utf-8">${["css/cadu-portals.css", "css/cadu-shell-tokens.css", "css/cadu-product-switch.css", "css/cadu-nav-compact.css", "css/cadu-app-sidebar.css", "cadu_connect/react/app.css", "cadu_connect/react/untitled.css"].map(name => `<link rel="stylesheet" href="/static/${name}">`).join("")}</head><body class="portal portal--connect"><div id="cadu-reports-v1-root" data-user-name="Teste"></div><script src="/static/js/vendor/apexcharts.min.js"></script><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>`;
const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://127.0.0.1');
  if (url.pathname.startsWith('/static/')) {
    // The portal's own styles and images, so the page looks as it does in the product; the build may be elsewhere.
    const name = url.pathname.slice('/static/'.length);
    const built = path.join(buildDir, name.replace('cadu_connect/react/', ''));
    const file = name.startsWith('cadu_connect/react/') && fs.existsSync(built) ? built : path.join(root, 'aicentralv2/static', name);
    if (!fs.existsSync(file)) {res.writeHead(404); return res.end();}
    const type = {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.png': 'image/png'}[path.extname(file)];
    res.writeHead(200, type ? {'Content-Type': type} : {});
    return res.end(fs.readFileSync(file));
  }
  res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  res.end(html);
});

// CHANNELS_FIXTURE=<json of /journey/channels> shows other numbers (for screenshots); the checks then only cover the layout.
const load = name => process.env[name] ? JSON.parse(fs.readFileSync(process.env[name], 'utf8')) : null;
const fixture = load('CHANNELS_FIXTURE');
const channel = (origin, label, sessions, converted, extra = {}) => ({origin, label, hint: `O que ${label} agrupa.`, sessions, share: sessions / 10, converted_sessions: converted,
  conversion_rate: sessions >= 10 ? converted * 100 / sessions : null, views_per_session: 1.4, single_page_rate: 80, previous_sessions: 100, sessions_change: 12.4,
  daily: [3, 9, 4], types: converted ? [{key: 'whatsapp', label: 'WhatsApp', sessions: converted}, {key: 'signup', label: 'Inscrição', sessions: 7}] : [],
  devices: [{device: 'mobile', label: 'Celular', sessions, share: 100}], campaigns: [], landings: [{site_id: siteId, host: 'exemplo.com.br', path: '/entrada', sessions: 5, converted_sessions: 2}], ...extra});
const channels = {days: ['2026-12-01', '2026-12-02', '2026-12-03'], tech: {coverage: 0, sessions: 0, os: [], browser: [], resolution: []},
  channels: [channel('social', 'Social', 595, 20, {sessions_change: -39}), channel('google_ads', 'Google Ads', 300, 78, {campaigns: [{name: 'matriculas', sessions: 200, converted_sessions: 60, conversion_rate: 30}]}),
    channel('organic', 'Orgânico', 100, 12), channel('referral', 'Referência', 5, 0, {sessions_change: null}), channel('other', 'Outros', 0, 0)],
  totals: {sessions: 1000, converted_sessions: 110, conversion_rate: 11}, previous: {sessions: 1250, converted_sessions: 100, conversion_rate: 8}, changes: {sessions: -20, converted_sessions: 10, conversion_rate: 3},
  quality: {min_sessions: 30, rate_min_base: 10, low_sample: false, gaps: ['2026-11-21', '2026-11-22']}};
const attribution = {cost: null, quality: {}, attribution: {conversions: 110, channels: [{origin: 'google_ads', label: 'Google Ads', first_touch: 80, first_share: 72.7, last_touch: 78, last_share: 70.9, assisted: 2}]}};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const page = await browser.newPage({viewport: {width: 1440, height: 900}});
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
  await page.route('**/connect/api/v2/reports/**', route => {
    const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
    if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: clientId, client_name: 'Cliente', role: 'admin'}, csrf: 'x',
      clients: [{id: clientId, name: 'Cliente'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
    if (name === '/journey/channels') return route.fulfill({json: fixture || channels});
    if (name === '/journey/attribution') return route.fulfill({json: load('ATTRIBUTION_FIXTURE') || attribution});
    if (name === '/supertag/sites') return route.fulfill({json: {sites: [{id: siteId, label: 'Site', allowed_host: 'exemplo.com.br'}]}});
    return route.fulfill({json: {}});
  });
  await page.goto(`${base}/connect/app/journey/channels?scope_site=${siteId}`);
  await page.getByRole('heading', {name: 'Tráfego × conversão por canal'}).waitFor();
  const table = page.locator('.rs-chan__table');
  const shot = name => process.env.SCREENSHOT_DIR && page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, name), fullPage: true});
  const names = () => table.locator('tbody button.rs-chan__name').allInnerTexts();
  if (!fixture) {
    const kpis = await page.locator('.rs-chan__kpi').allInnerTexts();
    for (const [index, expected] of [[0, '1.000'], [0, '-20%'], [1, '110'], [1, '+10%'], [2, '11%'], [2, 'antes: 8%'], [3, 'Google Ads'], [3, '26%']]) assert.ok(kpis[index].includes(expected), `o indicador ${index} deve mostrar "${expected}": ${kpis[index]}`);
    assert.match(await page.locator('.rs-chan__gaps').innerText(), /Medição falhou em 21 nov e 22 nov/);
    const balance = await page.locator('.rs-chan__balance li').allInnerTexts();
    assert.equal(balance.length, 4, 'canal sem visita não aparece');
    for (const expected of ['Google Ads', '30%', '71%']) assert.ok(balance[1].includes(expected), `${expected}: ${balance[1]}`);
    const notes = await page.locator('.rs-chan__notes li').allInnerTexts();
    assert.ok(notes[0].includes('Google Ads converte acima da média') && notes[1].includes('Social traz mais visita que conversão'), notes.join(' | '));
    assert.deepEqual(await names(), ['Social', 'Google Ads', 'Orgânico', 'Referência']);
    assert.ok((await table.locator('tbody tr').nth(3).innerText()).includes('—'), 'base pequena não mostra taxa');
    await table.getByRole('button', {name: 'Taxa'}).click();
    assert.deepEqual((await names()).slice(0, 2), ['Google Ads', 'Orgânico'], 'ordena pela maior taxa');
    assert.equal(await table.locator('th[aria-sort=descending]').innerText(), 'Taxa');
  }
  await table.getByRole('button', {name: 'Google Ads'}).click();
  const detail = page.locator('.rs-chan__detail');
  await detail.waitFor();
  if (!fixture) for (const expected of ['O que Google Ads agrupa.', 'WhatsApp', 'Inscrição', 'matriculas', '/entrada', 'Celular']) assert.ok((await detail.innerText()).includes(expected), `o detalhe deve mostrar "${expected}"`);
  assert.match(await detail.getByRole('link', {name: 'Caminhos'}).getAttribute('href'), /origem=google_ads/);
  await shot('channels.png');
  for (const width of [1024, 390]) {
    await page.setViewportSize({width, height: 844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `a página não rola para o lado em ${width}px`);
    await shot(`channels-${width}.png`);
  }
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-channels: ok');
}
main().then(() => process.exit(0), error => {console.error(error); process.exit(1);});
