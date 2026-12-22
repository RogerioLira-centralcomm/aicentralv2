// Login and password screens of the Super Tag on computer, tablet and phones: everything fits, nothing overlaps, the
// link received is kept, and CentralX keeps its own look. Run after `npm run build:auth`:
//   node tests/frontend/auth-super-tag.test.cjs      (SCREENSHOT_DIR=<folder> saves the pictures)
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const statics = path.resolve(__dirname, '../../aicentralv2/static');
const MIME = {'.css': 'text/css', '.js': 'text/javascript', '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp'};
const NEXT = '/connect/app/journey/live?scope_site=abc';
const common = {product: 'cadu', brandName: 'Super Tag do Cadu', brandUrl: '/inicio', logoUrl: '/static/images/cadu/products/connect-icon.png', messages: []};
const pages = {
  login: {...common, page: 'login', formAction: '/login', forgotUrl: '/forgot-password', plansUrl: '/connect/a/planos', next: NEXT},
  erro: {...common, page: 'login', formAction: '/login', forgotUrl: '/forgot-password', plansUrl: '/connect/a/planos', next: NEXT, messages: [['error', 'Email ou senha incorretos.']]},
  senha: {...common, page: 'forgot-password', formAction: '/forgot-password', loginUrl: '/login'},
  enviado: {...common, page: 'forgot-password', formAction: '/forgot-password', loginUrl: '/login', requestSent: true},
  nova: {...common, page: 'reset-password', formAction: '/reset-password/t', loginUrl: '/login', userName: 'Ana'},
  centralx: {page: 'login', product: 'centralx', isCorporate: true, brandName: 'CentralX', brandUrl: '/', logoUrl: '/static/images/cc_logo.png', formAction: '/login', forgotUrl: '/forgot-password', next: '', messages: []},
};
const shell = data => `<!doctype html><html lang="pt-BR" data-cadu-theme="light" data-cadu-skin="workspace"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="stylesheet" href="/static/cadu_workspace/untitled/workspace-kit.css"><link rel="stylesheet" href="/static/cadu_auth/app.css"><link rel="stylesheet" href="/static/css/cadu-auth-motion.css">
<body><div id="cadu-auth-root"></div><script id="cadu-auth-bootstrap" type="application/json">${JSON.stringify(data)}</script><script type="module" src="/static/cadu_auth/app.js"></script></body></html>`;
let posted = null;
const server = http.createServer((req, res) => {
  const {pathname} = new URL(req.url, 'http://127.0.0.1');
  if (req.method === 'POST') {
    let body = '';
    req.on('data', part => { body += part; });
    return req.on('end', () => { posted = new URLSearchParams(body); res.writeHead(200, {'Content-Type': 'text/html'}); res.end('<h1>ok</h1>'); });
  }
  const file = pathname.startsWith('/static/') && path.join(statics, pathname.slice(8));
  if (file) {
    if (!fs.existsSync(file)) { res.writeHead(404); return res.end(); }
    res.writeHead(200, {'Content-Type': MIME[path.extname(file)] || 'application/octet-stream'});
    return res.end(fs.readFileSync(file));
  }
  const data = pages[pathname.slice(1)];
  res.writeHead(data ? 200 : 404, {'Content-Type': 'text/html; charset=utf-8'});
  res.end(data ? shell(data) : '');
});

const SIZES = [['desktop', 1440, 900], ['laptop', 1280, 640], ['tablet', 820, 1180], ['tablet-landscape', 1024, 768], ['phone', 390, 844], ['phone-small', 320, 568]];

async function check(browser, origin, [name, width, height], page) {
  const touch = width < 1200;
  const context = await browser.newContext({viewport: {width, height}, hasTouch: touch, isMobile: touch, reducedMotion: 'reduce'});
  const tab = await context.newPage(), errors = [];
  tab.on('pageerror', error => errors.push(String(error)));
  await tab.goto(`${origin}/${page}`);
  await tab.waitForSelector('.st-form h1');
  await tab.waitForFunction(() => [...document.images].every(image => image.complete && image.naturalWidth));
  if (process.env.SCREENSHOT_DIR) await tab.screenshot({path: path.join(process.env.SCREENSHOT_DIR, `${page}-${name}.png`)});
  const seen = await tab.evaluate(() => {
    const box = selector => { const el = document.querySelector(selector); const r = el && el.getBoundingClientRect(); return r && r.width ? {left: r.left, right: r.right, top: r.top, bottom: r.bottom, height: r.height} : null; };
    const hits = (a, b) => Boolean(a && b && a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom);
    const live = box('.st-live'), visit = box('.st-visit'), say = box('.st-say'), pill = box('.st-brand.is-pill'), side = box('.st-side'), panel = box('.st-panel');
    return {
      wide: document.documentElement.scrollWidth - innerWidth, tall: document.documentElement.scrollHeight - innerHeight,
      overlaps: {liveVisit: hits(live, visit), visitSay: hits(visit, say), liveSay: hits(live, say), pillLive: hits(pill, live), sideLive: innerWidth <= 960 && hits(side, live)},
      cut: live && (live.right > panel.right || live.bottom > panel.bottom || live.top < panel.top),
      fonts: [...document.querySelectorAll('.st-form input:not([type=hidden])')].map(input => parseFloat(getComputedStyle(input).fontSize)),
      labels: [...document.querySelectorAll('.st-form .cadu-auth-field')].map(field => { const label = field.querySelector('label').getBoundingClientRect(), input = field.querySelector('input'); const r = input.getBoundingClientRect(); return label.top >= r.top && label.bottom <= r.top + parseFloat(getComputedStyle(input).paddingTop) + 2; }),
      button: getComputedStyle(document.querySelector('.st-form button[type=submit], .st-form a.cadu-auth-wide')).backgroundColor,
      text: document.body.innerText,
    };
  });
  const where = `${page} ${name}`;
  assert.deepEqual(errors, [], where);
  assert.ok(seen.wide <= 0, `${where}: sobra para o lado ${seen.wide}`);
  assert.deepEqual(Object.entries(seen.overlaps).filter(([, hit]) => hit), [], `${where}: sobreposição`);
  assert.ok(!seen.cut, `${where}: cartão cortado`);
  assert.ok(seen.fonts.every(size => size >= 16) && seen.labels.every(Boolean), `${where}: campos ${JSON.stringify([seen.fonts, seen.labels])}`);
  assert.equal(seen.button, 'rgb(6, 109, 239)', where);
  assert.doesNotMatch(seen.text, /Workspace|Reports|Planner|Studio|Em breve/, where);
  if (page === 'login' && height >= 640) assert.ok(seen.tall <= 0, `${where}: precisa rolar ${seen.tall}`);
  await context.close();
}

async function main() {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({executablePath: process.env.CHROME_PATH || undefined});
  try {
    for (const size of SIZES) await Promise.all(['login', 'erro', 'senha', 'enviado', 'nova'].map(page => check(browser, origin, size, page)));

    const tab = await browser.newPage();
    await tab.goto(`${origin}/login`);
    await tab.click('button[type=submit]');
    assert.equal(posted, null, 'campos vazios não são enviados');
    assert.equal(await tab.locator('.st-form [aria-invalid="true"]').count(), 2);
    const before = await tab.locator('.st-live > b').innerText();
    await tab.waitForFunction(value => document.querySelector('.st-live > b').innerText !== value, before, {timeout: 8000});
    await tab.fill('#email', 'ana@empresa.com');
    await tab.fill('#password', 'senha-de-teste');
    await tab.click('.cadu-auth-toggle');
    assert.equal(await tab.getAttribute('#password', 'type'), 'text');
    await tab.click('button[type=submit]');
    await tab.waitForSelector('text=ok');
    assert.equal(posted.get('next'), NEXT, 'o endereço recebido segue com o formulário');

    await tab.goto(`${origin}/centralx`);
    await tab.waitForSelector('.cadu-auth-card h1');
    assert.equal(await tab.locator('.st-page').count(), 0);
    assert.match(await tab.innerText('.cadu-auth-card'), /Acesse o CentralX/);
  } finally {
    await browser.close();
    server.close();
  }
  console.log('ok: login e senha da Super Tag em 6 tamanhos');
}
main().catch(error => { console.error(error); process.exit(1); });
