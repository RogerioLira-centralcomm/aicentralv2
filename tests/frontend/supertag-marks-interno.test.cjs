// Reading marks, progress() and team visits of the public Super Tag (source and the minified file actually served):
// extra marks from config.json (15, 40) count both when scrolling and through CaduSuperTag.progress(), each once per
// page; ?interno=true stops measurement on that browser for the domain, tells GTM through dataLayer, and
// ?interno=false undoes it.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const base = 'https://reports.example.test/connect/public/supertag/v1/marks-ui';
const cors = {'Access-Control-Allow-Origin': 'https://example.test', 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type'};
const PAGE = `<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0}main{height:4000px}</style></head><body><main></main>
<script async src="https://reports.example.test/v1/supertag.js" data-cadu-site="marks-ui"></script></body></html>`;

async function setup(context, file, marks) {
  const events = [];
  await context.route('https://example.test/**', route => route.fulfill({contentType: 'text/html', body: PAGE}));
  await context.route('https://reports.example.test/v1/supertag.js', route => route.fulfill({contentType: 'text/javascript',
    body: fs.readFileSync(path.join(root, 'aicentralv2/static/cadu_connect', file), 'utf8')}));
  await context.route(`${base}/config.json`, route => route.fulfill({headers: cors, json: {site_id: 'marks-ui', config_version: 1,
    visibility_enabled: false, audience_days: 90, form_capture: {enabled: false, fields: []}, ...(marks ? {scroll_marks: marks} : {})}}));
  await context.route(`${base}/collect`, route => {
    if (route.request().method() === 'OPTIONS') return route.fulfill({status: 204, headers: cors});
    JSON.parse(route.request().postData()).events.forEach(item => events.push(item));
    return route.fulfill({status: 202, headers: cors, json: {accepted: 1}});
  });
  return events;
}

async function leave(page) {
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
  await page.waitForTimeout(400);
}

const depths = (events, pagePath) => events.filter(item => item.kind === 'scroll_depth' && (!pagePath || item.path === pagePath)).map(item => item.data.depth);

async function marksAndProgress(browser, file) {
  const context = await browser.newContext({viewport: {width: 800, height: 600}});
  const events = await setup(context, file, [15, 25, 40, 50, 75, 100]);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('https://example.test/deck');
  await page.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());
  const answers = await page.evaluate(() => [window.CaduSuperTag.progress(10), window.CaduSuperTag.progress(45),
    window.CaduSuperTag.progress(30), window.CaduSuperTag.progress('80'), window.CaduSuperTag.progress(100), window.CaduSuperTag.isInternal()]);
  await leave(page);
  assert.deepEqual(errors, [], `${file}: sem erros de JavaScript`);
  assert.deepEqual(answers, [false, true, false, false, true, false], `${file}: progress() diz se registrou algo (10% ainda não chega ao primeiro marco)`);
  assert.deepEqual(depths(events, '/deck'), [15, 25, 40, 50, 75, 100], `${file}: cada marco uma vez, em ordem, sem pular os do meio`);

  // Scrolling with the same marks: the band is named by its upper mark, as with 25/50/75/100.
  const scrolled = await context.newPage();
  await scrolled.goto('https://example.test/longa');
  await scrolled.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());
  await scrolled.evaluate(() => window.scrollTo(0, 1000)); // 1000 of 3400: 29%, inside the 25-40 band
  await scrolled.waitForTimeout(150);
  await leave(scrolled);
  assert.deepEqual(depths(events, '/longa'), [40], `${file}: rolagem usa os marcos do site`);
  await context.close();
}

async function defaultMarks(browser, file) {
  const context = await browser.newContext({viewport: {width: 800, height: 600}});
  const events = await setup(context, file, null);
  const page = await context.newPage();
  await page.goto('https://example.test/padrao');
  await page.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());
  await page.evaluate(() => window.CaduSuperTag.progress(60));
  await page.evaluate(() => window.scrollTo(0, 3400));
  await page.waitForTimeout(150);
  await leave(page);
  assert.deepEqual(depths(events, '/padrao'), [25, 50, 100], `${file}: sem marcos extras, continuam 25/50/75/100`);
  await context.close();
}

async function interno(browser, file) {
  const context = await browser.newContext({viewport: {width: 800, height: 600}});
  const events = await setup(context, file, null);
  const page = await context.newPage();
  await page.goto('https://example.test/deck?interno=true');
  await page.waitForFunction(() => window.CaduSuperTag);
  await page.waitForTimeout(500);
  const state = await page.evaluate(() => [window.CaduSuperTag.isInternal(), window.CaduSuperTag.getSessionId(),
    window.CaduSuperTag.progress(100), window.CaduSuperTag.event('chamada', {conversion: true}),
    (window.dataLayer || []).some(item => item && item.cadu_interno === true && item.event === 'cadu_interno'),
    document.cookie.includes('cadu_stg_')]);
  await leave(page);
  assert.deepEqual(state, [true, null, false, false, true, false], `${file}: interno não mede, não grava cookie e avisa o GTM`);

  // The flag stays on the browser without the parameter, on any page of the domain.
  await page.goto('https://example.test/outra');
  await page.waitForFunction(() => window.CaduSuperTag);
  await page.waitForTimeout(500);
  assert.equal(await page.evaluate(() => window.CaduSuperTag.isInternal()), true, `${file}: continua interno sem o parâmetro`);
  await leave(page);
  assert.deepEqual(events, [], `${file}: nenhum evento de visita interna`);

  await page.goto('https://example.test/deck?interno=false');
  await page.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());
  await leave(page);
  assert.equal(await page.evaluate(() => window.CaduSuperTag.isInternal()), false, `${file}: interno=false desfaz`);
  assert.deepEqual(events.filter(item => item.kind === 'page_view').map(item => item.path), ['/deck'], `${file}: volta a medir`);
  await context.close();
}

async function main() {
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  for (const file of ['cadu-supertag-v1.js', 'cadu-supertag-v1.min.js']) {
    await marksAndProgress(browser, file);
    await defaultMarks(browser, file);
    await interno(browser, file);
  }
  await browser.close();
  console.log('supertag-marks-interno: ok');
}
main().catch(error => { console.error(error); process.exit(1); });
