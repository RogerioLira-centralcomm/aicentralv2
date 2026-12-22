// Renders the Página 360 route against simulated APIs. Run after building Reports:
//   REPORTS_BUILD_DIR=<vite outDir> node tests/frontend/reports-page-detail.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const buildDir = process.env.REPORTS_BUILD_DIR || path.join(root, 'aicentralv2/static/cadu_connect/react');
const clientId = 1000000000;
const siteId = '8f1f2c3a-0000-4000-8000-000000000001';
// Real shape: two big origins and one big exit next to many nodes under 1%, whose labels used to pile up.
const conversionMap = (() => {
  const origins = [['Meta Ads', 6310], ['Google Ads', 2985], ['Outras campanhas', 709], ['Acesso direto', 56], ['Busca orgânica', 20], ['Outros sites', 19], ['ChatGPT', 6], ['Redes sociais', 2]];
  const steps = [['n:exit', 'Saiu do site', 8428, 0], ['n:enroll', 'Foi para a inscrição', 565, 565], ['n:other', 'Outras páginas', 385, 45], ['n:whatsapp', 'Clicou no WhatsApp', 269, 269],
    ...[['/contato', 105], ['/cbm/ensino-fundamental-anos-iniciais', 93], ['/cbm/ensino-medio', 63], ['/cbm/ensino-fundamental-anos-finais', 60], ['/cbm/betim', 47], ['/cbm/bh-floresta-series-iniciais-e-finais', 45]]
      .map(([page, value]) => [`n:page:${page}`, page, value, 20]), ['n:active', 'Sessão em andamento', 47, 0]];
  return {
    nodes: [...origins.map(([label]) => ({id: `o:${label}`, column: 0, label})), {id: 'page', column: 1, label: 'Esta página'},
      ...steps.map(([id, label]) => ({id, column: 2, label})), {id: 'r:yes', column: 3, label: 'Converteu no site'}, {id: 'r:no', column: 3, label: 'Não converteu'}],
    links: [...origins.map(([label, value]) => ({source: `o:${label}`, target: 'page', value})), ...steps.map(([id, , value]) => ({source: 'page', target: id, value})),
      ...steps.flatMap(([id, , value, yes]) => [{source: id, target: 'r:yes', value: yes}, {source: id, target: 'r:no', value: value - yes}]).filter(link => link.value)],
  };
})();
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

let quiet = null;      // set by the last checks: which answers the attention panel gets
let captureState = {status: 'missing', device: 'mobile', captured_at: null, width: null, height: null, image_url: null, available: true};
const captureCalls = [];
const metrics = {sessions: 124, visitors: 98, views: 140, entrances: 100, exits: 60, exit_rate: 48.4, single_page_rate: 35,
  avg_active_seconds: 83, median_active_seconds: 45, scroll_25: 80, scroll_50: 55, scroll_75: 30, scroll_100: 12, clicks: 70,
  clicks_per_session: 0.56, form_submits: 9, conversions_on_page: 4, converted_sessions: 11, session_conversion_rate: 8.9,
  measured_visits: 90, reliable: true};
const overview = {
  page: {site_id: siteId, site_label: 'Site principal', host: 'exemplo.com.br', path: '/lp/verao'},
  window: {days: 30, since: '2026-09-01T00:00:00Z', until: '2026-10-01T00:00:00Z', timezone: 'America/Sao_Paulo', rolling: true},
  has_data: true, metrics, previous: {...metrics, sessions: 100},
  previous_unavailable: null, change: {sessions: {absolute: 24, relative: 24}, session_conversion_rate: {absolute: -1.2, relative: -12}},
  conversion_types: [{key: 'whatsapp', label: 'WhatsApp', sessions: 8}, {key: 'form', label: 'Formulário', sessions: 4}],
  conversion_excluded: [{reason: 'portal', label: 'Saída para área de clientes ou outro site da marca', sessions: 7, examples: ['portal.exemplo.com.br']}],
  sources: [{platform: 'google', label: 'Google Ads', sessions: 80, converted_sessions: 9}, {platform: 'direct', label: 'Acesso direto', sessions: 44, converted_sessions: 2}],
  devices: [{device: 'mobile', label: 'Celular', sessions: 90, converted_sessions: 8}, {device: 'desktop', label: 'Computador', sessions: 34, converted_sessions: 3}],
  paid: {available: true, note: 'Nota de teste.', campaigns: [{campaign_external_id: '111', campaign_name: 'Verão Search', currency: 'BRL', clicks: 100, cost_micros: 50000000, conversions: 5, cost_per_conversion_micros: 10000000}],
    observed_campaigns: [{utm_campaign: 'verao', sessions: 70, converted_sessions: 9, matched_campaign_id: null}],
    search_terms: [{search_term: 'tênis de verão', clicks: 40, cost_micros: 20000000, conversions: 2}],
    keywords: [{keyword_text: 'tênis', match_type: 'PHRASE', quality_score: 7, clicks: 40, cost_micros: 20000000}]},
  health: {monitored: true, latest: {status: 'online', http_status: 200, duration_ms: 180, checked_at: '2026-10-01T12:00:00Z', detail: 'Página respondendo'},
    timeline: [{status: 'online', checked_at: '2026-10-01T12:00:00Z'}, {status: 'offline', checked_at: '2026-10-01T11:00:00Z'}]},
  dictionary: [{key: 'sessions', label: 'Sessões', source: 'Super Tag', definition: 'Sessões distintas.'}],
};

const week = (index, sessions, conversions) => ({start: `2026-09-${String(3 + 7 * index).padStart(2, '0')}`, end: index === 3 ? '2026-09-30' : `2026-09-${String(9 + 7 * index).padStart(2, '0')}`,
  sessions, visitors: sessions - 3, conversions, conversion_rate: 100 * conversions / sessions, exit_rate: 40 + 3 * index, avg_active_seconds: 70 + 4 * index, reliable: true,
  types: {form: 1, whatsapp: conversions - 1, signup: 0, phone: 0, email: 0}, sources: {google: sessions - 10, direct: 10}, lcp: {mobile: index ? 3100 - 200 * index : null, desktop: 1800}});
const trend = {unit: 'week', left_out_days: 2, items: [week(0, 24, 2), week(1, 28, 2), week(2, 30, 3), week(3, 36, 4)],
  sources: [{key: 'google', label: 'Google Ads'}, {key: 'direct', label: 'Acesso direto'}], types: [{key: 'form', label: 'Formulário'}, {key: 'whatsapp', label: 'WhatsApp'}],
  vitals: {min_samples: 10, ranges: {lcp: {good: 2500, poor: 4000}, inp: {good: 200, poor: 500}, cls: {good: 0.1, poor: 0.25}},
    devices: {mobile: {samples: 64, grade: 'poor', score: 4, metrics: {lcp: {value: 2900, grade: 'improve'}, inp: {value: 180, grade: null}, cls: {value: 0.31, grade: 'poor'}}}}}};
const heatDetail = device => ({device, page: {site_id: siteId, path: '/lp/verao'}, summary: {views: 100, sessions: 90, clicks: 50, scroll_25: 80, scroll_50: 55, scroll_75: 30, scroll_100: 12},
  heat: {columns: 100, rows: 300, peak: 30, total: 40, points: [[50, 60, 30], [40, 250, 10]]},
  elements: {named: 3, unnamed_clicks: 4, unnamed_share: 8, items: [{element_id: null, label: 'Inscreva-se', kind: 'button', kind_label: 'Botão', clicks: 30, share: 60, x: 505, y: 202, floating: false},
    {element_id: null, label: 'Fale conosco', kind: 'link', kind_label: 'Link', clicks: 10, share: 20, x: 405, y: 835, floating: false}, {element_id: null, label: 'WhatsApp', kind: 'icon', kind_label: 'Ícone', clicks: 6, share: 12, x: null, y: null, floating: true}]},
  zones: [{label: 'Topo', range: '0–25%', clicks: 30, share: 75}, {label: 'Meio alto', range: '25–50%', clicks: 0, share: 0}, {label: 'Meio baixo', range: '50–75%', clicks: 0, share: 0}, {label: 'Fim', range: '75–100%', clicks: 10, share: 25}],
  devices: []});

async function main() {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const page = await browser.newPage({viewport: {width: 1440, height: 900}});
  page.setDefaultTimeout(10000);
  const errors = [], calls = [];
  page.on('pageerror', error => { errors.push(error.message); console.error('PAGEERROR', error.message); }); page.on('console', m => { if (m.type() === 'error') console.error('CONSOLE', m.text()); });
  await page.route('**/workspace/api/creditos/resumo', route => route.fulfill({json: {monthly_usage_percentage: 10}}));
  await page.route('**/connect/api/v2/reports/**', route => {
    const url = new URL(route.request().url());
    const name = url.pathname.replace('/connect/api/v2/reports', '');
    calls.push(name + url.search);
    if (name === '/bootstrap') return route.fulfill({json: {ready: true, client: {client_id: clientId, client_name: 'Cliente', role: 'admin'}, csrf: 'x',
      clients: [{id: clientId, name: 'Cliente'}], accounts: [], campaigns: [], reports: [], link_tests: [], workspace_projects: [], features: {}}});
    if (name === '/pages/overview') return route.fulfill({json: overview});
    if (quiet && name === '/pages/suggestions') return route.fulfill({json: {suggestions: [], skipped: [], rules: []}});
    if (quiet && name === '/alerts') return route.fulfill({json: {alerts: quiet.alerts}});
    if (quiet?.trendFails && name === '/pages/trend') return route.fulfill({status: 500, json: {error: 'Falhou.'}});
    if (name === '/alerts') return route.fulfill({json: {alerts: [['a1', '/lp/verao/', 'open', 'Muita saída nesta página'], ['a2', '/lp/verao/promo', 'open', 'Alerta de outra página'], ['a3', '/lp/verao', 'silenced', 'Alerta silenciado']]
      .map(([id, page_path, status, title]) => ({id, page_path, status, title, site_id: siteId, rule: 'high_bounce', severity: 'high', summary: 'Resumo do alerta.', evidence: [], first_seen_at: '2026-09-28T12:00:00Z'}))}});
    if (name === '/pages/trend') return route.fulfill({json: trend});
    if (name === '/journey/heatmap-detail') return route.fulfill({json: heatDetail(url.searchParams.get('device'))});
    if (name === '/pages/capture' && route.request().method() === 'GET') return route.fulfill({json: captureState});
    if (name === '/pages/capture' && route.request().method() === 'POST') {
      captureCalls.push({csrf: route.request().headers()['x-csrf-token'], body: route.request().postDataJSON()});
      captureState = {status: 'ready', device: 'mobile', captured_at: 1790000000, width: 390, height: 1560, message: null, available: true,
        image_url: `/connect/api/v2/reports/pages/capture/image?site_id=${siteId}&path=%2Flp%2Fverao&device=mobile&v=1`};
      return route.fulfill({status: 202, json: {...captureState, started: true}});
    }
    if (name === '/pages/capture/image') return route.fulfill({contentType: 'image/png', body: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')});
    if (name === '/pages/suggestions') return route.fulfill({json: {skipped: ['A coleta de palavras negativas ainda não chegou para todas as contas: não dá para dizer se um termo já está bloqueado.'],
      rules: [{rule: 'negative_candidate', title: 'Termo de pesquisa para considerar como negativa', when: 'Regra de teste.'}],
      suggestions: [{id: 'paid_page_down:page', rule: 'paid_page_down', severity: 'high', title: 'Página fora do ar com anúncio gastando', summary: 'A verificação mais recente mostra a página com problema.',
        evidence: [{label: 'Estado', value: 'Indisponível', unit: 'text'}, {label: 'Custo no período', value: 50000000, unit: 'money', currency: 'BRL'}, {label: 'Cliques pagos', value: 100, unit: 'count'}],
        action: 'Confirme se a página abre.', anchor: 'saude'},
        {id: 'negative_candidate:1', rule: 'negative_candidate', severity: 'medium', title: 'Termo de pesquisa para considerar como negativa', summary: '“tênis grátis” gerou cliques sem conversão.',
          evidence: [{label: 'Termo', value: 'tênis grátis', unit: 'text'}, {label: 'Conversões', value: 0, unit: 'count'}], action: 'Avalie adicionar como negativa.', anchor: 'origem-paga'}]}});
    if (name === '/pages/conversion-map') return route.fulfill({json: {has_data: true, reliable: true, total: 10107, ...conversionMap,
      crm: {available: true, stages: [{key: 'lead', label: 'Lead', sessions: 12, rate: 12}, {key: 'qualified', label: 'Lead qualificado', sessions: 5, rate: 5}, {key: 'sale', label: 'Venda', sessions: 2, rate: 2}]},
      crm_coverage: {events: 20, with_visitor: 18}, notes: ['Nota A.', 'Nota B.']}});
    if (name === '/journey/navigation') return route.fulfill({json: {totals: {sessions: 100, views: 140, single_page_sessions: 20}, paths: [], origins: [],
      pages: [{site_id: siteId, host: 'exemplo.com.br', path: '/lp/verao', views: 140, visitors: 90, entries: 80, exits: 50, single_page: 20, conversions: 4, avg_active_seconds: 42, exit_rate: 35.7,
        exit_converted: 6, exit_conversion_rate: 12, origins: [{origin: 'meta_ads', label: 'Meta Ads', sessions: 70, share: 70}, {origin: 'google_ads', label: 'Google Ads', sessions: 30, share: 30}]}]}});
    if (name === '/supertag/sites') return route.fulfill({json: {sites: [{id: siteId, label: 'Site principal', allowed_host: 'exemplo.com.br'}]}});
    if (name === `/supertag/sites/${siteId}/events`) return route.fulfill({json: {pages: [{page_path: '/lp/verao', views: 140, conversions: 4}]}});
    return route.fulfill({json: {}});
  });

  await page.goto(`${base}/connect/app/pages?site_id=${siteId}&path=%2Flp%2Fverao&days=30`);
  await page.getByRole('heading', {name: '/lp/verao'}).waitFor();
  const text = await page.locator('.page-detail').innerText();
  for (const expected of ['124', '8,9%', '1 min 23 s', 'Google Ads', 'Celular', 'Verão Search', 'R$', 'tênis de verão', 'Sem correspondência', 'Disponível', 'Como lemos esses números']) {
    assert.ok(text.includes(expected), `a página deve mostrar "${expected}"`);
  }
  // The numbers come first; speed is a short panel further down, with the three measures one click away.
  await page.getByRole('heading', {name: 'Core Web Vitals'}).waitFor();
  assert.ok(!(await page.locator('#velocidade').innerText()).includes('2,9 s'), 'as medidas começam fechadas');
  await page.locator('.page-suggestion', {hasText: 'Página lenta no celular'}).getByRole('link', {name: 'Ver os dados'}).click();
  await page.locator('.page-vitals-more[open]').waitFor();
  const vitals = await page.locator('#velocidade').innerText();
  for (const expected of ['Mais acessos', '4,0', '2,9 s', 'Melhorar', '180 ms', 'Poucos dados', '0,31', 'Ruim', 'Sem medições']) assert.ok(vitals.includes(expected), `a velocidade deve mostrar "${expected}"`);
  const top = selector => page.locator(selector).first().evaluate(node => node.getBoundingClientRect().top);
  assert.ok(await top('#numeros') < await top('#comportamento') && await top('#comportamento') < await top('.page-fold') && await top('.page-fold') < await top('#evolucao')
    && await top('#evolucao') < await top('#velocidade'), 'números, comportamento, heatmap, evolução e só então velocidade');
  const conversions = await page.locator('.page-detail-conversions').innerText();
  for (const expected of ['11 sessões converteram', 'WhatsApp 8', 'Fora da conta']) assert.ok(conversions.includes(expected), `o resumo de conversões deve mostrar "${expected}"`);
  await page.getByRole('heading', {name: 'Evolução semanal'}).waitFor();
  assert.ok((await page.locator('#evolucao').innerText()).includes('os 2 dias mais antigos ficam fora'), 'diz quais dias não formam semana');
  await page.locator('.page-trend-figure .apexcharts-svg').nth(4).waitFor();
  assert.equal(await page.locator('.page-trend-figure').count(), 5, 'cinco gráficos semanais');
  // The heat never captures by itself.
  await page.locator('.page-fold').getByText('Ainda não há captura desta página neste aparelho.').waitFor();
  assert.ok(calls.some(call => call.includes('heatmap-detail') && call.includes('device=mobile')) && !calls.some(call => call.includes('heatmap-detail') && call.includes('device=desktop')), 'abre no aparelho com mais acessos');
  assert.equal(captureCalls.length, 0, 'não captura sozinho');
  assert.equal(await top('#acoes'), await top('#comportamento'), 'alertas e comportamento lado a lado');
  assert.ok(text.includes('▲ 24 % vs. período anterior') || text.includes('▲ 24% vs. período anterior'), 'mostra a variação de sessões');
  assert.ok(calls.some(call => call.includes('/pages/overview') && call.includes('days=30') && call.includes('path=%2Flp%2Fverao')), 'consulta o endpoint com período e caminho');
  await page.screenshot({path: process.env.SCREENSHOT_DIR ? path.join(process.env.SCREENSHOT_DIR, 'page-detail-desktop.png') : undefined, fullPage: true});

  const kpiText = (await page.locator('.page-detail-kpi').allInnerTexts()).join(' | ');
  assert.ok(/antes: [\d,]+%/.test(kpiText) && !kpiText.includes('p.p.'), `taxas mostram o valor anterior, sem p.p.: ${kpiText}`);
  await page.getByRole('heading', {name: 'Alertas e ações sugeridas'}).waitFor();
  await page.getByText('Prioridade alta').first().waitFor();
  const suggestionText = await page.locator('#acoes').innerText();
  for (const expected of ['Página fora do ar com anúncio gastando', 'R$', '50,00', 'tênis grátis', 'O que verificar', 'não dá para dizer', 'Como decidimos', 'Alerta aberto', 'Muita saída nesta página']) assert.ok(suggestionText.includes(expected), `as ações devem mostrar "${expected}"`);
  assert.equal(await page.locator('.page-suggestion').count(), 4, 'um alerta desta página, a velocidade e as duas ações');
  assert.ok(!suggestionText.includes('Alerta de outra página') && !suggestionText.includes('Alerta silenciado'), 'só alertas abertos desta página');
  assert.ok((await page.locator('.page-suggestion', {hasText: 'Página fora do ar'}).locator('a').getAttribute('href')) === '#saude', 'a ação aponta para o dado de origem');
  assert.ok(await page.locator('#saude').count() === 1 && await page.locator('#origem-paga').count() === 1, 'as âncoras existem');
  await page.getByRole('heading', {name: 'Mapa de conversão'}).waitFor();
  await page.locator('.page-detail-sankey').waitFor();
  const mapText = await page.locator('.page-detail-sankey').textContent();
  for (const expected of ['Google Ads', 'Esta página', '/contato', 'Saiu do site', 'Converteu no site', '2.985 · 29,5%']) assert.ok(mapText.includes(expected), `o mapa de conversão deve mostrar "${expected}"`);
  assert.equal(await page.locator('.page-detail-sankey-links path').count(), conversionMap.links.length, 'uma faixa por conexão');
  const collisions = await page.locator('.page-detail-sankey').evaluate(svg => {
    const boxes = [...svg.querySelectorAll('text')].map(node => ({text: node.textContent, box: node.getBBox()}));
    const bars = [...svg.querySelectorAll('rect')].map(node => ({text: 'barra', box: node.getBBox()}));
    const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y + 1 < b.y + b.height && b.y + 1 < a.y + a.height;
    const view = svg.viewBox.baseVal;
    return [...boxes.flatMap((a, i) => [...boxes.slice(i + 1), ...bars].filter(b => hit(a.box, b.box)).map(b => `${a.text} × ${b.text}`)),
      ...boxes.filter(({box}) => box.x < view.x || box.y < view.y || box.x + box.width > view.x + view.width || box.y + box.height > view.y + view.height).map(({text}) => `${text} fora do mapa`)];
  });
  assert.deepEqual(collisions, [], 'nenhum rótulo encosta em outro rótulo, em uma barra ou sai do mapa');
  if (process.env.SCREENSHOT_DIR) await page.locator('.page-detail-sankey-wrap').screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'sankey.png')});
  const crmText = await page.locator('.page-detail-crm').innerText();
  assert.ok(crmText.includes('Lead qualificado') && crmText.includes('12'), 'mostra as etapas do CRM');
  // Without a capture the map still works on a blank page, and nothing is captured without the click.
  const map = page.locator('.heat-explorer');
  await map.getByRole('heading', {name: 'Mapa de interação'}).waitFor();
  await map.locator('.heat-explorer-stage.is-blank').waitFor();
  assert.ok((await map.innerText()).includes('usa tokens'), 'avisa sobre o custo da captura');
  await map.getByRole('button', {name: 'Capturar'}).click();
  await map.locator('.heat-explorer-stage img').waitFor();
  assert.equal(await page.getByText('Mostrando a captura anterior').count(), 0, 'captura boa não traz aviso');
  assert.deepEqual([captureCalls.length, captureCalls[0].csrf, captureCalls[0].body.device, captureCalls[0].body.path], [1, 'x', 'mobile', '/lp/verao'], 'uma captura, com CSRF');
  await page.locator('.page-fold-thumb').nth(1).waitFor();      // the same capture feeds the thumbs on top
  assert.equal(await map.locator('.heat-pin').count(), 2, 'só quem tem lugar na página ganha marcador');
  assert.ok((await map.locator('.heat-elements').innerText()).includes('em vários pontos da página'), 'diz quem não tem um lugar só');
  // List and map point at each other.
  await map.locator('.heat-elements button', {hasText: 'Fale conosco'}).click();
  await map.locator('.heat-pin.is-active', {hasText: '10 cliques'}).waitFor();
  await page.waitForFunction(() => document.querySelector('.heat-explorer-view').scrollTop > 100);
  if (process.env.SCREENSHOT_DIR) await map.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'explorer.png')});
  await map.locator('.heat-pin.is-active').click();
  assert.equal(await map.locator('.heat-pin.is-active').count(), 0, 'clicar de novo solta o elemento');
  // Reading a point with the pointer: the hot spot at 50.5% × 20.2% of the page.
  await map.locator('.heat-explorer-view').evaluate(node => node.scrollTo({top: 0, behavior: 'instant'}));
  await map.locator('.heat-explorer-view').scrollIntoViewIfNeeded();
  const box = await map.locator('.heat-explorer-stage').boundingBox();
  await page.mouse.move(box.x + box.width * 0.505, box.y + box.height * 0.19);
  const lens = await map.locator('.heat-lens').innerText();
  for (const expected of ['30 cliques aqui', '75% dos cliques', '85% das sessões']) assert.ok(lens.includes(expected), `a leitura do ponto deve mostrar "${expected}": ${lens}`);
  const note = await map.locator('.heat-lens > div').boundingBox();
  assert.ok(note.x >= box.x && note.x + note.width <= box.x + box.width, 'a leitura do ponto não sai da página');
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'lens.png')});
  await map.getByRole('tab', {name: 'Rolagem'}).click();
  assert.equal(await map.locator('.heat-pin').count(), 0, 'na rolagem não há marcadores');
  await map.getByRole('tab', {name: 'Cliques'}).click();
  await map.getByRole('tab', {name: 'Computador'}).click();
  await page.waitForFunction(() => document.querySelector('.heat-explorer-stage')?.classList.contains('is-desktop'));
  assert.ok(calls.some(call => call.includes('heatmap-detail') && call.includes('device=desktop')), 'filtra por dispositivo');
  assert.ok((await map.getByRole('link', {name: 'Abrir no Heatmap'}).getAttribute('href')).includes(`scope_site=${siteId}`), 'abre o heatmap do mesmo site');
  await page.getByLabel('Período', {exact: true}).selectOption('7');
  await page.waitForFunction(() => location.search.includes('days=7'));
  assert.ok(calls.some(call => call.includes('days=7')), 'troca de período refaz a consulta');

  // With a capture, the first screen shows clicks and scroll, and each thumb opens the full heatmap on that device.
  await page.reload();
  await page.locator('.page-fold-thumb').nth(1).waitFor();
  await page.getByText('75% dos cliques são na primeira tela').waitFor();
  assert.equal(await page.locator('.page-fold-thumb').first().getAttribute('href'), '#interacao', 'a miniatura leva ao mapa da página');
  await page.locator('.page-trend-figure .apexcharts-svg').nth(4).waitFor();
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'page-detail-capture.png'), fullPage: true});

  // A failed recapture keeps the old image, and the page says so.
  captureState = {...captureState, status: 'failed', message: 'O site não respondeu.'};
  await page.reload();
  await page.getByText('O site não respondeu. Mostrando a captura anterior.').first().waitFor();
  // The heatmap is read only when the person is about to reach it.
  await page.locator('#interacao').scrollIntoViewIfNeeded();
  await page.locator('.heat-explorer-stage img').waitFor();

  // Silenced speed does not come back as an action, and the all-clear needs the speed answer.
  const allClear = page.getByText('Nenhum alerta aberto nesta página');
  quiet = {alerts: [{id: 's1', page_path: '/lp/verao', status: 'silenced', title: 'Página lenta para o visitante', site_id: siteId, rule: 'page_speed_poor', severity: 'high', summary: '',
    evidence: [{label: 'Aparelho', value: 'celular', unit: 'text'}], first_seen_at: '2026-09-28T12:00:00Z'}]};
  await page.reload();
  await allClear.waitFor();
  assert.equal(await page.locator('.page-suggestion').count(), 0, 'velocidade silenciada não volta como ação');
  quiet = {alerts: [], trendFails: true};
  await page.reload();
  await page.locator('#velocidade [role="alert"]').waitFor();
  await page.locator('#acoes .rs-placeholder').waitFor({state: 'detached'});
  assert.equal(await allClear.count(), 0, 'sem a velocidade não diz que está tudo bem');
  quiet = null;

  await page.setViewportSize({width: 390, height: 844});
  await page.waitForTimeout(300);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 'sem rolagem horizontal no celular');

  // The old address lands on Site & Jornada → Páginas, a table of every page that opens the page view.
  await page.goto(`${base}/connect/app/pages?site_id=${siteId}`);
  await page.getByRole('heading', {name: 'Páginas', level: 1}).waitFor();
  assert.match(page.url(), /\/connect\/app\/journey\/pages/, 'endereço antigo redireciona');
  await page.getByRole('link', {name: 'Verao'}).waitFor();
  const href = await page.getByRole('link', {name: 'Verao'}).getAttribute('href');
  assert.ok(href.includes('site_id=' + siteId) && href.startsWith('/connect/app/journey/pages'), 'a lista liga à página escolhida');
  const listed = (await page.getByRole('row', {name: /Verao/}).innerText()).replace(/\s+/g, ' ');
  for (const expected of ['Meta Ads 70', 'Google Ads 30', '12%', '6 de 50 saídas']) assert.ok(listed.includes(expected), `a lista deve mostrar "${expected}": ${listed}`);
  if (process.env.SCREENSHOT_DIR) await page.screenshot({path: path.join(process.env.SCREENSHOT_DIR, 'pages-list.png'), fullPage: true});
  assert.equal(await page.locator('h1').count(), 1, 'um único título na página');
  assert.deepEqual(errors, [], 'sem erros de JavaScript');
  await browser.close();
  server.close();
  console.log('reports-page-detail: ok');
}
main().catch(error => { console.error(error); process.exit(1); });
