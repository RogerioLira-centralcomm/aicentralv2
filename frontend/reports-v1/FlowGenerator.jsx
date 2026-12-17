import React, {useState} from 'react';
import {Stars02} from '@untitledui/icons';
import {ReportsActionButton} from './ReportsActionButton.jsx';
import {ReportsDrawer} from './ReportsDrawer.jsx';
import {ReportsNativeSelect} from './ReportsNativeSelect.jsx';
import {flowEditorUrl, json} from './reportsCommon.jsx';
import {apiUrl} from './shell/useApi.js';
import {ALL_CUSTOMERS, NO_CUSTOMER, readCustomer} from './shell/customerScope.js';

/**
 * "Gerar fluxo a partir do tráfego": explains how the automatic flow works and, on request, reads the site's traffic,
 * shows the proposed drawing with its evidence and creates it as a draft to review. Nothing is published here.
 */
const GROUPS = [
  ['source', 'Origens', node => node.type === 'source'],
  ['entry', 'Entradas', node => node.isEntry],
  ['path', 'Caminhos', node => node.type === 'page' && !node.isEntry],
  ['goal', 'Objetivos e saídas', node => !['source', 'page'].includes(node.type)],
];

export function FlowGenerator({site, canCreate, save}) {
  const [open, setOpen] = useState(false);
  const [days, setDays] = useState(30);
  const [state, setState] = useState({loading: false, error: '', body: null});
  const [creating, setCreating] = useState(false);
  const load = async (period = days) => {
    setState({loading: true, error: '', body: null});
    try {setState({loading: false, error: '', body: await json(apiUrl(`/supertag/sites/${site.id}/flow-proposal`, {days: period}))});}
    catch (failure) {setState({loading: false, error: failure.message, body: null});}
  };
  const start = () => {setOpen(true); load();};
  const proposal = state.body?.proposal;
  const create = async () => {
    setCreating(true);
    try {
      // The draft belongs to the client being viewed, so it shows in that client's list of flows.
      const customer = readCustomer();
      const customerId = customer === ALL_CUSTOMERS || customer === NO_CUSTOMER ? null : customer;
      const result = await save('/flow/flows', {name: state.body.suggested_name, allowed_host: site.allowed_host, customer_id: customerId, config: proposal.config}, false);
      location.assign(flowEditorUrl(result.flow.id, {modo: 'editar'}));
    } catch (failure) {setState(current => ({...current, error: failure.message})); setCreating(false);}
  };
  return <>
    <section className="reports-flow-generator" aria-label="Fluxo automático">
      <span className="reports-flow-generator__icon" aria-hidden="true"><Stars02 size={20}/></span>
      <div>
        <h2>Gerar fluxo a partir do tráfego</h2>
        <ol>
          <li><strong>Lê a Super Tag</strong> de {site.allowed_host}: de onde as pessoas vêm, por onde entram e o caminho que fazem (sem robôs e sem acessos internos).</li>
          <li><strong>Encontra os objetivos</strong>: conversões, páginas de obrigado, formulários, WhatsApp e cliques para outros domínios de inscrição ou compra.</li>
          <li><strong>Monta o rascunho</strong> com origens, entradas, caminhos e objetivos, cada passo com os números que o justificam. Você revisa e publica.</li>
        </ol>
      </div>
      {canCreate ? <ReportsActionButton color="primary" iconLeading={Stars02} onClick={start}>Gerar fluxo</ReportsActionButton>
        : <small>Seu acesso permite acompanhar fluxos existentes.</small>}
    </section>
    <ReportsDrawer open={open} onOpenChange={setOpen} title="Fluxo gerado a partir do tráfego" description={`O que a Super Tag viu em ${site.allowed_host}. Nada é publicado: o fluxo abre como rascunho.`}
      footer={<div className="reports-flow-new__footer">
        <p>{proposal ? `${proposal.summary.sources} origens, ${proposal.summary.entries} entradas, ${proposal.summary.pages} páginas e ${proposal.summary.goals} objetivos.` : ' '}</p>
        <ReportsActionButton color="primary" disabled={!proposal || creating} onClick={create}>{creating ? 'Criando…' : 'Criar rascunho e revisar'}</ReportsActionButton>
      </div>}>
      <label className="reports-flow-generator__period">Período
        <ReportsNativeSelect aria-label="Período" value={days} onChange={event => {const value = Number(event.target.value); setDays(value); load(value);}}>
          {[7, 14, 30, 60, 90].map(value => <option key={value} value={value}>Últimos {value} dias</option>)}
        </ReportsNativeSelect>
      </label>
      {state.loading && <p className="rs-muted" role="status">Lendo o tráfego do site…</p>}
      {state.error && <div className="reports-error" role="alert">{state.error}</div>}
      {state.body && !proposal && <p className="rs-muted">{state.body.message}</p>}
      {proposal && <div className="reports-flow-generator__preview">
        <p><strong>{proposal.summary.sessions.toLocaleString('pt-BR')}</strong> sessões de pessoas em {proposal.summary.days} dias. Entram no desenho as origens e entradas com ao menos {proposal.summary.floor.toLocaleString('pt-BR')} sessões.</p>
        {proposal.warnings.map(text => <p key={text} className="reports-flow-generator__warning">{text}</p>)}
        {GROUPS.map(([key, label, test]) => {
          const items = proposal.config.nodes.filter(test);
          return items.length > 0 && <section key={key}>
            <h3>{label} <span>{items.length}</span></h3>
            <ul>{items.map(node => <li key={node.id}>
              <strong>{node.title}{node.status === 'planned' ? ' · planejado' : ''}</strong>
              <small>{node.evidence || node.description}</small>
            </li>)}</ul>
          </section>;
        })}
      </div>}
    </ReportsDrawer>
  </>;
}
