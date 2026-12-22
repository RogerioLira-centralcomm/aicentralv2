// What /journey/overview answers, for the tests of Comportamento do site.
const share = (key, label, sessions, converted, total, more) => ({key, label, sessions, share: Math.round(sessions * 1000 / total) / 10, converted_sessions: converted,
  conversion_rate: sessions < 10 ? null : Math.round(converted * 1000 / sessions) / 10, ...more});
const origin = (key, label, sessions, converted) => ({...share(key, label, sessions, converted, 15000), origin: key, sessions_change: 5});
const entry = (path, entries, lost, converted) => ({path, entries, share: entries / 150, lost, lost_rate: entries < 10 ? null : lost * 100 / entries, converted_sessions: converted, conversion_rate: entries < 10 ? null : converted * 100 / entries});
const days = (from, count, base) => Array.from({length: count}, (_, index) => ({date: new Date(Date.UTC(2026, 10, from + index)).toISOString().slice(0, 10), sessions: base + (index * 37) % 200}));

exports.behaviour = (site, changes = {}) => ({
  site_id: site, window: {since: '2026-11-23', until: '2026-12-23', days: 30}, previous_window: {since: '2026-10-24', until: '2026-11-23', days: 30},
  totals: {visitors: 13600, sessions: 15000, views: 20250, conversions: 1707, returning_sessions: 2400, conversion_rate: 11.4, returning_rate: 16, views_per_session: 1.4},
  changes: {visitors: -22.8, sessions: -20.9, views: -17.4, conversions: 17.9, returning_sessions: -1.7},
  daily: days(23, 30, 400), previous_daily: days(-7, 30, 500),
  origins: [origin('meta_ads', 'Meta Ads', 8700, 471), origin('google_ads', 'Google Ads', 4900, 1103), origin('direct', 'Direto', 830, 27), origin('organic', 'Orgânico', 340, 60), origin('unknown', 'Origem desconhecida', 200, 10), origin('social', 'Redes sociais', 30, 5)],
  devices: [share('mobile', 'Celular', 13000, 1400, 15000), share('desktop', 'Computador', 1992, 300, 15000), share('tablet', 'Tablet', 8, 1, 15000)],
  depth: [share(1, '1 página', 13000, 1100, 15000), share(2, '2 páginas', 1300, 377, 15000), share(3, '3 páginas', 400, 110, 15000), share(4, '4 ou mais', 300, 100, 15000)],
  visitors: [share(false, 'Primeira em 30 dias', 12600, 1387, 15000), share(true, 'Voltaram em 30 dias', 2400, 320, 15000)],
  entries: [entry('/cbm', 10200, 8400, 1078), entry('/cbb', 3200, 2300, 469), entry('/', 600, 420, 35), entry('/uma/pagina-com-um-endereco-bem-comprido-para-caber', 8, 5, 1)],
  hours: Array.from({length: 168}, (_, index) => ({weekday: Math.floor(index / 24) + 1, hour: index % 24, sessions: index === 24 + 20 ? 46 : (index * 7) % 40})),
  quality: {min_sessions: 30, rate_min_base: 10}, ...changes,
});
