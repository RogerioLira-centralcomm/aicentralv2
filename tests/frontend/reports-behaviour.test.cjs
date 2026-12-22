// Comportamento do site → Visão geral: one reading, no block repeated from the other tabs, and the 5-second entrance of Visão geral. Simulated APIs.
// Run after building Reports: [SCREENSHOT_DIR=<dir>] [FIXTURE=<json>] node tests/frontend/reports-behaviour.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {behaviour} = require('./reports-behaviour.fixture.cjs');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const SITE = process.env.FIXTURE ? JSON.parse(fs.readFileSync(process.env.FIXTURE)).site_id : '8f1f2c3a-0000-4000-8000-000000000001';
const OTHER = '8f1f2c3a-0000-4000-8000-000000000002';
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


const row = {id: SITE, label: 'exemplo.com.br', allowed_host: 'exemplo.com.br', customer_id: 7, enabled: true, last_event_at: new Date().toISOString()};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [];
  const open = async (body, {reducedMotion = 'reduce', viewport = {width: 1440, height: 1000}} = {}) => {
    const page = await browser.newPage({viewport, reducedMotion});
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
      return route.fulfill({json: name === '/bootstrap' ? {ready: true, client: {client_id: 1, client_name: 'Cliente', role: 'admin'}, csrf: 'x', clients: [{id: 1, name: 'Cliente'}],
        customers: [{id: 7, name: 'Cliente', status: 'active'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}
        : name === '/supertag/sites' ? {sites: [row, {...row, id: OTHER, label: 'outro.com.br', allowed_host: 'outro.com.br'}]} : name === '/journey/overview' ? body : {}});
    });
    await page.goto(`${origin}/connect/app/journey?scope_site=${SITE}`);
    return page;
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${name}.png`), fullPage: true}) : null;
  const body = process.env.FIXTURE ? JSON.parse(fs.readFileSync(process.env.FIXTURE)) : behaviour(SITE);

  for (const [name, viewport] of [['computador', {width: 1440, height: 1000}], ['tablet', {width: 820, height: 1100}], ['celular', {width: 390, height: 844}]]) {
    const page = await open(body, {viewport});
    await page.locator('.rs-behave__week').waitFor();
    await page.waitForTimeout(300);
    await shot(page, `comportamento-${name}`);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${name}: nada passa da largura da tela`);
    const over = await page.locator('.rs-journey-overview .rs-section').evaluateAll(nodes => nodes.filter(node => [...node.querySelectorAll('table,.rs-behave__week')].some(item => item.getBoundingClientRect().right > node.getBoundingClientRect().right + 1)).map(node => node.querySelector('h2').textContent));
    assert.deepEqual(over, [], `${name}: nenhuma tabela passa do cartão`);
    const cut = await page.locator('.rs-behave__shares tbody th>span:not(.rs-chan__icon)').evaluateAll(nodes => nodes.filter(node => node.scrollWidth > node.clientWidth + 1).map(node => node.textContent));
    assert.deepEqual(cut, [], `${name}: nomes inteiros`);
    assert.equal(await page.locator('.rs-metric:visible').count(), 5, `${name}: os cinco números aparecem`);
    if (name === 'computador') {
      const heights = await page.locator('.rs-behave__row').evaluateAll(rows => rows.map(item => [...item.children].map(child => Math.round(child.getBoundingClientRect().height))));
      heights.forEach(([left, right]) => assert.equal(left, right, 'os cartões de cada linha têm a mesma altura'));
    }
    if (name === 'computador' && !process.env.FIXTURE) {
      const kpis = (await page.locator('.rs-metric').allInnerTexts()).map(text => text.replace(/\s+/g, ' '));
      for (const [index, expected] of [[0, '13,6 mil'], [0, '22,8%'], [2, '1,4 por sessão'], [2, '17,4%'], [3, '1.707'], [3, '11,4% das sessões'], [4, '16% das sessões']]) assert.ok(kpis[index].includes(expected), `${expected}: ${kpis[index]}`);
      const text = await page.locator('.rs-journey-overview').innerText();
      assert.match(text, /Mais movimento: terça, às 20h, com cerca de 46 visitas/);
      for (const gone of ['Conteúdos em destaque', 'Páginas mais vistas']) assert.ok(!text.includes(gone), `${gone} fica na sua aba`);
      assert.ok((await page.getByRole('row', {name: /^\/uma\/pagina/}).innerText()).includes('—'), 'base pequena não vira taxa');
      assert.equal(await page.getByRole('row', {name: /Redes sociais/}).count(), 0, 'só os cinco maiores canais');
    }
    await page.close();
  }

  const quiet = await open(behaviour(SITE, {hours: []}));
  await quiet.getByText('Ainda não há visitas suficientes').waitFor();
  await quiet.close();
  const none = await open(behaviour(SITE, {totals: {...behaviour(SITE).totals, sessions: 0}}));
  await none.getByText('Sem visitas no período').waitFor();
  await none.close();

  // Another site: the numbers of the previous one leave the screen at once.
  const other = await open(behaviour(SITE));
  await other.locator('.rs-behave__week').waitFor();
  await other.route('**/journey/overview?**', async route => {await new Promise(resolve => setTimeout(resolve, 1500)); return route.fulfill({json: behaviour(OTHER, {totals: {...behaviour(OTHER).totals, conversions: 42}})});});
  await other.locator('.rs-sidebar-client .rs-picker__trigger').last().click();
  await other.getByText('outro.com.br').last().click();
  await other.locator('.rs-placeholder').first().waitFor();
  assert.ok(!(await other.locator('.rs-journey-overview').innerText()).includes('1.707'), 'os números do site anterior não ficam sob o novo nome');
  await other.locator('.rs-metric', {hasText: '42'}).first().waitFor();
  await other.close();

  // The entrance: the numbers start below the real ones and reach them in 5 s; coming back shows them at once.
  const moving = await open(body, {reducedMotion: 'no-preference'});
  await moving.locator('.is-entering .rs-behave__week').waitFor();
  const sessions = () => moving.locator('.rs-metric').nth(3).locator('.rs-metric__value').innerText().then(text => Number(text.replace('.', '')));
  assert.ok(await sessions() < body.totals.conversions, 'o número começa abaixo do real');
  await moving.waitForTimeout(900);
  await shot(moving, 'comportamento-entrando');
  await moving.waitForTimeout(4600);
  assert.equal(await sessions(), body.totals.conversions);
  await moving.getByRole('link', {name: 'Ver canais'}).click();
  await moving.locator('.rs-journey-overview').waitFor({state: 'detached'});
  await moving.goBack();
  await moving.locator('.rs-behave__week').waitFor();
  assert.equal(await moving.locator('.is-entering').count(), 0, 'a entrada acontece uma vez');
  assert.equal(await sessions(), body.totals.conversions);

  assert.deepEqual(errors, []);
  await browser.close();
  server.close();
  console.log('ok');
}
main().catch(error => {console.error(error); process.exit(1);});
