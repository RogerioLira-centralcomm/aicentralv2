// Fluxos: visão geral do fluxo base, abrir o mapa completo e voltar, sem fluxos auxiliares.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const shots = process.env.WIZARD_SHOTS || '';
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/reports_clients_accounts.json'), 'utf8'));
const html = '<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"><link rel="stylesheet" href="/static/cadu_connect/react/untitled.css"><script src="/static/js/vendor/apexcharts.min.js"></script></head><body class="portal portal--connect"><div id="cadu-reports-v1-root"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
const types = {'.css': 'text/css', '.js': 'text/javascript', '.webp': 'image/webp', '.png': 'image/png', '.svg': 'image/svg+xml'};
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://x').pathname;
  if (pathname.startsWith('/static/')) {
    const file = path.join(root, 'aicentralv2', pathname);
    if (!file.startsWith(path.join(root, 'aicentralv2', 'static')) || !fs.existsSync(file)) {res.statusCode = 404; return res.end();}
    res.setHeader('content-type', types[path.extname(file)] || 'text/javascript');
    return fs.createReadStream(file).pipe(res);
  }
  res.setHeader('content-type', 'text/html'); res.end(html);
});
const boot = {ready: true, features: {}, csrf: 't', reports: [], link_tests: [], workspace_projects: [], clients: [{client_id: 1, client_name: 'Cliente Teste'}],
  ...fixture.bootstrap, client: {client_id: 1, role: 'admin', client_name: 'Cliente Teste'}, can_manage_clients: true};
const ID = '11111111-1111-4111-8111-111111111111';
const SITE = {id: ID, label: 'Padaria Sol', allowed_host: 'padaria.test', enabled: true, config: {}, config_version: 1, customer_id: 10};
const card = (id, column, type, sessions, extra = {}) => ({id, column, type, sessions, returning: 0, converted: 0, exits: 0, title: id, ...extra});
const iso = back => new Date(Date.UTC(2026, 0, 31 - back)).toISOString().slice(0, 10);
const DAILY = days => Array.from({length: days}, (_, index) => {const back = days - 1 - index;
  return {day: iso(back), sessions: 6, converted: back === 1 ? 7 : back === 5 ? 3 : 0, types: back === 1 ? {whatsapp: 7} : back === 5 ? {form: 3} : {},
    origins: back === 1 ? {direct: {whatsapp: 6}, google: {whatsapp: 1}} : back === 5 ? {direct: {form: 2}, google: {form: 1}} : {}};});
const PLATFORMS = {
  google_ads: {platform: 'google_ads', label: 'Google Ads', status: 'stale', source: 'script', files: [], last_day: '2025-11-02', before: {start: '2025-10-01', end: '2025-11-02', conversions: 3, clicks: 594}},
  meta_ads: {platform: 'meta_ads', label: 'Meta Ads', status: 'missing', files: []}};
const NONE = {form: 0, whatsapp: 0, signup: 0, phone: 0, email: 0};
const origin = (key, label, sessions, conversions) => ({origin: key, label, sessions, conversions, rate: 1, share: 50, types: {...NONE, form: conversions}, remarketing: {sessions: 0, conversions: 0}, campaigns: []});
const PANEL = {types: [{key: 'form', label: 'Formulário'}], totals: {sessions: 100, conversions: 2, rate: 2, types: {...NONE, form: 2}}, previous: {types: NONE}, changes: {conversions: null, sessions: null, rate: null, types: {}},
  origins: [origin('meta', 'Meta Ads', 60, 2), origin('social', 'Redes sociais', 40, 0)], places: [], landings: [], daily: [], excluded: [], confirmed: [], remarketing: {sessions: 0},
  left_out: {total: 12, marked: 9, internal: 3, silent: 0, marked_since: '2026-12-17', partial: true, previous_partial: true}};
const BASE = days => ({status: 'ready', site: {id: ID, host: 'padaria.test'}, period_days: days, generated_at: new Date().toISOString(), robots: 7,
  columns: [['source', 'Origens'], ['p1', '1ª página'], ['p2', '2ª página'], ['p3', '3ª página'], ['signal', 'Conversões']].map(([key, label]) => ({key, label})),
  totals: {sessions: 200, returning: 22, converted: 10, rate: 5}, daily: DAILY(days),
  origins: [{platform: 'direct', label: 'Acesso direto', sessions: 120, converted: 8, rate: 6.7}, {platform: 'google', label: 'Google', sessions: 80, converted: 2, rate: 2.5}],
  nodes: [card('origin:direct', 'source', 'source', 120, {platform: 'direct', title: 'Acesso direto', converted: 8, rate: 6.7}), card('origin:google', 'source', 'source', 80, {platform: 'google', title: 'Google', converted: 2, rate: 2.5}),
    card('p1:/', 'p1', 'page', 150, {path: '/', title: 'Início', exits: 100, lost: 91, converted: 9, top_origin: {platform: 'direct', label: 'Acesso direto', sessions: 120, share: 80}, speed: {mobile: {score: 3.1, grade: 'poor', graded: ['lcp'], lcp: 6500, samples: 40}, desktop: {score: 9, grade: 'good', graded: ['lcp'], lcp: 1200, samples: 30}}, has_screen: false, devices: {mobile: 120, tablet: 3, desktop: 27}}), card('p1:other', 'p1', 'other', 50, {path: '', title: 'Outras páginas', exits: 30, lost: 29, top_origin: {platform: 'google', label: 'Google Ads', sessions: 50, share: 100}, converted: 1}),
    card('p2:/pao', 'p2', 'page', 70, {path: '/pao', title: 'Ensino fundamental anos iniciais e finais', exits: 40, lost: 40, top_origin: {platform: 'google', label: 'Google Ads', sessions: 40, share: 57.1}, speed: {mobile: {score: 9, grade: 'good', graded: ['lcp'], lcp: 1200, samples: 30}}, has_screen: true}), card('p3:/contato', 'p3', 'page', 30, {path: '/contato', title: 'Contato', exits: 30, lost: 20, top_origin: {platform: 'meta', label: 'Meta Ads', sessions: 20, share: 66.7}, speed: {}, has_screen: false}),
    card('signal:form', 'signal', 'signal', 3, {title: 'Enviou formulário', by_origin: []}), card('signal:whatsapp', 'signal', 'signal', 7, {title: 'WhatsApp', by_origin: [{platform: 'direct', label: 'Acesso direto', sessions: 8, share: 80, rate: 6.7}, ...['organic:Busca orgânica', 'google:Google Ads', 'meta:Meta Ads', 'chatgpt:ChatGPT'].map(item => ({platform: item.split(':')[0], label: item.split(':')[1], sessions: 611, share: 20, rate: 12.5}))]})],
  edges: [['origin:direct', 'p1:/', 120], ['origin:google', 'p1:/', 30], ['origin:google', 'p1:other', 50], ['p1:/', 'p2:/pao', 70], ['p2:/pao', 'p3:/contato', 30], ['p3:/contato', 'signal:whatsapp', 10]].map(([from, to, sessions]) => ({from, to, sessions, returning: 2}))});

(async () => {
  const {flowBaseSummary} = await import(path.join(root, 'frontend/reports-v1/flowBaseSummary.js'));
  const summary = flowBaseSummary(BASE(30));
  assert.equal(summary.onePage, 130, 'saídas da 1ª página são as visitas de uma página só');
  assert.deepEqual(summary.depth.map(step => step.sessions), [200, 70, 30]);
  assert.equal(summary.entries[0].rate, 6);
  assert.deepEqual(summary.entries[0].origins.map(item => [item.platform, item.share]), [['direct', 80], ['google', 20]]);
  assert.deepEqual(summary.entries[0].devices.map(item => item.share), [80, 2, 18]);
  assert.equal(summary.entries[1].devices, null, 'sem tela medida não vira 0%');
  assert.deepEqual(summary.origins.map(item => item.convertedShare), [80, 20]);
  assert.deepEqual(flowBaseSummary({...BASE(30), totals: {sessions: 200, returning: 0, converted: 0}}).origins.map(item => item.convertedShare), [0, 0], 'sem conversão não divide por zero');
  assert.deepEqual(flowBaseSummary({...BASE(30), nodes: [], totals: {sessions: 0, returning: 0, converted: 0}}).depth.map(step => step.share), [0, 0, 0]);

  const {conversionSteps, fillDays, originsSplit} = await import(path.join(root, 'frontend/reports-v1/hubs/journey/siteConversions.js'));
  const total = steps => steps.reduce((sum, step) => sum + Object.values(step.types).reduce((a, b) => a + b, 0), 0);
  assert.equal(conversionSteps(DAILY(30)).length, 30);
  assert.equal(conversionSteps(DAILY(90)).length, 13, 'períodos longos viram semanas');
  assert.equal(total(conversionSteps(DAILY(90))), 10, 'agrupar por semana não perde conversão');
  assert.equal(total(conversionSteps(DAILY(30), 'google')), 2);
  assert.deepEqual(fillDays([{day: '2026-01-30', conversions: 2, main: {form: 2}}], '2026-01-29', '2026-02-01').map(item => item.conversions), [0, 2, 0, 0]);
  assert.deepEqual(originsSplit([{platform: 'meta', sessions: 9, converted: 0}, {platform: 'direct', sessions: 5, converted: 2}, {platform: 'social', sessions: 4, converted: 0}]).silent.map(item => item.platform), ['meta']);

  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  try {
    const page = await browser.newPage({viewport: {width: 1440, height: 1000}});
    page.setDefaultTimeout(8000);
    const reads = [], errors = [];
    let mode = 'ok';
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/connect/api/**', route => {
      const url = new URL(route.request().url()), pathname = url.pathname.replace('/connect/api/v2/reports', '');
      reads.push(pathname + url.search);
      if (pathname === '/bootstrap') return route.fulfill({json: boot});
      if (pathname === '/supertag/sites') return route.fulfill({json: {sites: [SITE]}});
      if (pathname === `/flow/sites/${ID}/base`) {
        const body = BASE(Number(url.searchParams.get('days')));
        if (mode === 'error') return route.fulfill({status: 404, json: {error: 'Site não encontrado neste cliente.'}});
        return route.fulfill({json: mode === 'empty' ? {...body, totals: {sessions: 0, returning: 0, converted: 0, rate: null}, nodes: [], edges: [], origins: []} : body});
      }
      if (pathname === `/sites/${ID}/platform-conversions`) return route.fulfill({json: {start: url.searchParams.get('start_date'), end: url.searchParams.get('end_date'),
        platforms: [mode === 'reported' ? {platform: 'google_ads', label: 'Google Ads', status: 'reported', source: 'script', files: [], last_day: '2026-01-31', conversions: 4, clicks: 120,
          daily: DAILY(30).map((item, index) => ({day: item.day, conversions: index % 9 ? null : 1})), campaigns: [{campaign: 'Busca', conversions: 4, clicks: 120}]} : PLATFORMS.google_ads, PLATFORMS.meta_ads]}});
      if (pathname === '/journey/conversion-panel') return route.fulfill({json: PANEL});
      return route.fulfill({json: {}});
    });
    const address = `http://127.0.0.1:${server.address().port}/connect/app/journey/flows?customer=10&scope_site=${ID}`;
    await page.goto(address);
    const home = page.getByRole('region', {name: 'Visão geral do fluxo base'});
    await home.getByText('Até onde as visitas vão').waitFor();
    for (const gone of ['Novo fluxo', 'Gerar fluxo', 'Revisar e publicar']) assert.equal(await page.getByRole('button', {name: gone}).count(), 0, gone);
    for (const gone of ['Publicados', 'Rascunhos e arquivados', 'Modelos']) assert.equal(await page.getByText(gone, {exact: true}).count(), 0, gone);
    assert.ok(await home.getByText('130 visitas').isVisible());
    assert.ok((await home.getByRole('link', {name: 'Início'}).getAttribute('href')).includes('path=%2F'));
    // Conversões: o que a Super Tag mediu e o que as plataformas informam, sem somar nem trocar falta de dado por zero.
    await home.locator('.reports-chart svg').first().waitFor();
    await home.getByText('10 visitas converteram').waitFor();
    await home.getByRole('button', {name: /Google/}).click();
    await home.getByText('vindas de Google').waitFor();
    await home.getByRole('button', {name: 'Ver todas as origens'}).click();
    const google = home.getByRole('article', {name: 'Google Ads'}), meta = home.getByRole('article', {name: 'Meta Ads'});
    await google.getByText('Sem dados neste período').waitFor();
    assert.ok(await google.getByText('3 conversões em 594 cliques').isVisible());
    assert.ok(await meta.getByText('Não conectado').isVisible());
    assert.ok(await meta.getByText('não viu nenhuma visita do Meta Ads').isVisible());
    const entry = home.getByRole('grid', {name: 'Páginas de entrada do fluxo base'}).getByRole('row', {name: /Início/});
    assert.match((await entry.locator('.rs-traffic').innerText()).replace(/\s+/g, ' '), /Acesso direto 120 Google 30/);
    await entry.getByRole('img', {name: 'Celular: 80% (120) · Tablet: 2% (3) · Computador: 18% (27)'}).waitFor();
    const table = home.getByRole('grid', {name: 'Origens do fluxo base'});
    const bars = await table.locator('.flow-home-bar').evaluateAll(items => items.map(item => Math.round(item.getBoundingClientRect().width)));
    assert.ok(Math.max(...bars) - Math.min(...bars) <= 10, `barras do mesmo tamanho: ${bars}`);
    assert.deepEqual(await table.getByRole('columnheader').allInnerTexts(), ['Origem', 'Visitas', 'Participação', 'Converteram', '% das conversões', 'Taxa']);
    assert.match(await table.getByRole('row', {name: /Google/}).innerText(), /20%[\s\S]*2,5%/);
    await table.getByText('% das conversões', {exact: true}).click();
    await table.locator('[aria-sort=descending]', {hasText: '% das conversões'}).waitFor();
    assert.match(await table.getByRole('row').nth(1).innerText(), /Acesso direto/, 'a coluna nova começa da maior');
    if (shots) await page.screenshot({path: path.join(shots, 'home-1440.png'), fullPage: true});
    if (shots) {
      for (const [name, width] of [['tablet', 820], ['phone', 390]]) {
        await page.setViewportSize({width, height: 900}); await page.waitForTimeout(150);
        await page.screenshot({path: path.join(shots, `home-${name}.png`), fullPage: true});
      }
    }
    await page.setViewportSize({width: 390, height: 844}); await page.waitForTimeout(100);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'sem rolagem horizontal no celular');
    await page.setViewportSize({width: 1440, height: 1000});

    // O período escolhido vale para a visão geral e para o mapa, que abre sem ler de novo.
    await home.getByLabel('Período').selectOption('7');
    await home.getByText('últimos 7 dias').waitFor();
    const before = reads.filter(item => item.includes('/base')).length;
    await home.getByRole('button', {name: 'Abrir fluxo completo'}).click();
    await page.locator('.flow-base-map .flow-base-dots circle').first().waitFor({state: 'attached'});
    assert.equal(reads.filter(item => item.includes('/base')).length, before);
    assert.equal(await page.getByLabel('Período').inputValue(), '7');
    // Cartões: origem principal, velocidade só nas páginas, saídas sem converter e nada cortado.
    const slot = id => page.locator(`.flow-base-slot[data-card="${id}"]`);
    await slot('p1:/').getByText('Lenta', {exact: true}).waitFor();
    assert.match(await slot('p1:/').locator('.flow-base-speed').getAttribute('title'), /No celular: 3,1 de 10 \(Ruim\)/);
    assert.match(await slot('p1:/').innerText(), /61% saíram/);
    assert.match(await slot('p1:/').locator('.flow-base-card__origin').getAttribute('title'), /Acesso direto, 80%/);
    assert.equal(await slot('p2:/pao').locator('.flow-base-speed.is-good').count(), 1);
    assert.equal(await slot('p3:/contato').locator('.flow-base-speed.is-none').count(), 1);
    assert.equal(await slot('p1:other').locator('.flow-base-speed').count(), 0, 'grupo não tem nota');
    assert.equal(await slot('p1:other').locator('.flow-base-card__origin').count(), 1);
    const cut = await page.locator('.flow-base-card').evaluateAll(cards => cards.filter(card => card.scrollHeight > card.clientHeight + 1 || [...card.children].some(item => item.getBoundingClientRect().bottom > card.getBoundingClientRect().bottom)).map(card => card.innerText));
    assert.deepEqual(cut, [], 'cartão com conteúdo cortado');
    const names = await page.locator('.flow-base-card__ranking li:not(.is-head) span:first-child').evaluateAll(items => items.filter(item => item.scrollWidth > item.clientWidth).map(item => item.innerText));
    assert.deepEqual(names, [], 'nome de origem cortado');
    if (shots) await page.screenshot({path: path.join(shots, 'map-1440.png')});
    await slot('p2:/pao').hover();
    assert.deepEqual(await page.locator('.flow-base-slot.is-on').evaluateAll(items => items.map(item => item.dataset.card)), ['p1:/', 'p2:/pao', 'p3:/contato']);
    assert.equal(await page.locator('.flow-base-map path.is-on').count(), 2);
    if (shots) {await page.waitForTimeout(200); await page.screenshot({path: path.join(shots, 'map-focus.png')});}
    await page.mouse.move(5, 5);
    assert.equal(await page.locator('.flow-base-stage.is-focusing, .flow-base-stage .is-on').count(), 0);
    await page.goBack();
    await home.waitFor();
    await page.goForward();
    await page.getByRole('button', {name: 'Visão geral'}).click();
    await home.waitFor();

    mode = 'reported'; await page.goto(address);
    await google.getByText('conversões informadas em 120 cliques').waitFor();
    await google.locator('.reports-chart svg').waitFor();
    // Conversões: pago separado das redes e as visitas que ficaram de fora, sem chamar todas de robô.
    await page.goto(address.replace('/journey/flows', '/journey/conversions'));
    await page.getByText('12 visitas ficaram fora desta conta: 9 com marca de robô, 3 na área administrativa do site.').waitFor();
    assert.ok(await page.getByText('A marca de robô existe desde 17 dez: antes disso').isVisible());
    for (const label of ['Meta Ads', 'Redes sociais']) assert.ok(await page.locator('.rs-conv-table .rs-conv-origin', {hasText: label}).isVisible(), label);
    mode = 'empty'; await page.goto(address);
    await page.getByText('Nenhuma visita neste período').waitFor();
    mode = 'error'; await page.goto(address);
    await page.getByText('Site não encontrado neste cliente.').waitFor();
    assert.deepEqual(errors, []);
    console.log('ok');
  } finally {await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exit(1);});
