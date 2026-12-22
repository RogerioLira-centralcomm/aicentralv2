// Novo site: um formulário só. O endereço é lido, preenche o resto, e a instalação abre na mesma tela. Também cobre a faixa das fases do site.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const root = path.resolve(__dirname, '../..');
const shots = process.env.WIZARD_SHOTS || '';
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'tests/fixtures/reports_clients_accounts.json'), 'utf8'));
const html = '<!doctype html><html><head><meta charset="utf-8"><link rel="stylesheet" href="/static/cadu_connect/react/app.css"><link rel="stylesheet" href="/static/cadu_connect/react/untitled.css"></head><body class="portal portal--connect"><div id="cadu-reports-v1-root"></div><script type="module" src="/static/cadu_connect/react/app.js"></script></body></html>';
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
const SITE = {id: '11111111-1111-4111-8111-111111111111', label: 'Padaria Sol', allowed_host: 'padaria.test', enabled: true, config: {}, config_version: 1, customer_id: 10,
  snippet: '<script src="https://x.test/v1/supertag.js" data-site="pub_123" async></script>', snippet_gtm: '<script>/* gtm */</script>'};

const NO_TAG = {status: 'absent'};
const READING = {reachable: true, host: 'padaria.test', status: 200, title: 'Padaria Sol', description: 'Pães todos os dias', favicon: '', token: 'selo',
  objective: {value: 'leads', reason: 'Encontramos 1 formulário de contato.'},
  items: {sitemap: {status: 'ok', pages: 142}, llms: NO_TAG, analytics: {status: 'unverified'}, gtm: {status: 'ok', ids: ['GTM-ABCD']}, pixels: {status: 'ok', names: ['Meta Pixel']}, consent: NO_TAG, supertag: NO_TAG}};

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({headless: true, ...(process.env.CHROME_PATH ? {executablePath: process.env.CHROME_PATH} : {})});
  /** A page with the API faked; `state` is what each scenario changes. */
  const open = async (path, state) => {
    const page = await browser.newPage({viewport: {width: 1440, height: 900}});
    page.setDefaultTimeout(8000);
    const calls = [], errors = [], gets = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/connect/api/**', async route => {
      const request = route.request(), url = new URL(request.url()), pathname = url.pathname.replace('/connect/api/v2/reports', '');
      if (request.method() !== 'GET') {
        calls.push({method: request.method(), path: pathname, body: request.postDataJSON()});
        if (pathname === '/supertag/sites') return route.fulfill({status: 201, json: {site: SITE, reused: Boolean(state.reused)}});
        if (pathname.endsWith('/install-email')) return route.fulfill({json: state.email || {sent: ['ana@x.com'], failed: []}});
        return route.fulfill({json: {ok: true}});
      }
      gets.push(pathname + url.search);
      if (pathname === '/bootstrap') return route.fulfill({json: boot});
      if (pathname === '/workspace/map') return route.fulfill({json: fixture['/workspace/map']});
      if (pathname === '/supertag/site-check') return route.fulfill(state.checkFails ? {status: 400, json: {error: 'O site não respondeu.'}} : {json: {host: 'padaria.test', title: 'Início', status: 200}});
      if (pathname === '/supertag/site-read') {
        if (state.gate) await state.gate;
        return route.fulfill({json: typeof state.reading === 'function' ? state.reading(url.searchParams.get('url')) : state.reading || READING});
      }
      if (pathname === '/supertag/sites') return route.fulfill({json: {sites: state.sites || []}});
      if (pathname.endsWith('/verify-install')) return route.fulfill({json: state.verify || {state: 'waiting', live: true, reachable: true, tag_in_html: false, tag_in_gtm: false, gtm_detected: true}});
      return route.fulfill({json: {}});
    });
    await page.goto(base + path);
    return {page, calls, errors, gets};
  };
  const shoot = async (page, name) => {
    for (const [size, width, height] of [['1440', 1440, 1000], ['820', 820, 1100], ['390', 390, 844]]) {
      await page.setViewportSize({width, height}); await page.waitForTimeout(120);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth && [...document.querySelectorAll('.ns-scroll')].every(item => item.scrollWidth <= item.clientWidth)), true, `${name}: sem rolagem horizontal em ${width}px`);
      if (shots) await page.screenshot({path: path.join(shots, `${name}-${size}.png`)});
    }
    await page.setViewportSize({width: 1440, height: 900});
  };
  const start = async state => {
    const opened = await open('/connect/app/supertag', state);
    await opened.page.getByRole('button', {name: 'Conectar site'}).click();
    const dialog = opened.page.getByRole('dialog', {name: 'Novo site'});
    await dialog.waitFor();
    return {...opened, dialog};
  };
  try {
    // Leitura com sucesso: preenche o que está vazio e nunca troca o que a pessoa escreveu.
    {
      let release; const state = {gate: new Promise(resolve => {release = resolve;})};
      const {page, dialog, calls, errors} = await start(state);
      const save = dialog.getByRole('button', {name: 'Salvar e instalar a tag'});
      assert.equal(await page.getByRole('button', {name: /Assistente/}).count(), 0, 'um caminho só');
      assert.equal(await dialog.locator('img[src*="illustrations"]').count(), 0, 'sem ilustração');
      assert.equal(await dialog.locator('input,textarea,select').count(), 1, 'antes da leitura, só o endereço');
      await dialog.getByLabel('Endereço do site').fill('padaria.test');
      await dialog.getByLabel('Endereço do site').press('Enter');
      assert.ok(await save.isDisabled());
      await dialog.getByLabel('Descrição').fill('Texto da pessoa');
      await page.waitForFunction(() => [...document.querySelectorAll('.ns input')].some(input => input.value === 'Início'));
      await dialog.getByText('Você já pode salvar').waitFor();
      release();
      await dialog.getByText('142 páginas').waitFor();
      assert.equal(await dialog.getByLabel('Nome').inputValue(), 'Padaria Sol');
      assert.equal(await dialog.getByLabel('Descrição').inputValue(), 'Texto da pessoa');
      assert.ok(await dialog.getByRole('radio', {name: 'Leads'}).isChecked());
      await dialog.getByText('Pode estar dentro do GTM').waitFor();
      assert.ok(await save.isDisabled(), 'todo site pertence a um cliente');
      await dialog.getByText('Falta o cliente.').waitFor();
      await dialog.getByLabel('Cliente').selectOption('10');
      await dialog.getByLabel('E-mail de quem vai instalar (opcional)').fill('dev@x.com');
      await shoot(page, 'form');
      assert.equal(calls.length, 0, 'nada é criado antes de salvar');
      for (const height of [900, 640]) {
        await page.setViewportSize({width: 1440, height}); const box = await save.boundingBox();
        assert.ok(box.y + box.height <= height, 'salvar fica sempre à vista');
      }
      await page.setViewportSize({width: 1440, height: 900});
      await save.click();

      // Instalação na mesma tela, já na aba do GTM que o site usa.
      await dialog.getByRole('heading', {name: 'Instalar a Super Tag'}).waitFor();
      const created = calls.find(call => call.path === '/supertag/sites').body;
      assert.deepEqual(created, {label: 'Padaria Sol', allowed_host: 'padaria.test', description: 'Texto da pessoa', objective: 'leads', favicon: '', installer_email: 'dev@x.com', reading: 'selo', customer_id: '10'});
      assert.equal(await dialog.getByRole('button', {name: 'Google Tag Manager'}).getAttribute('aria-pressed'), 'true');
      assert.ok((await dialog.getByLabel('Código da Super Tag').textContent()).includes('gtm'));
      await dialog.getByText('Código enviado para ana@x.com.').waitFor();
      await dialog.getByText('Aguardando a tag', {exact: true}).waitFor();
      await dialog.getByText('ainda não está no contêiner publicado').waitFor();
      await shoot(page, 'install');
      state.verify = {state: 'installed', live: true, reachable: true, tag_in_gtm: true};
      await dialog.getByRole('button', {name: 'Verificar agora'}).click();
      await dialog.getByText('Tag instalada', {exact: true}).waitFor();
      // A conferência silenciosa (só banco) não apaga o que a abertura do site encontrou.
      state.verify = {state: 'waiting', live: false};
      await page.waitForResponse(response => response.url().includes('live=0'), {timeout: 15000});
      await page.waitForTimeout(200);
      assert.equal(await dialog.getByText('Tag instalada', {exact: true}).count(), 1);
      state.verify = {state: 'active', live: true};
      await dialog.getByRole('button', {name: 'Verificar agora'}).click();
      await dialog.getByText('Recebendo visitas', {exact: true}).waitFor();
      assert.equal(await dialog.getByRole('button', {name: 'Verificar agora'}).count(), 0);
      await dialog.getByRole('button', {name: 'Ver o painel'}).click();
      await page.waitForURL(url => url.pathname === '/connect/app/journey/flows' && url.searchParams.get('scope_site') === SITE.id);
      assert.equal(calls.filter(call => call.path === '/supertag/sites').length, 1);
      assert.deepEqual(errors, []);
      await page.close();
    }
    // Site que não responde: dá para preencher à mão e seguir. O e-mail que falha pode ser reenviado.
    {
      const state = {checkFails: true, reading: {reachable: false, host: 'padaria.test', status: 403, items: {}, objective: null, token: null}, email: {sent: [], failed: ['ana@x.com']}};
      const {page, dialog, calls} = await start(state);
      await dialog.getByLabel('Endereço do site').fill('https://padaria.test/loja');
      await dialog.getByLabel('Endereço do site').press('Enter');
      await dialog.getByText('Não conseguimos ler o site').waitFor();
      await dialog.getByLabel('Nome').fill('Padaria');
      await dialog.getByLabel('Cliente').selectOption('10');
      await dialog.getByText('Vendas', {exact: true}).click();
      await dialog.getByRole('button', {name: 'Salvar e instalar a tag'}).click();
      await dialog.getByText('O e-mail com o código não foi enviado.').waitFor();
      state.email = {sent: ['ana@x.com'], failed: []};
      await dialog.getByRole('button', {name: 'Reenviar'}).click();
      await dialog.getByText('Código enviado para ana@x.com.').waitFor();
      const created = calls.find(call => call.path === '/supertag/sites').body;
      assert.equal(created.allowed_host, 'padaria.test'); assert.equal(created.objective, 'sales'); assert.ok(!('reading' in created));
      await page.close();
    }
    // Redireciona para outro domínio: a pessoa decide. Domínio já conectado não reenvia e-mail.
    {
      const state = {checkFails: true, reused: true, reading: url => url.includes('velho') ? {redirect_to: 'padaria.test'} : READING};
      const {page, dialog, calls} = await start(state);
      await dialog.getByLabel('Endereço do site').fill('velho.test');
      await dialog.getByRole('button', {name: 'Ler site'}).click();
      await dialog.getByRole('button', {name: 'Usar padaria.test'}).click();
      await dialog.getByText('142 páginas').waitFor();
      assert.equal(await dialog.getByLabel('Endereço do site').inputValue(), 'padaria.test');
      await dialog.getByLabel('Cliente').selectOption('10');
      await dialog.getByRole('button', {name: 'Salvar e instalar a tag'}).click();
      await dialog.getByText('Já estava conectado').waitFor();
      assert.deepEqual(calls.map(call => call.path), ['/supertag/sites']);
      await page.close();
    }
    // Fases do site: sem visita, a faixa toma o lugar dos gráficos; com poucas, os números ficam sem variação.
    const site = extra => ({...SITE, sessions_needed: 30, sessions_30d: 0, setup: {items: READING.items}, monitor_status: 'online', ...extra});
    for (const [name, extra, text] of [
      ['fase-instalacao', {stage: 'installing'}, 'Aguardando a Super Tag'], ['fase-primeiras', {stage: 'first', sessions_30d: 12, events_30d: 40}, '12 de 30 sessões para começar a comparar'],
      ['fase-pouco', {stage: 'low', sessions_30d: 8, events_30d: 20}, 'Pouco tráfego nos últimos 30 dias'], ['fase-ativo', {stage: null, sessions_30d: 30, events_30d: 900}, '']]) {
      const {page, errors} = await open(`/connect/app/journey?customer=10&scope_site=${SITE.id}`, {sites: [site(extra)]});
      if (text) await page.getByText(text).waitFor();
      else {await page.waitForTimeout(800); assert.equal(await page.locator('.st').count(), 0);}
      if (name === 'fase-instalacao') {
        await page.getByText('142 páginas').waitFor(); await page.getByText('No ar').waitFor();
        assert.equal(await page.locator('.rs-journey-overview').count(), 0);
      }
      if (name === 'fase-pouco') {await page.getByRole('button', {name: 'Ver 90 dias'}).click(); await page.waitForURL(url => url.searchParams.get('period') === '90');}
      await shoot(page, name);
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log('ok');
  } finally {await browser.close(); server.close();}
})().catch(error => {console.error(error); process.exit(1);});
