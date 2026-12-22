import React from 'react';
import {Button, Dialog, DialogTrigger, Popover} from 'react-aria-components';
import {ChevronDown} from '@untitledui/icons';
import {reportUrl} from '../../reportsCommon.jsx';
import {AppLink} from '../../shell/primitives.jsx';
import {customerParam} from '../../shell/customerScope.js';
import {apiUrl, useApi} from '../../shell/useApi.js';
import {SourceHealth, healthItems} from '../shared.jsx';

/** One line for all the sources: the worst state wins, and a reading that failed never counts as healthy. */
export function healthSummary(items, failed) {
  const count = tone => items.filter(item => item.tone === tone).length;
  const late = count('error'), waiting = count('warning');
  if (late) return {tone: 'error', text: `${late} ${late === 1 ? 'fonte atrasada' : 'fontes atrasadas'}`};
  if (failed) return {tone: 'gray', text: 'Saúde dos dados indisponível'};
  if (waiting) return {tone: 'warning', text: `${waiting} ${waiting === 1 ? 'fonte aguardando' : 'fontes aguardando'} dados`};
  if (!items.length) return {tone: 'gray', text: 'Nenhuma fonte conectada'};
  if (!count('success')) return {tone: 'gray', text: 'Coleta pausada'};
  return {tone: 'success', text: 'Dados em dia'};
}

/** Data freshness next to the page title: a small label that opens the list of sources. */
export function DataHealth() {
  const customer_id = customerParam();
  const [sites] = useApi(apiUrl('/supertag/sites', {customer_id}));
  const [sources] = useApi(apiUrl('/ingest-keys', {customer_id}));
  if ((sites.loading && !sites.body) || (sources.loading && !sources.body)) return null;
  const list = {sources: sources.body?.keys, sites: sites.body?.sites};
  const failed = Boolean(sites.error || sources.error);
  const {tone, text} = healthSummary(healthItems(list), failed);
  return <DialogTrigger>
    <Button className="ov-datahealth" aria-label={`Saúde dos dados: ${text}. Ver fontes`}>
      <span className={`rs-dot is-${tone}`} aria-hidden="true"/><span>{text}</span><ChevronDown size={14} aria-hidden="true"/>
    </Button>
    <Popover placement="bottom start" className="ov-datahealth__popover">
      <Dialog className="ov-datahealth__dialog" aria-label="Saúde dos dados">
        <strong>Saúde dos dados</strong>
        {failed && <p className="rs-muted">Parte das fontes não pôde ser lida agora.</p>}
        <SourceHealth {...list}/>
        <AppLink className="rs-link" href={reportUrl('data-sources')}>Fontes de dados</AppLink>
      </Dialog>
    </Popover>
  </DialogTrigger>;
}
