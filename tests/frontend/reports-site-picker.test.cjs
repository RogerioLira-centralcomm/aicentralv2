// O seletor do menu: um só, com os sites de todos os clientes; escolher o site escolhe o cliente.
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



const id = n => `${n}${'1'.repeat(7)}-1111-4111-8111-111111111111`;
const site = (n, host, customer) => ({id: id(n), label: host, allowed_host: host, enabled: true, customer_id: customer, stage: null, sessions_30d: 90, sessions_needed: 30, events_30d: n === 3 ? 0 : 900, last_event_at: new Date().toISOString(), setup: {favicon: 'data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="%23175cd3"/></svg>'}});
const SITES = [site(1, 'loja.test', 7), site(2, 'blog.test', 7), site(3, 'farma.test', 8)];
const CUSTOMERS = [{id: 7, name: 'Loja Verão', status: 'active'}, {id: 8, name: 'Rede Farma', status: 'active'}, {id: 9, name: 'Cliente Novo', status: 'active'}, {id: 10, name: 'Antigo', status: 'archived'}];

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [];
  const open = async (address, {sites = SITES, customers = CUSTOMERS, accounts = [], failed = false, declared = '', width = 1440} = {}) => {
    const page = await browser.newPage({viewport: {width, height: 900}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(8000);
    page.on('pageerror', error => errors.push(error.message));
    page.lists = 0;
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const url = new URL(route.request().url()), name = url.pathname.replace('/connect/api/v2/reports', '');
      if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Agência', role: 'admin'}, csrf: 'x', clients: [{id: 1, name: 'Agência'}], customers,
        accounts, campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
      if (name === '/supertag/sites') {
        if (failed) return route.fulfill({status: 500, json: {error: 'fora'}});
        const customer = url.searchParams.get('customer_id');
        if (!customer) page.lists += 1;
        return route.fulfill({json: {sites: customer ? sites.filter(item => String(item.customer_id) === customer) : sites}});
      }
      if (name === '/supertag/site-check') return route.fulfill({json: {favicon: declared}});
      return route.fulfill({json: {}});
    });
    await page.goto(`${origin}/connect/app/${address}`);
    return page;
  };
  const trigger = page => page.locator('.rs-sidebar-client .rs-picker__trigger');
  const rows = page => page.locator('.rs-picker__list > li').allInnerTexts().then(list => list.map(text => text.replace(/^[A-Z]{1,2}\n/, '')));
  const shown = async (page, name) => {await page.waitForFunction(text => document.querySelector('.rs-sidebar-client .rs-picker__name')?.textContent === text, name); assert.equal(await trigger(page).count(), 1);};
  const query = (page, name) => new URL(page.url()).searchParams.get(name);
  const settled = (page, customer, value) => page.waitForFunction(([left, right]) => {const search = new URLSearchParams(location.search); return search.get('customer') === left && search.get('scope_site') === right;}, [customer, value]);

  // One chooser: the client is only a small title, with no icon nor counts, and every site has its own icon.
  const page = await open(`supertag?customer=7&scope_site=${id(2)}`);
  await shown(page, 'blog.test');
  await trigger(page).click();
  await page.locator('.rs-picker__list img').nth(2).waitFor();
  assert.deepEqual(await rows(page), ['Loja Verão', 'loja.test', 'blog.test', 'Rede Farma', 'farma.test', 'Sem site', 'Cliente Novo']);
  assert.equal(await page.locator('.rs-picker__group img, .rs-picker__group .rs-picker__avatar').count(), 0);
  assert.equal(await page.locator('.rs-picker__list .rs-picker__avatar').count(), 3);
  assert.equal(await page.locator('.rs-picker__list').getByText(/conta|campanha|evento/i).count(), 0);
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'seletor-aberto.png')});
  const lists = page.lists;
  // Another client's site brings the client along, and the previous site does not come back.
  await page.locator('.rs-picker__list').getByRole('option', {name: 'farma.test'}).click();
  await settled(page, '8', id(3)); await shown(page, 'farma.test');
  await page.waitForTimeout(400);
  assert.deepEqual([query(page, 'customer'), query(page, 'scope_site')], ['8', id(3)]);
  assert.equal(page.lists, lists, 'trocar não lê a lista de novo');
  // Back to the first client by its other site, not the one it was left on.
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'loja.test'}).click();
  await settled(page, '7', id(1)); await shown(page, 'loja.test');
  // Same client, another site.
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'blog.test'}).click();
  await settled(page, '7', id(2)); await shown(page, 'blog.test');
  // The choice follows to a page that does not carry the site in the address.
  await page.getByRole('link', {name: 'Clientes e contas', exact: true}).click();
  await page.waitForURL('**/settings/accounts**'); await shown(page, 'blog.test');
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'farma.test'}).click();
  await shown(page, 'farma.test'); assert.equal(query(page, 'customer'), '8');
  // A client with no site is still reachable; there is a way to all of them where the screen allows it.
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'Todos os clientes'}).click();
  await shown(page, 'Todos os clientes');
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'Cliente Novo'}).click();
  await shown(page, 'Cliente Novo'); assert.equal(query(page, 'customer'), '9');
  await page.getByRole('link', {name: 'Sites', exact: true}).click();
  await page.getByRole('button', {name: 'Conectar site'}).waitFor();
  assert.equal(await trigger(page).innerText(), 'Cliente Novo');
  await trigger(page).click(); await page.locator('.rs-picker__list').getByRole('option', {name: 'farma.test'}).click();
  await settled(page, '8', id(3)); await shown(page, 'farma.test');
  await page.close();

  // The page shows the same icon: the one the site declares, never a blank /favicon.ico.
  const icon = await open(`supertag?customer=7&scope_site=${id(5)}`, {sites: [{...site(5, 'semicone.test', 7), setup: null}], declared: site(5, '', 7).setup.favicon});
  await icon.waitForFunction(() => [...document.querySelectorAll('main img')].some(image => image.src.startsWith('data:image/svg') && !image.className.includes('invisible')));
  if (process.env.SCREENSHOT_DIR) await icon.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'favicon-pagina.png')});
  await icon.close();

  // The menu is the only place to choose the site, also on a phone and with the menu folded.
  for (const width of [1440, 390]) {
    const small = await open(`journey/pages?customer=7&scope_site=${id(1)}`, {width});
    await trigger(small).first().waitFor({state: 'attached'});
    assert.equal(await small.locator('main').getByLabel('Site', {exact: true}).count(), 0);
    if (!await trigger(small).isVisible()) await small.getByRole('button', {name: /menu/i}).first().click();
    if (process.env.SCREENSHOT_DIR) await small.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `sem-campo-topo-${width}.png`)});
    await trigger(small).click(); await small.locator('.rs-picker__list').getByRole('option', {name: 'farma.test'}).click();
    await settled(small, '8', id(3));
    await small.close();
  }

  // One client, one site: only the site, with nothing about "all" or missing things.
  const single = await open('overview', {sites: [SITES[0]], customers: [CUSTOMERS[0]]});
  await shown(single, 'loja.test'); await trigger(single).click();
  assert.deepEqual(await rows(single), ['Loja Verão', 'loja.test']);
  await single.close();
  // Sites with no client at all.
  const loose = await open('settings/accounts?customer=7', {sites: [SITES[0], site(4, 'solto.test', null)]});
  await shown(loose, 'loja.test'); await trigger(loose).click();
  assert.deepEqual((await rows(loose)).slice(0, 5), ['Todos os clientes', 'Loja Verão', 'loja.test', 'Sem cliente', 'solto.test']);
  await loose.locator('.rs-picker__list').getByRole('option', {name: 'solto.test'}).click(); await shown(loose, 'solto.test');
  await loose.close();
  // Screens that show everything while no client is chosen never name one site.
  for (const area of ['alerts', 'data-sources']) {
    const whole = await open(area, {sites: [SITES[0]], customers: [CUSTOMERS[0]]});
    await shown(whole, 'Todos os clientes'); await trigger(whole).click();
    await whole.locator('.rs-picker__list').getByRole('option', {name: 'loja.test'}).click();
    await settled(whole, '7', id(1)); await shown(whole, 'loja.test');
    await whole.close();
    const nobody = await open(area, {sites: [site(4, 'solto.test', null)], customers: []});
    await shown(nobody, 'Todos os sites');
    await nobody.close();
  }
  // "Sem cliente" never shows the site of a client.
  const none = await open('settings/accounts?customer=none', {accounts: [{id: 1, customer_id: null, name: 'Conta solta', platform: 'meta', account_kind: 'advertiser', status: 'active'}]});
  await shown(none, 'Sem cliente');
  await none.close();
  const mixed = await open('settings/accounts?customer=none', {sites: [SITES[0], site(4, 'solto.test', null)], customers: [CUSTOMERS[0]]});
  await shown(mixed, 'Sem cliente');
  await mixed.close();
  // A site that gets a client moves in the menu without reopening the page.
  const moving = [SITES[0], site(4, 'solto.test', null)];
  const moved = await open('settings/accounts?customer=7', {sites: moving});
  await shown(moved, 'loja.test'); moving[1].customer_id = 9;
  await moved.evaluate(() => dispatchEvent(new Event('reports-sites-changed')));
  await trigger(moved).click();
  await moved.waitForFunction(() => [...document.querySelectorAll('.rs-picker__group')].map(item => item.textContent).join() === 'Loja Verão,Cliente Novo,Sem site');
  await moved.close();
  // The list failed: the clients are still there.
  const failed = await open('settings/accounts?customer=7', {failed: true});
  await shown(failed, 'Loja Verão'); await trigger(failed).click();
  assert.deepEqual(await rows(failed), ['Todos os clientes', 'Clientes', 'Loja Verão', 'Rede Farma', 'Cliente Novo']);
  await failed.close();
  assert.deepEqual(errors, []);
  await browser.close(); server.close();
  console.log('reports-site-picker: ok');
}
main().catch(error => {console.error(error); process.exit(1);});
