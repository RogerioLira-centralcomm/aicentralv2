import React, {useCallback, useEffect, useRef, useState} from 'react';
import {Check, CheckCircle, Copy01, Download01, XClose} from '@untitledui/icons';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';
import {ReportsFieldInput} from './ReportsFieldInput.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {ReportsTextArea} from './ReportsTextArea.jsx';
import {useFullScreenDialog} from './ReportsWizard.jsx';
import {json, reportUrl} from './reportsCommon.jsx';
import {customerParam} from './shell/customerScope.js';
import {OBJECTIVES, readingRows, typedHost} from './siteSetup.js';
import './new-site.css';

const API = '/connect/api/v2/reports/supertag';
const POLL_EVERY = 10000, OPEN_SITE_EVERY = 60000, POLL_FOR = 600000;
const STATES = {
  waiting: ['Aguardando a tag', 'Conferimos sozinhos. Pode fechar esta tela: avisamos por e-mail quando a primeira visita chegar.'],
  installed: ['Tag instalada', 'Abra o site em outra aba para gerar a primeira visita.'],
  active: ['Recebendo visitas', 'A instalação está confirmada. Reunimos 24 horas de sinais e as análises abrem sozinhas.'],
};

function SiteIcon({src, name}) {
  const [failed, setFailed] = useState('');
  return <span className="ns-icon" aria-hidden="true">{src && failed !== src ? <img src={src} alt="" referrerPolicy="no-referrer" onError={() => setFailed(src)}/> : (name || '·').trim().charAt(0).toUpperCase()}</span>;
}

/** Second half of the form: the code, and the installation confirmed by itself while the screen is visible. */
function Install({site, call, gtm, email, onResend, onOpen}) {
  const [method, setMethod] = useState(gtm ? 'gtm' : 'direct');
  const [copied, setCopied] = useState('');
  const [check, setCheck] = useState(null);
  const [checking, setChecking] = useState(false);
  const [failure, setFailure] = useState('');
  const title = useRef(null);
  const code = (method === 'gtm' ? site.snippet_gtm : site.snippet) || '';
  const verify = useCallback(async live => {
    try {
      const result = await json(`${API}/sites/${site.id}/verify-install${live ? '' : '?live=0'}`);
      // The quiet check does not open the site: only a first visit is news over what the last opening found.
      setCheck(current => live || !current?.live || result.state === 'active' ? result : current); setFailure('');
      return result.state;
    } catch (error) {if (live) setFailure(error.message); return null;}
  }, [site.id]);
  useEffect(() => {
    title.current?.focus();
    const started = Date.now();
    let opened = started, timer, stopped = false;
    const step = async live => {
      const state = document.hidden ? null : await verify(live);
      if (stopped || state === 'active' || Date.now() - started > POLL_FOR) return;
      timer = setTimeout(() => {
        const due = !document.hidden && Date.now() - opened >= OPEN_SITE_EVERY;
        if (due) opened = Date.now();
        step(due);
      }, POLL_EVERY);
    };
    step(true);
    return () => {stopped = true; clearTimeout(timer);};
  }, [verify]);
  const verifyNow = async () => {setChecking(true); await verify(true); setChecking(false);};
  const copy = async () => {
    try {await navigator.clipboard.writeText(code); setCopied('Copiado');} catch {setCopied('Selecione e copie');}
    setTimeout(() => setCopied(''), 2500);
  };
  const download = () => {
    const url = URL.createObjectURL(new Blob([code], {type: 'text/plain;charset=utf-8'}));
    Object.assign(document.createElement('a'), {href: url, download: `cadu-supertag-${method === 'gtm' ? 'gtm-' : ''}${site.allowed_host}.txt`}).click();
    URL.revokeObjectURL(url);
  };
  const state = check?.state || 'waiting';
  const hint = state !== 'waiting' || !check?.live ? STATES[state][1]
    : check.redirect_to ? `O site redireciona para ${check.redirect_to}. A tag precisa estar em ${site.allowed_host}.`
    : check.reachable === false ? 'Não conseguimos abrir o site para conferir. A primeira visita confirma a instalação.'
    : check.gtm_detected ? 'O site usa Google Tag Manager, mas a tag ainda não está no contêiner publicado.' : STATES.waiting[1];
  return <section className="ns-block" aria-labelledby="ns-install">
    <h1 id="ns-install" ref={title} tabIndex={-1}>Instalar a Super Tag</h1>
    <div className="rs-segmented rs-segmented--sm" role="group" aria-label="Onde instalar">
      {[['gtm', 'Google Tag Manager'], ['direct', 'Código do site']].map(([id, text]) => <button key={id} type="button" aria-pressed={method === id} onClick={() => setMethod(id)}>{text}</button>)}
    </div>
    <p className="ns-hint">{method === 'gtm' ? 'Crie uma tag “HTML personalizado”, cole o código, acione em “Todas as páginas” e publique o contêiner.' : 'Cole antes de </head>, no modelo usado por todas as páginas.'} Use só um dos dois caminhos.</p>
    <pre className="ns-code" aria-label="Código da Super Tag" tabIndex={0}>{code}</pre>
    <div className="ns-actions">
      <Button type="button" size="md" color={state === 'waiting' ? 'primary' : 'secondary'} iconLeading={copied === 'Copiado' ? Check : Copy01} onPress={copy}>{copied || 'Copiar código'}</Button>
      <Button type="button" size="md" color="secondary" iconLeading={Download01} onPress={download}>Baixar .txt</Button>
    </div>
    {email && <p className={`ns-hint${email.error ? ' is-error' : ''}`} role={email.error ? 'alert' : 'status'}>
      {email.busy ? 'Enviando o código por e-mail…' : email.error ? email.error : `Código enviado para ${email.sent.join(' e ')}.`}
      {!email.busy && <> <button type="button" className="ns-link" onClick={onResend}>Reenviar</button></>}</p>}
    <div className={`ns-state is-${state}`} role="status">
      {state === 'waiting' ? <i className="rs-spinner" aria-hidden="true"/> : <CheckCircle size={20} aria-hidden="true"/>}
      <div><strong>{STATES[state][0]}</strong><p>{hint}</p></div>
    </div>
    {failure && <p className="ns-hint is-error" role="alert">{failure}</p>}
    <div className="ns-actions ns-actions--end">
      {state !== 'active' && <Button type="button" size="lg" color="tertiary" isDisabled={checking} isLoading={checking} onPress={verifyNow}>Verificar agora</Button>}
      <Button type="button" size="lg" color={state === 'waiting' ? 'secondary' : 'primary'} onPress={onOpen}>Ver o painel</Button>
    </div>
  </section>;
}

/**
 * "Novo site": the one screen where a site is registered, the first of an account or the tenth. It asks for the address;
 * reading it opens the rest already filled, and saving opens the installation in the same place. Nothing the person typed
 * is ever replaced, and a site we cannot read can still be saved. The client is asked only when there is more than one.
 * `customerId`: the client of what asked for the site (a flow), which may not be the one in the sidebar.
 * `first` changes no element of the screen: only the addresses it calls (the account has no access yet) and where "Sair" goes.
 */
export function NewSiteForm({data, onClose, onSaved, first = false, customerId = ''}) {
  const customers = (data.customers || []).filter(item => item.status !== 'archived');
  const [form, setForm] = useState(() => ({url: '', label: '', description: '', objective: '', installer: '', customerId: (customers.some(item => String(item.id) === String(customerId)) ? String(customerId) : '') || customerParam() || (customers.length === 1 ? String(customers[0].id) : '')}));
  const [reading, setReading] = useState(null);
  const [status, setStatus] = useState('idle');
  const [note, setNote] = useState('');
  const [saved, setSaved] = useState(null);
  const [email, setEmail] = useState(null);
  const [opened, setOpened] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const touched = useRef(new Set());
  const sequence = useRef(0), lastRead = useRef('');
  const source = first ? '/connect/api/v2/reports/first-site' : API;
  const post = (url, payload = {}) => json(url, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf}, body: JSON.stringify(payload)});
  const call = (path, payload = {}) => post(`${API}${path}`, payload);
  const edit = (field, value) => {touched.current.add(field); setForm(current => ({...current, [field]: value}));};
  const fill = values => setForm(current => ({...current, ...Object.fromEntries(Object.entries(values).filter(([field, value]) => value && !touched.current.has(field)))}));

  const leave = () => {
    if (!saved) onClose?.();
    else if (onSaved) onSaved(saved.site);
    else location.assign(reportUrl('overview', {customer: saved.site.customer_id || '', scope_site: saved.site.id}));
  };
  const dialog = useFullScreenDialog({busy, onClose: leave});
  useEffect(() => {dialog.current?.querySelector('input')?.focus({preventScroll: true});}, []);

  const changeUrl = value => {
    sequence.current += 1; lastRead.current = '';
    setReading(null); setStatus('idle'); setNote('');
    // Another address: what the previous one filled leaves with it, what the person typed stays.
    setForm(current => ({...current, url: value, ...Object.fromEntries(['label', 'description', 'objective'].filter(field => !touched.current.has(field)).map(field => [field, '']))}));
  };
  const read = async (address = form.url) => {
    const value = address.trim();
    if (!value || value === lastRead.current) return;
    if (!typedHost(value)) {setNote('Confira o endereço. Exemplo: www.exemplo.com.br'); return;}
    const current = ++sequence.current, mine = () => current === sequence.current;
    lastRead.current = value;
    setReading(null); setStatus('reading'); setNote(''); setOpened(true);
    const query = `?url=${encodeURIComponent(value.includes('://') ? value : `https://${value}`)}`;
    // The quick look brings the name and the icon while the complete one is still running.
    json(`${source}/site-check${query}`).then(quick => {if (mine()) {setReading(existing => existing || {host: quick.host, favicon: quick.favicon}); fill({label: quick.title?.slice(0, 120)});}}).catch(() => {});
    try {
      const result = await json(`${source}/site-read${query}`);
      if (!mine()) return;
      if (result.redirect_to) {setReading({redirect: result.redirect_to}); setStatus('idle'); return;}
      setReading(result); setStatus(result.reachable ? 'done' : 'failed');
      if (result.reachable) fill({label: result.title, description: result.description, objective: result.objective?.value});
      else setNote('Não conseguimos ler o site. Preencha os dados e siga: a instalação funciona do mesmo jeito.');
    } catch (failure) {
      if (!mine()) return;
      setStatus('failed'); setNote(`${failure.message} Você ainda pode preencher os dados e seguir.`);
    }
  };
  const pickAddress = host => {changeUrl(host); read(host);};

  const host = reading?.host || typedHost(form.url);
  const missing = [!host && 'o endereço', !form.label.trim() && 'o nome', !form.objective && 'o objetivo', customers.length > 0 && !form.customerId && 'o cliente'].filter(Boolean);
  const ready = !missing.length && !reading?.redirect;
  // The rest of the form shows when there is something to fill it with; what the person already typed never hides.
  const showFields = opened && (!reading?.redirect || touched.current.size > 0);
  const sendEmail = async site => {
    setEmail({busy: true, sent: []});
    try {
      const result = await call(`/sites/${site.id}/install-email`);
      setEmail(result.sent.length ? {sent: result.sent, error: result.failed.length ? `Não foi possível enviar para ${result.failed.join(' e ')}.` : ''} : {sent: [], error: 'O e-mail com o código não foi enviado.'});
    } catch (failure) {setEmail({sent: [], error: failure.message});}
  };
  const save = async event => {
    event.preventDefault();
    if (busy || saved) return;
    if (!ready) {read(); return;}
    setBusy(true); setError('');
    try {
      const result = await post(`${source}/sites`, {label: form.label.trim(), allowed_host: host, description: form.description.trim(), objective: form.objective, favicon: reading?.favicon || '',
        installer_email: form.installer.trim(), ...(reading?.token ? {reading: reading.token} : {}), ...(!first && form.customerId ? {customer_id: form.customerId} : {})});
      sequence.current += 1;
      setSaved(result);
      if (!result.reused) {call(`/sites/${result.site.id}/prepare`).catch(() => {}); sendEmail(result.site);}
    } catch (failure) {setError(failure.message);} finally {setBusy(false);}
  };

  const rows = readingRows(reading?.items);
  const customerName = customers.find(item => String(item.id) === String(saved?.site.customer_id))?.name;
  return <div ref={dialog} className="ns untitled-scope" role="dialog" aria-modal="true" aria-label="Novo site">
    <header className="ns-bar"><span className="ns-brand"><img src="/static/images/cadu/products/connect-icon.png" alt=""/>Super Tag</span>
      {first ? <Button size="sm" color="tertiary" iconLeading={XClose} isDisabled={busy} href="/logout">Sair</Button> : <Button size="sm" color="tertiary" iconLeading={XClose} isDisabled={busy} onPress={leave}>Sair</Button>}</header>
    <div className="ns-scroll"><div className="ns-column">
      {saved ? <>
        <section className="ns-saved" aria-label="Site salvo">
          <SiteIcon src={reading?.favicon} name={saved.site.label}/>
          <div><strong>{saved.site.label}</strong><p>{[saved.site.allowed_host, customers.length > 1 && customerName].filter(Boolean).join(' · ')}</p></div>
          <span>{saved.reused ? 'Já estava conectado' : 'Site salvo'}</span>
        </section>
        <Install site={saved.site} call={call} gtm={reading?.items?.gtm?.status === 'ok'} email={email} onResend={() => sendEmail(saved.site)} onOpen={leave}/>
      </> : <form className="ns-form" onSubmit={save} noValidate>
        <div className="ns-title"><h1>Novo site</h1><p>Digite o endereço. A leitura do site preenche o resto.</p></div>
        <div className="ns-address">
          <ReportsFieldInput label="Endereço do site" required inputMode="url" autoCapitalize="none" autoComplete="off" spellCheck="false" value={form.url} placeholder="www.exemplo.com.br"
            onChange={event => changeUrl(event.target.value)} onBlur={() => read()} onPaste={event => {const field = event.currentTarget; setTimeout(() => read(field.value));}}
            onKeyDown={event => {if (event.key === 'Enter' && form.url.trim() !== lastRead.current) {event.preventDefault(); read();}}}/>
          <Button type="button" size="md" color={showFields ? 'secondary' : 'primary'} isDisabled={!form.url.trim() || status === 'reading'} isLoading={status === 'reading'} onPress={() => {lastRead.current = ''; read();}}>Ler site</Button>
        </div>
        {note && <p className="ns-hint" role="status">{note}</p>}
        {reading?.redirect && <p className="ns-hint" role="status">Este endereço leva para {reading.redirect}. <button type="button" className="ns-link" onClick={() => pickAddress(reading.redirect)}>Usar {reading.redirect}</button></p>}

        {showFields && <>
          <div className="ns-name"><SiteIcon src={reading?.favicon} name={form.label}/>
            <ReportsFieldInput label="Nome" required maxLength={120} value={form.label} placeholder={status === 'reading' ? 'Lendo o título…' : ''} onChange={event => edit('label', event.target.value)}/></div>
          <ReportsTextArea label="Descrição" rows={2} maxLength={300} value={form.description} placeholder={status === 'reading' ? 'Lendo a descrição…' : ''} onChange={event => edit('description', event.target.value)}/>
          <fieldset className="ns-objective"><legend>Objetivo do site</legend>
            <div>{OBJECTIVES.map(([id, label]) => <label key={id} className={form.objective === id ? 'is-chosen' : ''}><input type="radio" name="ns-objective" value={id} checked={form.objective === id} onChange={() => edit('objective', id)}/>{label}</label>)}</div>
            {reading?.objective && <p className="ns-hint">{form.objective === reading.objective.value ? 'Sugerido. ' : ''}{reading.objective.reason}</p>}
          </fieldset>
          {customers.length > 1 && <ReportsNativeSelect label="Cliente" required value={form.customerId} onChange={event => edit('customerId', event.target.value)}>
            <option value="">Escolha o cliente</option>{customers.map(item => <option key={item.id} value={String(item.id)}>{item.name}</option>)}
          </ReportsNativeSelect>}

          {(status === 'reading' || rows.length > 0) && status !== 'failed' && <section className="ns-found" aria-labelledby="ns-found" aria-busy={status === 'reading'}>
            <h2 id="ns-found">O que encontramos</h2>
            {rows.length ? <dl>{rows.map(row => <div key={row.key} className={row.found ? 'is-found' : ''}><dt>{row.label}</dt><dd>{row.text}</dd></div>)}</dl>
              : <p className="ns-hint" role="status"><i className="rs-spinner" aria-hidden="true"/>Lendo sitemap, llms.txt e tags instaladas. Você já pode salvar.</p>}
          </section>}
          <div className="ns-installer"><ReportsFieldInput label="E-mail de quem vai instalar (opcional)" type="email" autoComplete="off" value={form.installer} placeholder="dev@agencia.com.br" onChange={event => edit('installer', event.target.value)}/>
            <p className="ns-hint">O código vai para o seu e-mail e, se informado, para esta pessoa.</p></div>
          <footer className="ns-foot">
            {error ? <p className="ns-hint is-error" role="alert">{error}</p> : missing.length > 0 && status !== 'reading' ? <p className="ns-hint">Falta {missing.length > 1 ? `${missing.slice(0, -1).join(', ')} e ${missing.at(-1)}` : missing[0]}.</p> : null}
            <Button type="submit" size="lg" color="primary" isDisabled={!ready || busy} isLoading={busy}>Salvar e instalar a tag</Button>
          </footer>
        </>}
      </form>}
    </div></div>
  </div>;
}
