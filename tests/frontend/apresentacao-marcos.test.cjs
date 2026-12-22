// Apresentação CTV na Prática: rolar a página real informa 15/40/75/100 à Super Tag (modo manual), o botão final
// conta como conversão, ?interno=true não manda nada e os trechos horizontais andam de lado.
// Rodar: CHROME_PATH=".../Google Chrome" node tests/frontend/apresentacao-marcos.test.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const python = fs.existsSync(path.join(root, '.venv/bin/python')) ? path.join(root, '.venv/bin/python') : 'python3';
const origin = 'https://reports.example.test';
const SITE = 'FsPMbluVGo6WbaziClidk4N8';
const base = `${origin}/connect/public/supertag/v1/${SITE}`;
const cors = {'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS', 'Access-Control-Allow-Headers': 'Content-Type'};

const html = execFileSync(python, ['-c', `
import os
from flask import Flask
from aicentralv2.apresentacoes import routes
app = Flask(__name__, static_folder=os.path.join(${JSON.stringify(root)}, 'aicentralv2', 'static'))
app.register_blueprint(routes.bp)
print(app.test_client().get('/connect/a/ctv-na-pratica').get_data(as_text=True))
`], {cwd: root, encoding: 'utf8'});

const TYPES = {'.css': 'text/css', '.js': 'text/javascript', '.jpg': 'image/jpeg', '.png': 'image/png', '.mp4': 'video/mp4', '.ttf': 'font/ttf', '.pdf': 'application/pdf'};

async function setup(context) {
  const events = [];
  await context.route(`${origin}/**`, route => {
    const url = new URL(route.request().url());
    let file = null;
    if (url.pathname.startsWith('/connect/a/_/')) file = path.join(root, 'aicentralv2/apresentacoes/static', url.pathname.slice('/connect/a/_/'.length));
    else if (url.pathname.startsWith('/static/')) file = path.join(root, 'aicentralv2', url.pathname);
    else if (url.pathname === '/v1/supertag.js') file = path.join(root, 'aicentralv2/static/cadu_connect/cadu-supertag-v1.min.js');
    if (url.pathname.startsWith('/connect/a/ctv-na-pratica')) return route.fulfill({contentType: 'text/html', body: html});
    if (url.pathname === `/connect/public/supertag/v1/${SITE}/config.json`) {
      return route.fulfill({headers: cors, json: {site_id: SITE, config_version: 1, visibility_enabled: false, audience_days: 90,
        form_capture: {enabled: false, fields: []}, scroll_marks: [15, 25, 40, 50, 75, 100]}});
    }
    if (url.pathname === `/connect/public/supertag/v1/${SITE}/collect`) {
      if (route.request().method() === 'OPTIONS') return route.fulfill({status: 204, headers: cors});
      // The tag may resend a batch (same event_id); the collector deduplicates, so the test does too.
      JSON.parse(route.request().postData()).events.forEach(item => { if (!events.some(e => e.event_id === item.event_id)) events.push(item); });
      return route.fulfill({status: 202, headers: cors, json: {accepted: 1}});
    }
    if (file && fs.existsSync(file)) return route.fulfill({contentType: TYPES[path.extname(file)] || 'application/octet-stream', body: fs.readFileSync(file)});
    return route.fulfill({status: 404, body: ''});
  });
  return events;
}

async function walk(page) {
  const total = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
  for (let y = 0; y <= total + 400; y += 250) {
    await page.evaluate(top => window.scrollTo({top, behavior: 'instant'}), y);
    await page.waitForTimeout(60);
  }
  await page.waitForTimeout(300);
}

async function leave(page) {
  await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
  await page.waitForTimeout(400);
}

async function marks(browser) {
  const context = await browser.newContext({viewport: {width: 1280, height: 800}});
  const events = await setup(context);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(`${origin}/connect/a/ctv-na-pratica`);
  await page.waitForFunction(() => window.CaduSuperTag && window.CaduSuperTag.getSessionId());

  // Horizontal track: pinned while the page scrolls, the cards move sideways.
  const moved = await page.evaluate(async () => {
    const sec = document.querySelector('#plataformas');
    const track = sec.querySelector('.trilho');
    window.scrollTo({top: sec.offsetTop + (sec.offsetHeight - innerHeight) * 0.9, behavior: 'instant'});
    await new Promise(r => setTimeout(r, 200));
    return [track.style.transform, sec.querySelector('.contador').textContent, Math.round(sec.querySelector('.fixo').getBoundingClientRect().top)];
  });
  assert.match(moved[0], /translate3d\(-\d+/, 'trilho anda de lado com a rolagem');
  assert.equal(moved[1], '4 de 4');
  assert.equal(moved[2], 0, 'trecho fica preso no topo');
  await page.evaluate(() => window.scrollTo({top: 0, behavior: 'instant'}));

  await walk(page);
  await page.click('[data-conversao="falar_executivo"]', {noWaitAfter: true}).catch(() => {});
  await leave(page);
  assert.deepEqual(errors, [], 'sem erros de JavaScript');
  const depths = events.filter(e => e.kind === 'scroll_depth').map(e => e.data.depth);
  assert.deepEqual(depths, [15, 25, 40, 50, 75, 100], 'marcos pelas telas, cada um uma vez');
  assert.ok(events.some(e => e.kind === 'conversion'), 'botão final conta como conversão');
  await context.close();
}

async function interno(browser) {
  const context = await browser.newContext({viewport: {width: 1280, height: 800}});
  const events = await setup(context);
  const page = await context.newPage();
  await page.goto(`${origin}/connect/a/ctv-na-pratica?interno=true`);
  await page.waitForTimeout(800);
  await walk(page);
  await leave(page);
  assert.deepEqual(events, [], 'interno não manda nada');
  await context.close();
}

async function mobile(browser) {
  // Phone and tablet: the sections still pin and slide sideways with the vertical scroll; nothing overflows the page.
  for (const viewport of [{width: 390, height: 844}, {width: 820, height: 1180}]) {
    const context = await browser.newContext({viewport, isMobile: true, hasTouch: true});
    await setup(context);
    const page = await context.newPage();
    await page.goto(`${origin}/connect/a/ctv-na-pratica?interno=true`);
    await page.waitForTimeout(500);
    const result = await page.evaluate(async () => {
      const sec = document.querySelector('#caminho');
      window.scrollTo({top: sec.offsetTop + (sec.offsetHeight - innerHeight) * 0.99, behavior: 'instant'});
      await new Promise(r => setTimeout(r, 250));
      return [document.documentElement.scrollWidth, innerWidth, sec.querySelector('.trilho').style.transform,
        sec.querySelectorAll('.marco.aceso').length, sec.querySelector('.contador').textContent];
    });
    assert.equal(result[0], result[1], `${viewport.width}px: nada rola de lado fora dos trilhos`);
    assert.match(result[2], /translate3d\(-\d+/, `${viewport.width}px: linha do tempo anda de lado com a rolagem`);
    assert.equal(result[3], 6, `${viewport.width}px: todos os passos acesos no fim`);
    assert.equal(result[4], '6 de 6');
    const edges = await page.evaluate(async () => {
      const sec = document.querySelector('#cases'), out = [];
      for (const part of [0, 1]) {
        window.scrollTo({top: sec.offsetTop + sec._distancia * part, behavior: 'instant'});
        await new Promise(r => setTimeout(r, 250));
        out.push(Math.round(sec.querySelector('.fixo').getBoundingClientRect().top));
      }
      return [...out, sec.querySelector('.trilho').lastElementChild.getBoundingClientRect().right <= innerWidth];
    });
    assert.ok(Math.abs(edges[0]) <= 1 && Math.abs(edges[1]) <= 1, `${viewport.width}px: trecho preso do primeiro ao último cartão (${edges})`);
    assert.ok(edges[2], `${viewport.width}px: último cartão aparece inteiro`);
    await swipe(context, page, viewport);
    await context.close();
    await reveals(browser, viewport);
  }
}

async function swipe(context, page, viewport) {
  // A sideways drag moves the track and settles on the next card; a vertical drag is left to the browser.
  await page.evaluate(() => window.scrollTo({top: document.querySelector('#plataformas').offsetTop, behavior: 'instant'}));
  await page.waitForTimeout(200);
  const cdp = await context.newCDPSession(page);
  const y = viewport.height * 0.6;
  const drag = async (from, step) => {
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: from, y}]});
    for (let i = 1; i <= 10; i++) {
      await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x: from + i * step, y}]});
      await page.waitForTimeout(16);
    }
    await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
    await page.waitForTimeout(1200);
    return page.evaluate(() => document.querySelector('#plataformas .contador').textContent);
  };
  assert.equal(await drag(viewport.width * 0.8, -14), '2 de 4', `${viewport.width}px: arrastar para a esquerda vai ao próximo cartão`);
  assert.equal(await drag(viewport.width * 0.2, 14), '1 de 4', `${viewport.width}px: arrastar para a direita volta`);
}

async function dashboards(browser) {
  // Channel/format dashboards: tap, sideways drag and arrow keys switch the panel; only one is visible.
  const context = await browser.newContext({viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true});
  await setup(context);
  const page = await context.newPage();
  await page.goto(`${origin}/connect/a/ctv-na-pratica?interno=true`);
  await page.waitForTimeout(400);
  await page.evaluate(() => window.scrollTo({top: document.querySelector('.ind').getBoundingClientRect().top + scrollY - 80, behavior: 'instant'}));
  await page.waitForTimeout(900);
  const open = () => page.evaluate(() => [...document.querySelectorAll('.ind-painel')].filter(p => getComputedStyle(p).visibility === 'visible').map(p => p.id));
  assert.deepEqual(await open(), ['ind-video']);
  await page.tap('#aba-pausa');
  assert.deepEqual(await open(), ['ind-pausa'], 'toque na aba troca o painel');
  const cdp = await context.newCDPSession(page);
  const box = await page.locator('.ind-painel.ativo').boundingBox();
  const y = box.y + 120;
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchStart', touchPoints: [{x: 300, y}]});
  for (let x = 280; x >= 140; x -= 20) await cdp.send('Input.dispatchTouchEvent', {type: 'touchMove', touchPoints: [{x, y}]});
  await cdp.send('Input.dispatchTouchEvent', {type: 'touchEnd', touchPoints: []});
  assert.deepEqual(await open(), ['ind-inicio'], 'arrastar o painel vai ao próximo');
  await page.focus('#aba-inicio');
  const before = await page.evaluate(() => scrollY);
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(400);
  assert.deepEqual(await open(), ['ind-interativo'], 'seta troca o painel');
  assert.equal(await page.evaluate(() => scrollY), before, 'seta na aba não troca de tela');
  await context.close();
}

async function reveals(browser, viewport) {
  // Every block must reveal while it is on screen, and nothing may stay hidden after reading to the end.
  const context = await browser.newContext({viewport, isMobile: true, hasTouch: true});
  await setup(context);
  const page = await context.newPage();
  await page.addInitScript(() => {
    window.__fora = [];
    new MutationObserver(list => list.forEach(({target, oldValue}) => {
      if (!target.classList.contains('visivel') || /visivel/.test(oldValue || '')) return;
      const r = target.getBoundingClientRect();
      if (r.top >= innerHeight || r.bottom <= 0) window.__fora.push(target.className);
    })).observe(document, {subtree: true, attributes: true, attributeFilter: ['class'], attributeOldValue: true});
  });
  await page.goto(`${origin}/connect/a/ctv-na-pratica?interno=true`);
  await page.waitForTimeout(500);
  await walk(page);
  const [outside, hidden] = await page.evaluate(() => [window.__fora,
    [...document.querySelectorAll('[data-revela], [data-palavras], .fluxo, .venn, .pontos')].filter(el => !el.closest('.visivel')).map(el => el.textContent.trim().slice(0, 30))]);
  assert.deepEqual(outside, [], `${viewport.width}px: nada anima fora da vista`);
  assert.deepEqual(hidden, [], `${viewport.width}px: nada fica escondido no fim`);
  await context.close();
}

async function keyboard(browser) {
  const context = await browser.newContext({viewport: {width: 1280, height: 800}});
  await setup(context);
  const page = await context.newPage();
  await page.emulateMedia({reducedMotion: 'reduce'});
  await page.goto(`${origin}/connect/a/ctv-na-pratica?interno=true`);
  await page.waitForTimeout(500);
  const at = () => page.evaluate(() => Math.round(window.scrollY));
  const top = sel => page.evaluate(s => Math.round(document.querySelector(s).getBoundingClientRect().top + window.scrollY), sel);
  await page.keyboard.press('ArrowDown');
  await page.waitForTimeout(100);
  assert.equal(await at(), await top('#numeros'), 'seta para baixo vai à próxima tela');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowRight');
  await page.waitForTimeout(100);
  assert.equal(await page.evaluate(() => document.querySelector('#plataformas .contador').textContent), '2 de 4', 'dentro do trecho lateral, cada tecla é um cartão');
  await page.keyboard.press(String(await page.evaluate(() => [...document.querySelectorAll('.tela')].findIndex(t => t.id === 'caminho') + 1)));
  await page.waitForTimeout(100);
  assert.equal(await at(), await top('#caminho'), 'número vai direto à tela');
  await page.keyboard.press('End');
  await page.waitForTimeout(100);
  assert.equal(await at(), await page.evaluate(() => document.documentElement.scrollHeight - innerHeight), 'End vai ao fim');
  await context.close();
}

async function main() {
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  await marks(browser);
  await interno(browser);
  await mobile(browser);
  await dashboards(browser);
  await keyboard(browser);
  await browser.close();
  console.log('apresentacao-marcos: ok');
}
main().catch(error => { console.error(error); process.exit(1); });
