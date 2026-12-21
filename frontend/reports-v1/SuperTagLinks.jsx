import React, {useEffect, useState} from 'react';
import {Copy01, Plus} from '@untitledui/icons';
import {Button} from '../cadu-design-system/untitled-kit/button.tsx';
import {BadgeWithDot} from '../cadu-design-system/untitled-kit/badges.tsx';
import {ReportsDrawer} from './ReportsDrawer.jsx';
import {ReportsFieldInput} from './ReportsFieldInput.jsx';
import {Alert, Card, DataTable, DrawerActions, EmptyNote, Stats} from './ReportsBlocks.jsx';
import {integer, json, shortDate} from './reportsCommon.jsx';

const API = '/connect/api/v2/reports/supertag';

const duration = seconds => {
  if (!seconds) return '—';
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes} min ${seconds % 60 ? `${seconds % 60} s` : ''}`.trim() : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
};

/** How far the contact read: a bar up to the deepest mark, and the mark itself. */
function Reading({depth}) {
  if (!depth) return <span className="text-sm text-tertiary">—</span>;
  return <span className="flex min-w-28 items-center gap-2">
    <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-secondary"><span className="block h-full rounded-full bg-brand-solid" style={{width: `${Math.min(100, depth)}%`}}/></span>
    <span className="w-10 text-right text-sm tabular-nums text-primary">{depth >= 100 ? 'Fim' : `${depth}%`}</span>
  </span>;
}

function Funnel({steps}) {
  const top = Math.max(1, steps[0]?.count || 0);
  return <ol className="flex flex-col gap-2">{steps.map(step => <li key={step.key} className="grid grid-cols-[6rem_minmax(0,1fr)_3rem] items-center gap-3 text-sm">
    <span className="text-secondary">{step.label}</span>
    <span className="h-2.5 overflow-hidden rounded-full bg-secondary"><span className="block h-full rounded-full bg-brand-solid" style={{width: `${step.count / top * 100}%`}}/></span>
    <span className="text-right tabular-nums text-primary">{integer(step.count)}</span>
  </li>)}</ol>;
}

/** Send links of one site: one address per contact, and what each contact did with it. Works on any site with the tag. */
export function SuperTagLinks({data, site}) {
  const [state, setState] = useState(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [creating, setCreating] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [busy, setBusy] = useState('');
  const load = () => json(`${API}/sites/${site.id}/links`).then(setState).catch(failure => setError(failure.message));
  useEffect(() => {setState(null); setError(''); load();}, [site.id]);

  const flash = text => {setNotice(text); setTimeout(() => setNotice(''), 2500);};
  const copy = async url => {
    try {await navigator.clipboard.writeText(url); flash('Link copiado.');} catch (_) {flash('Não foi possível copiar. Selecione o link e copie.');}
  };
  const archive = async (link, archived) => {
    setBusy(link.id); setError('');
    try {
      await json(`${API}/sites/${site.id}/links/${link.id}/archive`, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf}, body: JSON.stringify({archived})});
      await load();
    } catch (failure) {setError(failure.message);} finally {setBusy('');}
  };

  if (!state) return <>{error ? <Alert>{error}</Alert> : <p role="status" className="rs-loading text-sm text-tertiary"><i className="rs-spinner" aria-hidden="true"/>Carregando links…</p>}</>;
  if (!state.ready) return <Card><EmptyNote title="Links de envio chegam na próxima atualização">A tabela dos links é criada no próximo deploy do Reports. Depois disso, cada link criado aqui passa a ser medido.</EmptyNote></Card>;

  const active = state.links.filter(link => !link.archived);
  const shown = showArchived ? state.links : active;
  const opened = active.filter(link => link.visits);
  const reachedEnd = opened.filter(link => (link.max_depth || 0) >= 100).length;
  const columns = [
    ['Empresa e contato', link => <div className="min-w-0">
      <p className="truncate text-sm font-semibold text-primary">{link.company}</p>
      <p className="truncate text-xs text-tertiary">{[link.contact_name, link.contact_email].filter(Boolean).join(' · ') || 'Sem contato'}</p>
      {link.note && <p className="truncate text-xs text-tertiary" title={link.note}>{link.note}</p>}
    </div>],
    ['Página', link => <div className="flex min-w-0 items-center gap-2">
      <span className="max-w-56 truncate font-mono text-xs text-secondary" title={link.url}>{link.url.replace(/^https?:\/\//, '')}</span>
      <Button size="sm" color="tertiary" iconLeading={Copy01} aria-label="Copiar link" onPress={() => copy(link.url)}/>
    </div>],
    ['Enviado', link => <span className="whitespace-nowrap text-sm text-secondary">{shortDate(link.created_at)}</span>],
    ['Visitas', link => integer(link.visits), 'right'],
    ['Leitura', link => <Reading depth={link.max_depth}/>],
    ['Vídeo', link => <span className="text-sm text-secondary">{link.video_completed ? 'Até o fim' : link.video_started ? 'Começou' : '—'}</span>],
    ['Conversões', link => integer(link.conversions), 'right'],
    ['Tempo', link => <span className="whitespace-nowrap text-sm text-secondary">{duration(link.active_seconds)}</span>, 'right'],
    ['Último acesso', link => link.last_at ? <span className="whitespace-nowrap text-sm text-secondary">{shortDate(link.last_at)}</span>
      : <BadgeWithDot type="pill-color" size="sm" color="gray">Não abriu</BadgeWithDot>],
    ...(state.can_edit ? [['', link => <Button size="sm" color="link-gray" isDisabled={busy === link.id} onPress={() => archive(link, !link.archived)}>{link.archived ? 'Restaurar' : 'Arquivar'}</Button>]] : []),
  ];

  return <div className="flex flex-col gap-6">
    {error && <Alert>{error}</Alert>}
    {notice && <Alert tone="success">{notice}</Alert>}
    <Stats items={[['Links ativos', integer(active.length)], ['Abertos', integer(opened.length), active.length ? `${Math.round(opened.length / active.length * 100)}% dos links` : undefined],
      ['Leram até o fim', integer(reachedEnd)], ['Com conversão', integer(opened.filter(link => link.conversions).length)]]}/>
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <Card title="Links enviados" flush description="Um link por contato. Quem abre fica ligado a ele, também nas visitas seguintes sem o link. Visitas da equipe (interno) e de robôs não contam."
        actions={<>
          {state.links.length > active.length && <Button size="sm" color="secondary" onPress={() => setShowArchived(!showArchived)}>{showArchived ? 'Esconder arquivados' : 'Ver arquivados'}</Button>}
          {state.can_edit && <Button size="sm" color="primary" iconLeading={Plus} onPress={() => setCreating(true)}>Novo link</Button>}
        </>}>
        {shown.length ? <DataTable columns={columns} rows={shown} rowKey={link => link.id} minWidth={1040} dense/>
          : <EmptyNote title="Nenhum link ainda">{state.can_edit ? 'Crie um link para cada contato que vai receber a página. Ele aparece aqui com visitas, leitura, vídeo e conversões.' : 'Os links criados para este site aparecem aqui.'}</EmptyNote>}
      </Card>
      <Card title="Funil dos links" description="Quantos contatos chegaram a cada ponto, entre os links ativos.">
        <Funnel steps={state.funnel}/>
        <p className="mt-4 text-xs text-tertiary">Os pontos são os marcos de leitura do site (aba Medição). Em páginas que não rolam, a página informa o progresso com CaduSuperTag.progress().</p>
      </Card>
    </div>
    <NewLinkDrawer open={creating} data={data} site={site} onClose={() => setCreating(false)}
      onCreated={async link => {setCreating(false); await load(); await copy(link.url);}}/>
  </div>;
}

function NewLinkDrawer({open, data, site, onClose, onCreated}) {
  const empty = {page_url: '', company: '', contact_name: '', contact_email: '', note: ''};
  const [form, setForm] = useState(empty);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {if (open) {setForm(empty); setError('');}}, [open]);
  const set = changes => setForm(current => ({...current, ...changes}));
  const submit = async event => {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const result = await json(`${API}/sites/${site.id}/links`, {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': data.csrf}, body: JSON.stringify(form)});
      await onCreated(result.link);
    } catch (failure) {setError(failure.message);} finally {setBusy(false);}
  };
  return <ReportsDrawer open={open} onOpenChange={value => {if (!value) onClose();}} title="Novo link de envio" context={site.allowed_host}
    description="Um link para um contato. Ao criar, o link é copiado para você enviar.">
    <form className="untitled-scope flex flex-col gap-5" onSubmit={submit}>
      {error && <Alert>{error}</Alert>}
      <ReportsFieldInput label="Página" required value={form.page_url} onChange={event => set({page_url: event.target.value})}
        placeholder={`https://${site.allowed_host}/`} hint={`Qualquer página de ${site.allowed_host} ou de um subdomínio.`}/>
      <ReportsFieldInput label="Empresa" required maxLength={160} value={form.company} onChange={event => set({company: event.target.value})}/>
      <div className="grid gap-4 sm:grid-cols-2">
        <ReportsFieldInput label="Contato" maxLength={160} value={form.contact_name} onChange={event => set({contact_name: event.target.value})}/>
        <ReportsFieldInput label="E-mail do contato" type="email" maxLength={254} value={form.contact_email} onChange={event => set({contact_email: event.target.value})}/>
      </div>
      <ReportsFieldInput label="Observação" maxLength={300} value={form.note} onChange={event => set({note: event.target.value})} hint="Ex.: enviado depois da reunião de 18/12."/>
      <p className="text-sm text-tertiary">Nome e e-mail ficam guardados cifrados. Quem só visualiza o site vê o contato abreviado.</p>
      <DrawerActions onCancel={onClose} busy={busy} label="Criar e copiar link" disabled={!form.page_url.trim() || !form.company.trim()}/>
    </form>
  </ReportsDrawer>;
}
