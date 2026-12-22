// Primeiro acesso: o formulário Novo site sem o campo Cliente, preenchido pela leitura, e a instalação na mesma tela.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..'), shots = process.env.FIRST_SITE_SHOTS || '';
const html = '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"><link rel="stylesheet" href="/static/cadu_connect/react/untitled.css"></head><body class="portal portal--connect"><div id="cadu-reports-v1-root"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
const types = {'.css': 'text/css', '.js': 'text/javascript', '.png': 'image/png', '.svg': 'image/svg+xml'};
const server = http.createServer((req, res) => {
  const pathname = new URL(req.url, 'http://x').pathname, file = path.join(root, 'aicentralv2', pathname);
  if (pathname.startsWith('/static/')) {
    if (!file.startsWith(path.join(root, 'aicentralv2', 'static')) || !fs.existsSync(file)) {res.statusCode = 404; return res.end();}
    res.setHeader('content-type', types[path.extname(file)] || 'application/octet-stream');
    return fs.createReadStream(file).pipe(res);
  }
  res.setHeader('content-type', 'text/html'); res.end(html);
});
const SITE = {id: '11111111-1111-4111-8111-111111111111', label: 'Colégio Sol', allowed_host: 'www.colegiosol.com.br', customer_id: 10,
  snippet: '<script src="https://x.test/v1/supertag.js" data-site="pub_123" async></script>', snippet_gtm: '<script>/* gtm */</script>'};

const NO = {status: 'absent'};
const READING = {reachable: true, host: 'www.colegiosol.com.br', status: 200, title: 'Colégio Sol', description: 'Do infantil ao médio, em período integral.', favicon: '', token: 'selo',
  objective: {value: 'enrollment', reason: 'Encontramos chamadas de inscrição ou matrícula.'},
  items: {sitemap: {status: 'ok', pages: 142}, llms: NO, analytics: {status: 'ok', ids: ['G-ABC12345'], via: 'gtm'}, gtm: {status: 'ok', ids: ['GTM-ABCD']}, pixels: {status: 'ok', names: ['Meta Pixel']}, consent: NO, supertag: NO}};

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  const open = async (width, height, allowed = true) => {
    const page = await browser.newPage({viewport: {width, height}});
    page.setDefaultTimeout(8000);
    const posts = [], gets = [], errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/connect/api/**', async route => {
      const request = route.request(), name = new URL(request.url()).pathname.replace('/connect/api/v2/reports', '');
      if (request.method() === 'GET') {
        gets.push(name);
        if (name === '/bootstrap') return route.fulfill({json: {ready: false, csrf: 't', first_site: {allowed, client_id: 7, client_name: 'Grupo Sol'}}});
        if (name === '/first-site/site-check') return route.fulfill({json: {host: 'www.colegiosol.com.br', title: 'Colégio Sol', status: 200, favicon: ''}});
        if (name === '/first-site/site-read') return route.fulfill({json: new URL(request.url()).searchParams.get('url').includes('velho') ? {redirect_to: 'www.colegiosol.com.br'} : READING});
        return route.fulfill({json: {state: 'waiting', live: true, reachable: true, gtm_detected: true}});
      }
      const body = request.postDataJSON(); posts.push([name, body, request.headers()['x-csrf-token']]);
      if (name === '/first-site/sites') return route.fulfill({status: 201, json: {site: SITE, reused: false}});
      return route.fulfill({json: name.endsWith('/install-email') ? {sent: ['ana@x.com'], failed: []} : {ok: true}});
    });
    await page.goto(`${base}/connect/app`);
    await page.waitForSelector('.ns h1');
    return {page, posts, gets, errors};
  };
  const shot = async (page, name) => {if (shots) await page.screenshot({path: path.join(shots, `${name}.png`)});};
  const fits = page => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

  await Promise.all([['desktop', 1440, 900], ['tablet', 820, 1180], ['celular', 390, 844], ['estreito', 320, 640]].map(async ([name, width, height]) => {
    const {page, posts, gets, errors} = await open(width, height);
    assert.equal(await page.locator('.ns :is(input,select,textarea)').count(), 1, 'only the address before the reading');
    assert.equal(await page.getByRole('link', {name: 'Sair'}).getAttribute('href'), '/logout');
    assert(await page.evaluate(() => document.activeElement.tagName === 'INPUT'));
    await page.keyboard.press('Escape');
    assert(await page.getByRole('heading', {name: 'Novo site'}).isVisible());
    assert(await fits(page)); await shot(page, `${name}-1`);
    await page.getByLabel('Endereço do site').fill('velho.com.br'); await page.keyboard.press('Enter');
    await page.getByRole('button', {name: 'Usar www.colegiosol.com.br'}).click();
    await page.getByText('G-ABC12345').waitFor();
    assert.equal(await page.getByLabel('Nome', {exact: false}).first().inputValue(), 'Colégio Sol');
    assert(await page.getByRole('radio', {name: 'Inscrições'}).isChecked());
    assert.equal(await page.locator('.ns select').count(), 0, 'no client to choose');
    assert(await fits(page)); await page.evaluate(() => document.querySelector('.ns-scroll').scrollTo(0, 0)); await shot(page, `${name}-2`);
    await page.getByRole('button', {name: 'Salvar e instalar a tag'}).click();
    await page.getByRole('heading', {name: 'Instalar a Super Tag'}).waitFor();
    await page.getByText('Código enviado para ana@x.com').waitFor();
    const [, body] = posts.find(item => item[0] === '/first-site/sites');
    assert.deepEqual(body, {label: 'Colégio Sol', allowed_host: 'www.colegiosol.com.br', description: READING.description, objective: 'enrollment', favicon: '', installer_email: '', reading: 'selo'});
    assert(posts.every(item => item[2] === 't') && !gets.some(item => item.startsWith('/supertag/site-') || item === '/supertag/sites'));
    assert(await fits(page)); await shot(page, `${name}-3`);
    assert.deepEqual(errors, []); await page.close();
  }));

  const refused = await open(1280, 800, false);
  assert(await refused.page.getByRole('heading', {name: 'Peça acesso à sua equipe'}).isVisible());
  assert.equal(await refused.page.locator('input').count(), 0); await shot(refused.page, 'sem-acesso');
  await browser.close(); server.close();
  console.log('first site: ok');
})().catch(error => {console.error(error); process.exit(1);});
