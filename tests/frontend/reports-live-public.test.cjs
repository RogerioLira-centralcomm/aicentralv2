// The public link of Ao vivo: the classic Ao vivo (React), reading only the link's own addresses and with no way to the
// logged-in area, on computer, tablet and phone. Run after building Reports (npm run build:reports):
//   node tests/frontend/reports-live-public.test.cjs
// LIVE_URL=<address of a link> opens a real page instead of the simulated one.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {busyLive, FLOW} = require('./fixtures-live-busy.cjs');

const statics = path.resolve(__dirname, '../../aicentralv2/static');
const base = '/connect/public/live/tok/';
const csp = "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data:; font-src 'self' data:; style-src 'self' 'unsafe-inline'";
// The page the server sends, with its variables filled in.
const values = {'site.id': 's-1', 'site.name': 'Escola', 'site.domain': 'escola.com.br', token: 'tok', expires_at: '2027-01-20T12:00:00+00:00', asset_version: '1', host: 'escola.com.br', 'label or host': 'Escola', og_image: ''};
const html = fs.readFileSync(path.resolve(__dirname, '../../aicentralv2/templates/cadu_connect/public_live.html'), 'utf8')
  .replace(/\{#[\s\S]*?#\}/g, '').replace(/\{\{ url_for\('static', filename='([^']+)'\) \}\}/g, '/static/$1')
  .replace(/\{\{ ([^}]+) \}\}/g, (_, name) => { assert.ok(name in values, `variável ${name}`); return values[name]; });
const LABELS = {whatsapp: 'Chamou no WhatsApp', form: 'Enviou formulário'};
let ended = false, converted = false, asked = [];
function live() {
  const now = Date.now(), body = busyLive({now});
  const sessions = body.sessions.map((session, index) => {
    const steps = session.steps.map(step => step.signal === 'whatsapp' ? {...step, kind: 'whatsapp_click'} : step.signal === 'form' ? {...step, kind: 'form_submit'} : step);
    if (converted && index === 1) steps.push({kind: 'whatsapp_click', path: '/', at: new Date(now - 2000).toISOString(), signal: 'whatsapp'});
    const kinds = [...new Set(steps.map(step => step.signal).filter(Boolean))];
    return {...session, steps, active: index < 14, pages: steps.length, signals: kinds.map(kind => ({kind, label: LABELS[kind]})), context: {}, engaged_seconds: 20, max_scroll: 60,
      current_path: steps.filter(step => step.kind === 'page_view').at(-1).path};
  });
  const pages = {...body.pages, '/': {title: 'Início', image_url: 'screen?path=%2F'}};
  return {...body, sessions, pages, window_minutes: 60, window_label: null, window_totals: null, offset: 0, page_size: 300,
    totals: {people: sessions.length, people_active: 14, people_with_signal: sessions.filter(item => item.signals.length).length, people_returning: 0, people_remarketing: 0, robots: 3}};
}
const server = http.createServer((req, res) => {
  const {pathname, search} = new URL(req.url, 'http://127.0.0.1');
  const file = pathname.startsWith('/static/') && path.join(statics, pathname.slice(8));
  if (file && fs.existsSync(file)) {
    res.writeHead(200, {'Content-Type': {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml'}[path.extname(file)] || 'application/octet-stream'});
    return res.end(fs.readFileSync(file));
  }
  const name = pathname.startsWith(base) && pathname.slice(base.length);
  if (name) {
    asked.push(name + search);
    if (name === 'screen') { res.writeHead(200, {'Content-Type': 'image/svg+xml'}); return res.end('<svg xmlns="http://www.w3.org/2000/svg" width="260" height="400"><rect width="260" height="400" fill="#d1e0ff"/></svg>'); }
    const answer = ended ? null : name === 'live' ? live() : name === 'live/flow' ? {flows: [FLOW]} : name === 'robots' ? {ai: {totals: {sessions: 0}, agents: [], pages: [], entries: [], daily: []},
      totals: {robot_sessions: 0, share: 0, robots: 0, robot_views: 0}, groups: [], daily: [], robots: [], pages: [], arrivals: [], server: {installed: false}, note: 'Nota.'} : null;
    res.writeHead(answer ? 200 : 404, {'Content-Type': 'application/json'});
    return res.end(JSON.stringify(answer || {}));
  }
  res.writeHead(pathname === base.slice(0, -1) ? 200 : 404, {'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': csp});
  res.end(html);
});

async function main() {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const real = process.env.LIVE_URL;
  const url = real || `http://127.0.0.1:${server.address().port}${base.slice(0, -1)}`;
  const allowed = new URL(url).pathname;
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader']});
  const errors = [], strays = [];
  const shot = (page, name) => process.env.SCREENSHOT_DIR && page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, name)});
  for (const [name, width, height] of [['desktop', 1440, 1000], ['tablet', 820, 1180], ['tablet-landscape', 1180, 820], ['phone', 390, 844]]) {
    converted = false;
    const touch = name !== 'desktop';
    const page = await (await browser.newContext({viewport: {width, height}, hasTouch: touch, isMobile: touch})).newPage();
    page.on('pageerror', error => errors.push(`${name}: ${error}`));
    page.on('console', message => message.type() === 'error' && !/favicon|404/.test(message.text()) && errors.push(`${name}: ${message.text()}`));
    page.on('request', request => {
      const {pathname, protocol} = new URL(request.url());
      if (!['data:', 'blob:'].includes(protocol) && !pathname.startsWith(allowed) && !pathname.startsWith('/static/') && pathname !== '/favicon.ico') strays.push(request.url());
    });
    await page.goto(url);
    await page.locator('.live-stage').waitFor({timeout: 30000});
    await page.waitForTimeout(1200);
    await shot(page, `live-public-${name}.png`);
    assert.equal(await page.locator('.live-page').count(), 1, 'a tela é montada uma vez só');
    assert.equal(await page.locator('.live-summary select').inputValue(), '60', 'abre em 60 minutos');
    for (const text of ['Link válido até', 'Configurações']) assert.equal(await page.getByText(text).count(), 0, `sem "${text}"`);
    const [head, tabs, site, brand, numbers] = await Promise.all(['head', 'tabs .live-views', 'site', 'brand', 'summary .live-summary'].map(part => page.locator(`.public-live__${part}`).boundingBox()));
    assert.ok(head.height <= ({desktop: 72, phone: 260}[name] || 130), `${name}: o topo é baixo (${Math.round(head.height)}px)`);
    const middle = box => box.y + box.height / 2;
    if (name === 'desktop') for (const box of [tabs, site, brand, numbers]) assert.ok(Math.abs(middle(box) - middle(head)) <= 2, 'tudo na mesma linha do cartão');
    else if (name !== 'phone') assert.ok(Math.abs(tabs.x + tabs.width / 2 - width / 2) <= 1, `${name}: as abas ficam no meio`);
    assert.ok(Math.abs(site.x - (width - brand.x - brand.width)) <= 1, `${name}: as margens dos dois lados são iguais`);
    assert.deepEqual(await page.locator('a[href]').evaluateAll(list => list.map(link => link.getAttribute('href'))), [], 'nenhum link');
    for (const text of ['Link público', 'Capturar', 'Ver como instalar']) assert.equal(await page.getByText(text).count(), 0, `sem "${text}"`);
    assert.equal(await page.getByRole('tab', {name: 'Vista 3D'}).getAttribute('aria-selected'), 'true', 'abre na vista 3D');
    assert.equal(await page.locator('.live-detail').count(), 0, 'a jornada só aparece ao clicar');
    if (!real) {
      await page.locator('.live-results button').first().click();
      const journey = page.getByRole('complementary', {name: 'Jornada da pessoa'});
      await journey.waitFor(); await page.waitForTimeout(1200);
      const box = await journey.boundingBox();
      assert.ok(box.y < height * .7 && box.x >= 0 && box.x + box.width <= width, `${name}: a jornada abre à vista (${Math.round(box.y)}px)`);
      await shot(page, `live-public-${name}-journey.png`);
      await journey.getByRole('button', {name: /Conversões/}).click();
      await page.evaluate(() => scrollTo(0, 0));
    }
    await page.getByRole('tab', {name: 'Telas'}).click();
    await page.waitForTimeout(1000);   // a altura do quadro muda com animação de 0,4 s
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    assert.ok(wide <= 1, `${name}: sem rolagem lateral (sobra ${wide}px)`);
    if (touch && !real) {
      const board = await page.locator('.live-board').boundingBox();
      assert.ok(board.y < height * .75, `${name}: as telas com as pessoas aparecem sem rolar (${Math.round(board.y)}px)`);
      if (name === 'phone') assert.ok(board.height < height, `as telas cabem na altura do celular (${Math.round(board.height)}px)`);
    }
    if (!real) {
      await page.waitForFunction(() => document.querySelector('.live-screen img')?.naturalWidth > 0);   // o print vem do endereço do link
      converted = true;
      await page.locator('.live-burst').first().waitFor({timeout: 20000});
      await page.waitForTimeout(700);
      const burst = await page.locator('.live-burst').first().boundingBox();
      assert.ok(burst.x >= 0 && burst.x + burst.width <= width, `${name}: o aviso da conversão cabe na tela`);
      assert.ok(await page.locator('.live-results .is-fresh').count(), `${name}: a conversão entra na lista`);
      await shot(page, `live-public-${name}-conversion.png`);
    }
    await page.getByRole('tab', {name: 'Vista 3D'}).click();
    await page.locator('.live-world__canvas canvas').waitFor({timeout: 30000});
    await page.waitForTimeout(1500);
    await page.locator('.live-stage').scrollIntoViewIfNeeded();
    await shot(page, `live-public-${name}-3d-live.png`);
    await page.locator('.live-summary select').selectOption('7d');
    await page.locator('.live-world__canvas canvas').waitFor({timeout: 30000});
    await page.waitForTimeout(1500);
    assert.equal(await page.locator('.live-page').count(), 1, 'abrir a vista 3D não monta a tela de novo');
    assert.equal(await page.locator('.live-world__labels').evaluate(node => node.style.touchAction), 'pan-y', 'o dedo rola a página sobre a cena 3D');
    await page.locator('.live-stage').scrollIntoViewIfNeeded();
    await shot(page, `live-public-${name}-3d.png`);
    const tags = await page.locator('.live-world__tag').evaluateAll(nodes => nodes.filter(node => node.style.display !== 'none').map(node => ({text: node.textContent, ...node.getBoundingClientRect().toJSON()})));
    tags.forEach((a, i) => tags.slice(i + 1).forEach(b => assert.ok(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top, `${name}: "${a.text}" e "${b.text}" não se sobrepõem`)));
    const signals = await page.locator('.live-signals').boundingBox();
    if (signals) assert.ok(signals.width >= 240, `${name}: as conversões têm largura para ler na vista 3D (${signals.width})`);
    const [scene, room] = [await page.locator('.live-world').boundingBox(), await page.locator('.live-stage').boundingBox()];
    assert.ok(scene.x + scene.width <= room.x + room.width, `${name}: a vista 3D cabe no quadro`);
    for (const box of await page.locator('.live-world__player > *').evaluateAll(list => list.map(item => item.getBoundingClientRect().right))) assert.ok(box <= room.x + room.width, `${name}: o controle do replay cabe`);
    await page.getByRole('tab', {name: 'Robôs'}).click();
    await page.getByText('Robôs vistos pela tag').waitFor({timeout: 30000});
    if (!real && name === 'phone') {
      assert.ok(asked.some(item => item.startsWith('live?minutes=60')) && asked.some(item => item.startsWith('live?window=7d')), 'o período escolhido vai no pedido');
      ended = true;
      await page.reload();
      await page.getByText('Este link expirou ou foi desativado').first().waitFor();
    }
    await page.context().close();
  }
  assert.deepEqual(strays, [], 'só lê os endereços do próprio link');
  assert.deepEqual(errors, []);
  await browser.close();
  console.log('reports-live-public: ok');
}
main().catch(error => { console.error(error); process.exitCode = 1; }).finally(() => { server.close(); setTimeout(() => process.exit(), 200); });
