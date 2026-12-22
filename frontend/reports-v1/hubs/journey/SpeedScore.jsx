import React from 'react';
import './speed-score.css';

const GRADES = {good: 'Bom', improve: 'Pode melhorar', poor: 'Ruim'};
const DEVICES = {mobile: 'celular', desktop: 'computador'};
const decimal = (value, digits = 1) => Number(value).toLocaleString('pt-BR', {minimumFractionDigits: digits === 1 ? 1 : 0, maximumFractionDigits: digits});
const SHOWN = {lcp: value => `LCP ${decimal(value / 1000)} s`, inp: value => `INP ${decimal(value, 0)} ms`, cls: value => `CLS ${decimal(value, 2)}`};

/** The 0 to 10 speed score, coloured by Google's band. */
export function SpeedScore({data, title}) {
  if (data?.score == null) return null;
  return <b className={`rs-speed-score is-${data.grade}`} title={title}><span className="reports-sr-only">Nota de velocidade {GRADES[data.grade]}: </span>{decimal(data.score)}</b>;
}

const rated = speed => Object.keys(DEVICES).filter(device => speed?.[device]?.score != null)
  .sort((a, b) => speed[a].score - speed[b].score);

/** The number a list sorts by: the worst device. A page without a score goes after every scored one. */
export const speedSort = row => {
  const [worst] = rated(row.speed);
  return worst ? row.speed[worst].score : 11;
};

/** What to say of a page's speed: its worst device, that device's grade (null without enough measurements) and the figures. */
export function speedSummary(speed) {
  const devices = rated(speed), [worst] = devices;
  const samples = Object.values(speed || {}).reduce((sum, item) => sum + item.samples, 0);
  if (!worst) return {worst: null, grade: null, samples, title: samples ? 'São necessárias ao menos 10 medições num mesmo aparelho para dar nota.' : 'Nenhuma medição de velocidade no período.'};
  const title = devices.map(device => {
    const data = speed[device];
    return `No ${DEVICES[device]}: ${decimal(data.score)} de 10 (${GRADES[data.grade]}) · ${data.graded.map(key => SHOWN[key](data[key])).join(' · ')} · ${decimal(data.samples, 0)} medições`;
  }).join('\n');
  return {worst, grade: speed[worst].grade, samples, title};
}

/** The worst device of a page, with the figures of both in the tooltip. */
export function PageSpeed({speed}) {
  const {worst, samples, title} = speedSummary(speed);
  if (!worst) return <span className="rs-muted" title={title}>{samples ? 'Poucos dados' : '—'}</span>;
  return <span className="rs-speed" title={title}><SpeedScore data={speed[worst]}/> <small>{DEVICES[worst]}</small></span>;
}
