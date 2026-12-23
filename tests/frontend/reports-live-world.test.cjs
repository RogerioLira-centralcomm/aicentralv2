// The 3D funnel of Ao vivo with few visits, with conversions and with nobody. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> node tests/frontend/reports-live-world.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const siteId = '8f1f2c3a-0000-4000-8000-000000000001', clientId = 1000000000;
const html = '<!doctype html><html data-cadu-theme="light" data-cadu-skin="workspace"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"></head><body class="portal--workspace"><div id="cadu-reports-v1-root" data-user-name="Teste"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
const server = http.createServer((req, res) => {
  const {pathname} = new URL(req.url, 'http://127.0.0.1');
  const file = pathname.startsWith('/static/cadu_connect/react/') && path.join(buildDir, pathname.slice(27));
  if (file && fs.existsSync(file)) {
    res.writeHead(200, {'Content-Type': file.endsWith('.css') ? 'text/css' : 'text/javascript'});
    return res.end(fs.readFileSync(file));
  }
  res.writeHead(200, {'Content-Type': 'text/html; charset=utf-8'});
  return res.end(html);
});

const DAY = 86400000, now = Date.now();
const ORIGINS = [['direct', 'Acesso direto', 84], ['social', 'Redes sociais', 64], ['referral', 'Outros sites', 51], ['linkedin', 'LinkedIn Ads', 12], ['meta', 'Meta Ads', 11], ['chatgpt', 'ChatGPT', 1]];
const PAGES = ['/', '/anuncie-na-netflix', '/anuncie-no-disney', '/anuncie-no-paramount', '/planos'];
/** A month of 223 visits: most see one page; `converts` of them reach a conversion. */
function month(converts) {
  const origins = ORIGINS.flatMap(([origin, label, count]) => Array(count).fill([origin, label]));
  return origins.map(([origin, origin_label], index) => {
    const start = now - 29 * DAY + ((index * 97) % 223) * 28 * DAY / 223, at = offset => new Date(start + offset * 1000).toISOString();
    const path = PAGES[index % 4], steps = [{kind: 'page_view', path, at: at(0), scroll: index % 5 === 0 ? 75 : 25}];
    if (index % 10 === 0) steps.push({kind: 'page_view', path: index % 20 ? '/planos' : '/contato', at: at(40)});
    if (index < converts) steps.push({kind: 'whatsapp_click', path, at: at(60), signal: 'whatsapp'});
    const signals = index < converts ? [{kind: 'whatsapp', label: 'Chamou no WhatsApp'}] : [];
    return {session_id: `s-${index}`, visitor_id: `v-${index}`, started_at: at(0), last_seen_at: at(70), active: false, current_path: path, origin, origin_label, campaign: null,
      remarketing: false, device: {os: 'Android', browser: 'Chrome', width: 390}, pages: steps.length, signals, bot: null, bot_label: null, steps, context: {}, engaged_seconds: 20, max_scroll: 25};
  });
}
const live = (people, total = people.length) => ({generated_at: new Date().toISOString(), window_minutes: 43200, window_label: 'Último mês', window_start: new Date(now - 30 * DAY).toISOString(), window_end: new Date(now).toISOString(),
  long_window: true, offset: 0, page_size: 300, window_totals: {sessions: total, people: total}, active_seconds: 90, site: {id: siteId, host: 'exemplo.com.br'},
  totals: {people: people.length, people_active: 0, people_with_signal: people.filter(item => item.signals.length).length, people_remarketing: 0, people_returning: 0, robots: 0, robots_active: 0},
  // More visits than the ones loaded: the server sends the funnel of all of them, equal visits together.
  funnel: total > people.length ? {paths: ['/', '/planos'], origins: {direct: 'Acesso direto', meta: 'Meta Ads'}, visits: [[total - 153, 'direct', 0, [[0, 0]], []], [100, 'meta', 0, [[0, 1]], []],
    [41, 'meta', 0, [[0, 0], [1, 0]], []], [12, 'direct', 0, [[0, 0]], [['whatsapp_click', 0, 'whatsapp']]]]} : null,
  pages: {'/': {title: 'Centralcomm'}, '/planos': {title: 'Planos'}}, sessions: people, robots: [], truncated: total > people.length});

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'], ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const page = await browser.newPage({viewport: {width: 1720, height: 1000}});
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  let total = 0, people = month(0), flowFails = false, converted = 0;
  const asked = [];
  await page.route('**/workspace/api/**', route => route.fulfill({json: {}}));
  await page.route('**/connect/api/v2/reports/**', route => {
    const name = new URL(route.request().url()).pathname.replace('/connect/api/v2/reports', '');
    if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: clientId, client_name: 'Cliente', role: 'admin'}, csrf: 'x', clients: [{id: clientId, name: 'Cliente'}],
      accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
    if (name === '/supertag/sites') return route.fulfill({json: {sites: [{id: siteId, label: 'Site', allowed_host: 'exemplo.com.br'}]}});
    if (name.endsWith('/live/flow')) return flowFails ? route.fulfill({status: 500, json: {error: 'Falhou.'}})
      : route.fulfill({json: {flows: [{id: 'f', observed: false, nodes: [{id: 'n', type: 'page', stage: 'intent', path: '/planos'}], edges: []}]}});
    if (name.endsWith('/live')) {
      const query = new URL(route.request().url()).searchParams, only = query.get('converted') === '1';
      asked.push(query.toString());
      const body = live(only ? people.filter(item => item.signals.length) : people, total || people.length);
      if (converted) Object.assign(body.totals, {people_with_signal: converted, people_returning: 2022, robots: 115});
      return route.fulfill({json: {...body, only_converted: only}});
    }
    return route.fulfill({json: {}});
  });
  const shot = async name => { if (process.env.SCREENSHOT_DIR) await page.locator('.live-stage').screenshot({path: path.join(process.env.SCREENSHOT_DIR, name)}); };
  const open = async () => {
    await page.goto(`${base}/connect/app/journey/live?scope_site=${siteId}`);
    await page.locator('.live-summary select').selectOption('30d');
    await page.locator('.live-world__canvas canvas').waitFor();
    await page.locator('.live-world__tag.is-signal').waitFor({state: 'attached'});
  };
  const counts = () => page.locator('.live-funnel > li > header b').allInnerTexts();

  // No name covers another and all of them fit in the scene, at any width.
  const tidy = async () => {
    const boxes = await page.locator('.live-world__tag').evaluateAll(nodes => nodes.filter(node => node.style.display !== 'none').map(node => node.getBoundingClientRect().toJSON()));
    boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => assert.ok(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top, 'os nomes não se sobrepõem')));
    const canvas = await page.locator('.live-world__canvas').boundingBox(), stage = await page.locator('.live-stage').boundingBox();
    assert.ok(canvas.x + canvas.width <= stage.x + stage.width, 'a cena cabe no quadro');
    boxes.forEach(box => assert.ok(box.x >= canvas.x && box.x + box.width <= canvas.x + canvas.width && box.y >= canvas.y && box.y + box.height <= canvas.y + canvas.height, 'os nomes cabem na cena'));
  };

  await open();
  // The flow says /planos is intent: 23 visits went on to a second page, all of them intent.
  await page.waitForFunction(() => document.querySelectorAll('.live-funnel > li > header b')[2]?.textContent === '23');
  assert.deepEqual(await counts(), ['223', '45', '23', '0'], 'as quatro etapas, com o zero escrito');
  assert.deepEqual(await page.locator('.live-world__tag em').allInnerTexts(), ['223', '45', '23', '0'], 'a cena mostra os mesmos números');
  assert.deepEqual(await page.locator('.live-world__tag.is-lost strong').allInnerTexts(), ['178', '22', '23'], 'a perda de cada etapa');
  assert.equal(await page.locator('.live-world__tag.is-kept').count(), 3, 'quanto seguiu entre as etapas');
  await tidy();
  await page.waitForTimeout(6000);
  await shot('funnel-low.png');

  // This browser paints without a graphics card: the scene must start light, or it takes the whole processor.
  assert.ok(Number(await page.locator('.live-world__canvas canvas').getAttribute('data-quality')) >= 4, 'sem placa de vídeo a cena começa leve');
  assert.equal(await page.locator('.live-world__partial').count(), 0, 'com tudo carregado não há aviso');
  total = 2653;
  people = month(12); flowFails = true;
  await open();
  await page.waitForFunction(() => document.querySelectorAll('.live-funnel > li > header b')[3]?.textContent === '12');
  assert.match(await page.locator('.live-funnel > .is-converted').innerText(), /WhatsApp\s*12/, 'as conversões por tipo');
  await page.getByLabel('Momento do replay').fill('600');
  await page.waitForTimeout(3000);
  await shot('funnel-conversions.png');

  assert.match(await page.locator('.live-world__partial').innerText(), /2\.653 visitas do período.*O replay mostra \d+ delas/, 'os números são do período; o replay, dos últimos dias');
  assert.deepEqual(await counts(), ['2.653', '153', '12', '12'], 'o funil é do período inteiro');
  assert.match(await page.locator('.live-legend').innerText(), /Acesso direto\s*2\.512\s*Meta Ads\s*141/, 'as origens também');
  // The totals are of the whole month, and choosing them lists every visit that converted, not only the ones loaded.
  converted = 1692;
  await open();
  const summary = page.locator('.live-summary');
  assert.match(await summary.innerText(), /1\.692\s*converteram[\s\S]*2\.022\s*voltaram[\s\S]*115\s*robôs/);
  assert.match(await page.locator('.live-supervision').innerText(), /1\.692\s*pessoas converteram\s*64% das visitas da janela/);
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'month.png')});
  await summary.getByRole('button', {name: /converteram/}).click();
  await summary.getByText('a lista mostra conversões 1–12 de 1.692').waitFor();
  assert.ok(asked.at(-1).includes('converted=1') && asked.at(-1).includes('window=30d'));
  assert.equal(await page.locator('.live-supervision').count(), 0);
  await page.waitForTimeout(1500);
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'month-converted.png')});
  // A chosen conversion opens in the right column, in place of the list, and goes back to it.
  assert.equal(await page.locator('.live-detail').count(), 0, 'a jornada só aparece ao clicar');
  const column = await page.locator('.live-signals').boundingBox();
  await page.locator('.live-results button').first().click();
  const journey = page.getByRole('complementary', {name: 'Jornada da pessoa'});
  await journey.waitFor();
  const opened = await journey.boundingBox();
  assert.ok(Math.abs(opened.x - column.x) < 2 && opened.x > (await page.locator('.live-stage').boundingBox()).x, 'na coluna da direita');
  assert.equal(await page.locator('.live-results').count(), 0);
  await page.waitForTimeout(1200);
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'journey.png')});
  await journey.getByRole('button', {name: /Conversões/}).click();
  await page.locator('.live-results').waitFor();
  // A busy minute window has more visits than one page too: the converted ones also come from the server.
  await open();
  await page.locator('.live-summary select').selectOption('60');
  await page.getByRole('button', {name: 'Ver todas as conversões'}).click();
  await summary.getByText('a lista mostra conversões 1–12 de 1.692').waitFor();
  assert.ok(asked.at(-1).includes('converted=1') && asked.at(-1).includes('minutes=60'));
  converted = 0;
  total = 0;
  people = [];
  await open();
  assert.deepEqual(await counts(), ['0', '0', '0', '0'], 'sem visitas o funil fica em zero');
  assert.equal(await page.locator('.live-world__tag.is-lost').count(), 0);
  await shot('funnel-empty.png');

  // Two visits that stopped on arrival: the other stages are empty, and the board is still a funnel.
  people = month(0).slice(1, 3);
  await open();
  assert.deepEqual(await counts(), ['2', '0', '0', '0']);
  await tidy();
  await page.waitForTimeout(1500);
  await shot('funnel-two.png');

  people = month(3);
  await page.setViewportSize({width: 900, height: 900});
  await open();
  await page.waitForTimeout(1000);
  await tidy();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'sem rolagem lateral');
  await shot('funnel-tablet.png');
  assert.deepEqual(errors, [], 'sem erros de JavaScript');
  await browser.close();
  server.close();
  console.log('reports-live-world: ok');
}
main().catch(error => { console.error(error); process.exit(1); });
