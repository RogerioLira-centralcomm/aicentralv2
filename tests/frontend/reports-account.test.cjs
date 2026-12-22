// Conta inside the Super Tag: every tab, saving, team changes and buying tokens. Simulated APIs.
// Run after building Reports: [SCREENSHOT_DIR=<dir>] node tests/frontend/reports-account.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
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


const usage = {allowance: {active: true, granted: 100000, used: 32000, available: 68000}, extras: {available: 500000, lots: 1}, cycle: {renews_on: '2027-01-01'}, by_tool: [{tool: 'Análise de alertas', interactions: 12, tokens: 32000}]};
const requests = [{id: 9, package_name: 'Extra Equipe', created_at: '2026-12-10', billing_mode: 'postpaid', price_brl: 179, status: 'approved'}];
const account = {
  current_user: {nome_completo: 'Ana Souza', email: 'ana@example.com', telefone: '', cadu_avatar_badge: 'badge-orbit.png'},
  organization: {nome_fantasia: 'Acme', razao_social: 'Acme Ltda', cidade: 'Recife', estado_sigla: 'PE'}, states: [{sigla: 'PE', descricao: 'Pernambuco'}],
  people: [{id_contato_cliente: 7, nome_completo: 'Ana Souza', email: 'ana@example.com', user_type: 'admin', status: true}, {id_contato_cliente: 8, nome_completo: 'Beto Lima', email: 'beto@example.com', user_type: 'client', status: true}],
  invites: [{id: 4, email: 'caio@example.com', role: 'member', status: 'pending', expires_at: '2027-01-05'}],
  plan: {name: 'Equipe', tokens_monthly: 100000}, usage, interactions: [{tool: 'Análise de alertas', created_at: '2026-12-21T10:00:00Z', tokens: 900}],
  packages: [['a', 'Extra Essencial', 100000, 49], ['b', 'Extra Equipe', 500000, 179], ['c', 'Extra Agência', 1000000, 299]].map(([slug, name, tokens, price_brl]) => ({slug, name, tokens, price_brl, description: 'Reforço para a operação.'})),
  purchases: [{id: 1, package_name: 'Extra Equipe', available: 500000, credits: 500000}], credit_requests: requests,
  summary: {open_total: 179, open_count: 1, paid_count: 2}, invoices: [{id: 1, number: 'F-101', reference: 'Dezembro', due_date: '2026-12-30', status_normalized: 'pending', total: 179}],
};

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const errors = [];
  const open = async (address, {admin = true, access = true, width = 1440} = {}) => {
    const page = await browser.newPage({viewport: {width, height: 900}, reducedMotion: 'reduce'});
    page.setDefaultTimeout(8000);
    page.on('pageerror', error => errors.push(error.message));
    page.posts = []; page.refuse = '';
    await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
    await page.route('**/connect/api/v2/reports/**', route => {
      const request = route.request(), name = new URL(request.url()).pathname.replace('/connect/api/v2/reports', '');
      if (request.method() === 'POST') {page.posts.push([name, request.postData() || '']); return page.refuse ? route.fulfill({status: 409, json: {error: page.refuse}}) : route.fulfill({json: {ok: true, success: true}});}
      if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: 1, client_name: 'Agência', role: 'admin'}, csrf: 'tok', can_manage_access: access, clients: [{id: 1, name: 'Agência'}], customers: [{id: 7, name: 'Data Life', status: 'active'}],
        accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
      if (name.startsWith('/account/')) return route.fulfill({json: {account, admin, user_id: 7}});
      return route.fulfill({json: name === '/supertag/sites' ? {sites: []} : {}});
    });
    await page.goto(`${origin}/connect/app/settings/${address}`);
    return page;
  };
  const shot = (page, name) => process.env.SCREENSHOT_DIR ? page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `conta-${name}.png`)}) : null;

  // Every tab opens from its link, without a page load, and says what it is about.
  const page = await open('profile');
  const tabs = page.locator('.rs-tabs');
  await page.getByRole('heading', {name: 'Seu perfil'}).waitFor();
  assert.deepEqual(await tabs.getByRole('link').allInnerTexts(), ['Perfil', 'Empresa', 'Equipe', 'Acessos', 'Plano e uso', 'Tokens', 'Faturas']);
  assert.equal(await page.locator('.cadu-solution-sidebar__nav a', {hasText: 'Link Tester'}).count(), 0);
  await page.evaluate(() => {window.same = true;});
  await shot(page, 'perfil');
  for (const [tab, title] of [['Empresa', 'Dados da empresa'], ['Equipe', 'Pessoas da empresa'], ['Acessos', 'Pessoas com acesso'], ['Plano e uso', 'Uso por ferramenta'], ['Tokens', 'Comprar tokens extras'], ['Faturas', 'Pedidos de tokens']]) {
    await tabs.getByRole('link', {name: tab, exact: true}).click();
    await page.getByRole('heading', {name: title, exact: true}).waitFor();
    await shot(page, tab.toLowerCase().replaceAll(' ', '-'));
  }
  assert.equal(await page.evaluate(() => window.same), true);

  // Buying: the package is confirmed first; a refusal stays in the panel, and the same order is sent again.
  await tabs.getByRole('link', {name: 'Tokens', exact: true}).click();
  await page.getByRole('button', {name: 'Comprar'}).nth(1).click();
  page.refuse = 'Pacote indisponível.';
  await page.getByRole('button', {name: 'Confirmar compra', exact: true}).click();
  await page.getByRole('dialog').getByText('Pacote indisponível.').waitFor();
  // Another package starts clean: the refusal of the first one is not its own.
  await page.getByRole('button', {name: 'Cancelar'}).click();
  await page.getByRole('button', {name: 'Comprar'}).nth(0).click();
  await page.getByRole('dialog').getByText('Pacote indisponível.').waitFor({state: 'detached'});
  await page.getByRole('button', {name: 'Confirmar compra', exact: true}).click();
  await page.getByRole('dialog').getByText('Pacote indisponível.').waitFor();
  page.refuse = '';
  await page.getByRole('button', {name: 'Confirmar compra', exact: true}).click();
  await page.getByText('Compra registrada').waitFor();
  const [first, second, third] = page.posts.map(([, body]) => JSON.parse(body));
  assert.deepEqual([first.package_slug, second.package_slug], ['b', 'a']); assert.notEqual(first.idempotency_key, second.idempotency_key);
  assert.equal(second.idempotency_key, third.idempotency_key);

  // Team: a role only changes after the confirmation.
  await tabs.getByRole('link', {name: 'Equipe', exact: true}).click();
  await page.getByRole('button', {name: 'Desativar'}).click();
  assert.equal(page.posts.length, 3);
  await page.getByRole('button', {name: 'Desativar pessoa'}).click();
  await page.getByText('Equipe atualizada.').waitFor();
  assert.equal(page.posts.at(-1)[0], '/account/equipe/8/status'); assert.match(page.posts.at(-1)[1], /_csrf[\s\S]*tok/);
  await page.close();

  // Not an administrator: company is read only, no team actions and no Acessos tab.
  const member = await open('company', {admin: false, access: false});
  await member.getByText('Só administradores da empresa').waitFor();
  assert.equal(await member.locator('main form').count(), 0);
  assert.equal(await member.locator('.rs-tabs').getByRole('link', {name: 'Acessos'}).count(), 0);
  await member.close();

  const phone = await open('tokens', {width: 390});
  await phone.getByRole('heading', {name: 'Comprar tokens extras'}).waitFor();
  assert.ok(await phone.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'sem rolagem lateral no celular');
  await shot(phone, 'tokens-celular');
  await phone.close();
  assert.deepEqual(errors, []);
  await browser.close(); server.close();
  console.log('reports-account: ok');
}
main().catch(error => {console.error(error); process.exit(1);});
