import React, {useState} from 'react';
import {ReportsConfirmDialog} from '../../ReportsConfirmDialog.jsx';
import {json} from '../../reportsCommon.jsx';
import {friendlyDateTime} from '../../friendlyDates.js';
import {useReportsContext} from '../../shell/context.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {customerParam} from '../../shell/customerScope.js';
import {DataTable, ErrorState, Later, LoadingState, Section} from '../../shell/primitives.jsx';
import {ConversionPanel} from './ConversionPanel.jsx';
import {PlatformConversions} from './SiteConversions.jsx';
import {RemarketingTag} from './RemarketingTag.jsx';

const CONFIRMATION = {rule: 'Página de obrigado ou regra', conversion: 'Conversão registrada pelo site', valid_submit: 'Formulário válido'};
const STEP = {page_view: 'Página', form_submit: 'Formulário', conversion: 'Conversão'};

/** Conversions panel (by origin, campaign and type, like an ads manager) followed by who sent each form. */
export function Conversions() {
  const {period, scope} = useReportsContext();
  const range = {start_date: period.start, end_date: period.end, site_id: scope.site || undefined, customer_id: customerParam()};
  const [state, retry] = useApi(apiUrl('/journey/conversion-panel', range), {keep: true});
  return <div className="rs-stack">
    <ConversionPanel state={state} retry={retry} start={period.start} end={period.end}/>
    {/* Below the panel: they are read when the panel is on screen and the person is about to reach them. */}
    {(state.body || state.error) && <>
      {scope.site && <Later rows={6}><PlatformConversions site={scope.site} start={period.start} end={period.end}/></Later>}
      <Later rows={8}><LeadsSection range={range}/></Later>
    </>}
  </div>;
}

const origin = lead => lead.utm_source ? `${lead.utm_source}${lead.utm_medium ? ` / ${lead.utm_medium}` : ''}` : lead.referrer_host || 'Direto';

/** Who converted: the contact each valid form sent, its session origin and the pages visited before. */
function LeadsSection({range}) {
  const [state, retry] = useApi(apiUrl('/supertag/leads', range));
  const [revealed, setRevealed] = useState({});
  const [journeyFor, setJourneyFor] = useState('');
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (state.error) return <Section title="Quem converteu"><ErrorState message={state.error} onRetry={retry}/></Section>;
  if (state.loading && !state.body) return <Section title="Quem converteu"><LoadingState rows={3}/></Section>;
  const body = state.body;
  if (!body) return null;
  const description = 'Contatos de formulários válidos e de identify(). Confirmado quando a conversão da mesma sessão chega em até 30 minutos.';
  if (!body.ready) return <Section title="Quem converteu" description={description}><p className="rs-muted">A tabela de contatos ainda não foi criada neste ambiente (migração pendente).</p></Section>;
  const reveal = async lead => {
    setError('');
    try {const contact = await json(apiUrl(`/supertag/leads/${lead.id}/contact`)); setRevealed(current => ({...current, [lead.id]: contact}));}
    catch (failure) {setError(failure.message);}
  };
  const remove = async () => {
    setBusy(true); setError('');
    try {
      await json(apiUrl(`/supertag/leads/${removing.id}`), {method: 'DELETE', headers: {'X-CSRF-Token': body.csrf || ''}});
      setRemoving(null); retry();
    } catch (failure) {setError(failure.message);} finally {setBusy(false);}
  };
  const selected = body.leads.find(item => item.id === journeyFor);
  return <Section title="Quem converteu" description={description}>
    {body.hidden_restricted > 0 && <p className="rs-muted">{body.hidden_restricted} {body.hidden_restricted === 1 ? 'envio de formulário de login, área administrativa ou portal ficou' : 'envios de formulários de login, área administrativa ou portal ficaram'} de fora: não são contatos. Envios assim também não são mais guardados.</p>}
    {error && <div className="rs-error" role="alert"><div><strong>Não foi possível concluir</strong><p>{error}</p></div></div>}
    <DataTable label="Quem converteu" rows={body.leads} rowKey={row => row.id} initialSort={{key: 'submitted_at', dir: 'desc'}}
      empty={<p className="rs-muted">Nenhum contato neste período. Formulários válidos enviam nome, e-mail e telefone automaticamente; campos extras são escolhidos nas Configurações da Super Tag.</p>}
      columns={[
        {key: 'submitted_at', label: 'Data e hora', render: row => friendlyDateTime(row.submitted_at)},
        {key: 'name', label: 'Nome', render: row => (revealed[row.id]?.name ?? row.name) || <span className="rs-muted">—</span>},
        {key: 'contact', label: 'Contato', sortable: false, render: row => {
          const full = revealed[row.id];
          const email = full ? full.email : row.email, phone = full ? full.phone : row.phone;
          return <span className="flex flex-col gap-0.5">
            {email && <span>{email}</span>}{phone && <span>{phone}</span>}{!email && !phone && <span className="rs-muted">—</span>}
            {body.can_reveal && !full && (row.email || row.phone) && <button type="button" className="text-left text-xs font-semibold text-brand-secondary" onClick={() => reveal(row)}>Revelar</button>}
          </span>;
        }},
        {key: 'fields', label: 'Campos extras', sortable: false, render: row => {
          const fields = revealed[row.id]?.fields || row.fields || {};
          const entries = Object.entries(fields);
          return entries.length ? <span className="flex flex-col gap-0.5 text-xs">{entries.map(([key, value]) => <span key={key}><strong>{key}:</strong> {value}</span>)}</span> : <span className="rs-muted">—</span>;
        }},
        {key: 'page_path', label: 'Página do formulário', render: row => <span className="rs-path" title={`${row.host}${row.page_path}`}>{row.source === 'identify' ? `${row.page_path} · identify` : row.page_path}</span>},
        {key: 'status', label: 'Status', render: row => row.status === 'confirmed'
          ? <span title={CONFIRMATION[row.confirmation] || ''}>Confirmado</span> : <span className="rs-muted" title="Sem conversão da mesma sessão em até 30 min">Pendente</span>},
        {key: 'origin', label: 'Origem da sessão', sort: origin, render: row => <span className="flex flex-col gap-0.5"><span>{origin(row)}</span>{row.remarketing && <RemarketingTag/>}</span>},
        {key: 'campaign', label: 'Campanha', render: row => row.campaign || <span className="rs-muted">—</span>},
        {key: 'actions', label: '', sortable: false, render: row => <span className="flex gap-3 whitespace-nowrap">
          <button type="button" className="text-xs font-semibold text-brand-secondary" aria-expanded={journeyFor === row.id} onClick={() => setJourneyFor(current => current === row.id ? '' : row.id)}>{journeyFor === row.id ? 'Ocultar jornada' : 'Ver jornada'}</button>
          {body.can_reveal && <button type="button" className="text-xs font-semibold text-error-primary" onClick={() => setRemoving(row)}>Apagar</button>}
        </span>},
      ]}/>
    {selected && <div className="rs-card mt-3 p-4" aria-live="polite">
      <p className="text-sm font-semibold text-primary">Jornada da sessão · {selected.host}</p>
      {selected.journey.length ? <ol className="mt-2 flex flex-col gap-1 text-sm">{selected.journey.map((step, index) => <li key={index} className="flex gap-3">
        <span className="w-28 shrink-0 text-xs text-tertiary">{friendlyDateTime(step.at)}</span>
        <span className="w-24 shrink-0 text-xs font-semibold">{STEP[step.kind] || step.kind}</span>
        <span className="rs-path">{step.path}{step.kind === 'conversion' && step.name ? ` · ${step.name}` : ''}</span>
      </li>)}</ol> : <p className="rs-muted mt-2">Os eventos desta sessão já expiraram ou ainda não chegaram.</p>}
    </div>}
    <ReportsConfirmDialog open={Boolean(removing)} title="Apagar contato" description="O contato e os campos deste envio são apagados de vez. A conversão continua contada." confirmLabel="Apagar contato" busy={busy}
      onCancel={() => setRemoving(null)} onConfirm={remove}/>
  </Section>;
}
