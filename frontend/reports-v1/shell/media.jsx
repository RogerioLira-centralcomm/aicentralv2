import React, {useEffect, useRef} from 'react';
import {Empty} from '../reportsCommon.jsx';
import {ENTER_MS, calm, useMotion} from './motion.jsx';
import {useReportsContext} from './context.js';

// Media formatting and the ApexCharts wrapper shared by the overview, the Mídia hub and the campaign detail.
export const money = (micros, currency) => micros == null || !currency ? '—' : new Intl.NumberFormat('pt-BR', {style: 'currency', currency}).format(micros / 1_000_000);
export const amount = (value, currency) => value == null || !currency ? '—' : new Intl.NumberFormat('pt-BR', {style: 'currency', currency}).format(Number(value));
export const platformName = value => ({manual:'Manual',google_ads: 'Google Ads', meta_ads: 'Meta Ads', microsoft_ads: 'Microsoft Ads', other: 'Outra'})[value||'manual'] || String(value).replaceAll('_', ' ');

/** "Poucos dados: 4 de 30 sessões", over what is drawn from the visits of a site that is still starting. */
export function FewData({sample}) {
  return sample ? <p className="rs-few" title="Com poucas sessões, uma única visita muda bastante o desenho e os percentuais.">Poucos dados: {sample.sessions} de {sample.needed} sessões</p> : null;
}

/**
 * One series (`values`) or several (`series: [{name, data}]`), e.g. the period and the comparison period.
 * Optional: `dash` per series ([0, 4] draws the comparison dashed), `colors`, `format` for tooltip values and `legend={false}` when the page draws its own key.
 * `live`: new readings move the same drawing to the new values, and the last point pulses, instead of drawing it again.
 * `few={false}`: not about the visits of the site, so its lack of data does not matter here.
 */
export function Chart({type = 'bar', labels, values, series, height = 260, horizontal = false, stacked = false, dash, colors, format, legend = true, live = false, few = true}) {
  const {sample} = useReportsContext();
  const host = useRef(null), made = useRef(null), born = useRef({take: null, at: 0});
  const {enter, take} = useMotion();
  const content = JSON.stringify([labels, values, series]);
  const points = (series?.[0]?.data || values || []).length;
  const formatter = useRef(format);
  formatter.current = format;
  useEffect(() => {
    const data = series || [{name: 'Total', data: values || []}];
    if (!host.current || !window.ApexCharts || !data[0]?.data?.length) return undefined;
    // Set here and not only in `responsive`: ApexCharts drops that override when it redraws on a resize, and the dates overlap.
    const ticks = window.innerWidth <= 640 ? 3 : 6;
    // The lines rise from zero once (shell.css). Drawing again meanwhile, when a comparison arrives, goes on from the same moment.
    if (enter && born.current.take !== take) born.current = {take, at: performance.now()};
    const left = enter ? born.current.at + ENTER_MS - performance.now() : 0;
    host.current.classList.toggle('is-rising', left > 0);
    host.current.style.setProperty('--rs-rise-from', `${Math.min(0, left - ENTER_MS)}ms`);
    const settle = left > 0 ? setTimeout(() => host.current?.classList.remove('is-rising'), left) : 0;
    const moves = live && !calm();
    const chart = new window.ApexCharts(host.current, {
    chart: {type, height, stacked, toolbar: {show: false}, animations: moves ? {enabled: true, speed: 1, animateGradually: {enabled: false}, dynamicAnimation: {enabled: true, speed: 1200}} : {enabled: false}, fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, Segoe UI, Arial, sans-serif'},
      series: data,
      colors: colors || ['#175cd3', '#98a2b3', '#53b1fd'],
      dataLabels: {enabled: false},
      grid: {borderColor: '#eaecf0', strokeDashArray: 0},
      stroke: {curve: 'smooth', width: type === 'bar' ? 0 : 2, dashArray: dash || 0},
      // A dashed comparison series stays a plain line, without the area fill of the main one.
      // ApexCharts strokes a 'line' chart with its fill: the faint area gradient would make the line invisible.
      fill: type === 'bar' || type === 'line' ? {type: 'solid', opacity: 1} : {type: 'gradient', opacity: dash ? dash.map(item => item ? 0 : 1) : 1, gradient: {shadeIntensity: 0, opacityFrom: dash ? dash.map(item => item ? 0 : 0.1) : 0.1, opacityTo: 0, stops: [0, 90, 100]}},
      markers: {size: 0, hover: {size: 4}, ...(live ? {discrete: [{seriesIndex: 0, dataPointIndex: points - 1, size: 4, fillColor: (colors || ['#175cd3'])[0], strokeColor: '#fff'}]} : {})},
      plotOptions: {bar: {horizontal, borderRadius: 5, columnWidth: '44%'}},
      xaxis: {categories: labels, tickPlacement: 'on', tickAmount: Math.min(ticks, Math.max(1, (labels?.length || 1) - 1)), labels: {rotate: 0, hideOverlappingLabels: true, style: {colors: '#667085', fontSize: '12px'}}, axisBorder: {show: false}, axisTicks: {show: false}},
      yaxis: {labels: {style: {colors: '#667085', fontSize: '12px'}, formatter: value => new Intl.NumberFormat('pt-BR', {notation: 'compact', maximumFractionDigits: 1}).format(value)}, forceNiceScale: true, min: 0},
      tooltip: {theme: 'light', ...(formatter.current ? {y: {formatter: value => value == null ? '—' : formatter.current(value)}} : {})},
      responsive: [{breakpoint: 640, options: {xaxis: {tickAmount: Math.min(3, Math.max(1, (labels?.length || 1) - 1))}}}],
      legend: {show: legend && data.length > 1, position: 'top', horizontalAlign: 'right', fontSize: '12px', labels: {colors: '#475467'}},
    });
    chart.render();
    made.current = {chart, content};
    return () => {clearTimeout(settle); made.current = null; chart.destroy();};
  }, [type, height, horizontal, stacked, legend, live, take, live ? points : content, JSON.stringify(dash), JSON.stringify(colors)]);
  useEffect(() => {
    if (!live || !made.current || made.current.content === content) return;
    made.current.content = content;
    // The update makes the lines again, and their entrance with them: it goes on from this moment.
    host.current.style.setProperty('--rs-rise-from', `${Math.round(born.current.at - performance.now())}ms`);
    made.current.chart.updateOptions({series: series || [{name: 'Total', data: values || []}], xaxis: {categories: labels}}, false, !calm());
  }, [live, content]);
  return (series?.[0]?.data?.length || values?.length) ? <>{few && <FewData sample={sample}/>}<div ref={host} className={`reports-chart${live ? ' is-live' : ''}`} /></> : <Empty message="O gráfico aparece quando houver dados para esta seleção." />;
}
