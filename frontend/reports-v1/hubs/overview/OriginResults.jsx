import React from 'react';
import {TrendAside} from '../../shell/TrendGrid.jsx';
import {Count} from '../../shell/motion.jsx';
import {useReportsContext} from '../../shell/context.js';
import {FewData} from '../../shell/media.jsx';
import {number} from '../shared.jsx';

const LIMIT = 4;
const percent = value => `${value.toLocaleString('pt-BR', {maximumFractionDigits: value < 10 ? 1 : 0})}%`;

/** The origins worth a row of their own; what is left of the totals goes to one last row, so the shares add up to 100%.
 * That row has no rate: it also holds conversions of visits that began before the period, which are not among its visits. */
export function originRows({origins, sessions, conversions}) {
  const top = origins.slice(0, LIMIT);
  const rest = {key: 'rest', label: 'Outras origens', sessions: sessions - top.reduce((sum, item) => sum + item.sessions, 0),
    conversions: conversions - top.reduce((sum, item) => sum + item.conversions, 0)};
  return rest.sessions > 0 || rest.conversions > 0 ? [...top, {...rest, sessions: Math.max(0, rest.sessions), conversions: Math.max(0, rest.conversions)}] : top;
}

/**
 * Where the visits come from against where the conversions come from. Both bars are shares of their own total, on one
 * scale: a green bar longer than the blue one is an origin that converts above the site's average.
 */
export function OriginResults({site, action}) {
  const {sample} = useReportsContext();
  const rows = originRows(site);
  const share = (part, total) => total ? 100 * part / total : 0;
  const top = Math.max(1, ...rows.flatMap(row => [share(row.sessions, site.sessions), share(row.conversions, site.conversions)]));
  return <TrendAside title="Tráfego × conversão por origem" action={action}>
    <FewData sample={sample}/>
    <p className="ov-origins-key"><span><i/>% das visitas</span><span><i className="is-conversions"/>% das conversões</span></p>
    <ul className="ov-origins">{rows.map(row => <li key={row.key}>
      <span title={row.label}>{row.label}</span><small>{row.sessions && row.key !== 'rest' ? `${percent(share(row.conversions, row.sessions))} converte` : ''}</small>
      <div><i style={{width: `${Math.max(1, 100 * share(row.sessions, site.sessions) / top)}%`}}/><b><Count text={number(row.sessions)}/> <em><Count text={percent(share(row.sessions, site.sessions))}/></em></b></div>
      <div className="is-conversions"><i style={{width: `${Math.max(1, 100 * share(row.conversions, site.conversions) / top)}%`}}/><b><Count text={number(row.conversions)}/> <em><Count text={percent(share(row.conversions, site.conversions))}/></em></b></div>
    </li>)}</ul>
  </TrendAside>;
}
