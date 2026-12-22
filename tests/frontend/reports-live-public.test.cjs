// The public link of Ao vivo: the same screen as the team's, reading only the link's own addresses and with no way to
// the logged-in area. Run after building the screen (npm run build --prefix frontend/supertag-ao-vivo):
//   node tests/frontend/reports-live-public.test.cjs
// LIVE_URL=<address of a link> opens a real page instead of the simulated one.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const build = path.resolve(__dirname, '../../aicentralv2/static/cadu_connect/ao_vivo');
const base = '/connect/public/live/tok/';
const site = JSON.stringify([{id: 's-1', name: 'Escola', domain: 'escola.com.br'}]).replace(/"/g, '&quot;');
const html = `<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/ao_vivo/app.css"></head><body><div id="app" data-site-id="s-1" data-sites="${site}" data-public-base="${base}" data-expires-at="2027-01-20T12:00:00+00:00"></div><script type="module" src="/static/cadu_connect/ao_vivo/app.js"></script></body></html>`;
const csp = "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'";
let ended = false;
const ago = seconds => new Date(Date.now() - seconds * 1000).toISOString();
const session = (id, origin, label, steps) => ({session_id: id, origin, origin_label: label, campaign: 'Matrículas', device: {os: 'Android', browser: 'Chrome', width: 390},
  started_at: steps[0].at, last_seen_at: steps.at(-1).at, active: true, current_path: '/', returning: null, remarketing: false, steps});
const live = () => ({generated_at: ago(0), window_start: ago(3600), window_end: ago(0), window_label: 'Última hora', site: {id: 's-1', host: 'escola.com.br'}, pages: {'/': {title: 'Início'}},
  truncated: false, sessions: [
    session('aaaaaaaa-0000-4000-8000-000000000001', 'google', 'Google Ads', [{kind: 'page_view', path: '/', at: ago(60), clicks: ['Matricule-se']}, {kind: 'page_view', path: '/medio', at: ago(40)}, {kind: 'whatsapp_click', path: '/medio', at: ago(30), signal: 'whatsapp'}]),
    session('bbbbbbbb-0000-4000-8000-000000000002', 'meta', 'Meta Ads', [{kind: 'page_view', path: '/', at: ago(45)}])]});
const answers = {
  live, 'live/day': () => ({sessions: 321, signals: 12, confirmed: 3}), 'live/flow': () => ({flows: [{id: 'f', name: 'Colégio de nome bem comprido — Matrículas 2027 abertas', nodes: [
    {id: 'a', type: 'page', kind: 'page.landing', stage: 'entry', title: 'Início', path: '/', isEntry: true}, {id: 'b', type: 'page', kind: 'page.offer', stage: 'intent', title: 'Ensino médio', path: '/medio'},
    {id: 'c', type: 'goal', kind: 'goal.whatsapp', stage: 'conversion', title: 'WhatsApp'}], edges: [{from: 'a', to: 'b'}, {from: 'b', to: 'c'}]}]}),
  robots: () => ({ai: {totals: {sessions: 0}, agents: []}, totals: {robot_sessions: 5, share: 2, robots: 1}, robots: [{name: 'Googlebot', group_label: 'Busca', sessions: 5, landings: []}], server: {installed: false}, note: 'Nota.'}),
};
const server = http.createServer((req, res) => {
  const {pathname} = new URL(req.url, 'http://127.0.0.1');
  const file = pathname.startsWith('/static/cadu_connect/ao_vivo/') && path.join(build, pathname.slice('/static/cadu_connect/ao_vivo/'.length));
  if (file && fs.existsSync(file)) {
    res.writeHead(200, {'Content-Type': {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml'}[path.extname(file)] || 'application/octet-stream'});
    return res.end(fs.readFileSync(file));
  }
  const answer = pathname.startsWith(base) && answers[pathname.slice(base.length)];
  if (answer) {
    res.writeHead(ended ? 404 : 200, {'Content-Type': 'application/json'});
    return res.end(JSON.stringify(ended ? {} : answer()));
  }
  res.writeHead(pathname === base.slice(0, -1) ? 200 : 404, {'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': csp});
  res.end(html);
});

async function main() {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const real = process.env.LIVE_URL;
  const url = real || `http://127.0.0.1:${server.address().port}${base.slice(0, -1)}`;
  const allowed = new URL(url).pathname;
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
  const errors = [], strays = [];
  page.on('pageerror', error => errors.push(String(error)));
  page.on('console', message => message.type() === 'error' && !/favicon|404/.test(message.text()) && errors.push(message.text()));
  page.on('request', request => {
    const {pathname, protocol} = new URL(request.url());
    if (protocol !== 'data:' && protocol !== 'blob:' && !pathname.startsWith(allowed) && !pathname.startsWith('/static/') && pathname !== '/favicon.ico') strays.push(request.url());
  });
  await page.goto(url);
  await page.getByText('Ao vivo · 15 s de atraso').waitFor({timeout: 30000});
  const shot = name => process.env.SCREENSHOT_DIR && page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, name)});
  await page.waitForTimeout(1500);
  await shot('live-public.png');
  assert.equal(await page.locator('.metrics > div').count(), 5, 'os cinco indicadores do dia');
  assert.ok(await page.getByText('Link válido até').count(), 'diz até quando o link vale');
  assert.equal(await page.getByRole('button', {name: 'Compartilhar'}).count(), 0, 'quem tem o link não cria outro');
  assert.equal(await page.locator('.topnav').count(), 0, 'sem o menu do Super Tag');
  const links = () => page.locator('a[href]').evaluateAll(list => list.map(link => link.getAttribute('href')));
  assert.deepEqual(await links(), [], 'nenhum link');
  if (!real) assert.ok((await page.locator('.metrics').innerText()).includes('321'), 'acessos de hoje');
  const over = await page.locator('.level').evaluateAll(levels => levels.filter(level => {
    const box = level.getBoundingClientRect();
    return [...level.querySelectorAll('.decisions > *')].some(line => line.getBoundingClientRect().bottom > box.bottom + 1);
  }).length);
  assert.equal(over, 0, 'as linhas de uma etapa não invadem a seguinte');
  await page.getByRole('button', {name: 'Robôs', exact: true}).click();
  await page.getByText('Robôs vistos pelo servidor').waitFor({timeout: 30000});
  assert.equal(await page.getByText('Ao vivo clássico').count(), 0, 'sem apontar para a área logada');
  await page.getByRole('button', {name: 'Fechar', exact: true}).last().click();
  await page.getByRole('button', {name: 'Replay', exact: true}).click();
  await page.locator('input[type=range]').first().waitFor({timeout: 30000});
  await page.waitForTimeout(1500);
  await shot('live-public-replay.png');
  assert.deepEqual(await links(), [], 'nenhum link no replay');
  await page.getByRole('button', {name: 'Ao vivo', exact: true}).first().click();
  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(500);
  await shot('live-public-mobile.png');
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  assert.ok(wide <= 1, `sem rolagem horizontal no celular (sobra ${wide}px)`);
  if (!real) {
    ended = true;
    await page.reload();
    await page.getByText('Este link expirou ou foi desativado').first().waitFor();
  }
  assert.deepEqual(strays, [], 'só lê os endereços do próprio link');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-live-public: ok');
}
main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => { server.close(); setTimeout(() => process.exit(), 200); });
