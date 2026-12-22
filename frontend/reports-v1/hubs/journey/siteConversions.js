// What the conversion charts draw, from the days of /flow/sites/<id>/base. Pure: no React.

const WEEKLY_FROM = 45;   // longer periods are drawn by week: 90 thin bars say less than 13
const add = (into, from) => {Object.entries(from || {}).forEach(([key, value]) => {into[key] = (into[key] || 0) + value;}); return into;};

/** [{start, end, types}] by day or, in long periods, by week. `origin` narrows to the visits one origin brought. */
export function conversionSteps(daily, origin = '') {
  const size = daily.length > WEEKLY_FROM ? 7 : 1;
  const steps = [];
  // Counted from the end, so the latest week is always a whole one.
  for (let end = daily.length; end > 0; end -= size) {
    const days = daily.slice(Math.max(0, end - size), end);
    steps.unshift({start: days[0].day, end: days.at(-1).day, types: days.reduce((sum, day) => add(sum, origin ? day.origins[origin] : day.types), {})});
  }
  return steps;
}

/** Origins that converted, biggest first, and the paid ones that brought visits and no conversion. */
export function originsSplit(origins) {
  const paid = ['google', 'meta', 'linkedin', 'tiktok', 'campaign'];
  return {converted: origins.filter(item => item.converted > 0).sort((a, b) => b.converted - a.converted),
    silent: origins.filter(item => !item.converted && item.sessions && paid.includes(item.platform)).sort((a, b) => b.sessions - a.sessions)};
}

/** Every day from `start` to `end`: a day without conversions is a zero on the chart, not a missing bar. */
export function fillDays(daily, start, end) {
  if (!start || !end) return daily;
  const byDay = new Map(daily.map(item => [item.day, item])), out = [];
  for (let at = Date.parse(`${start}T00:00:00Z`); at <= Date.parse(`${end}T00:00:00Z`); at += 86400000) {
    const day = new Date(at).toISOString().slice(0, 10);
    out.push(byDay.get(day) || {day, conversions: 0, main: {}});
  }
  return out;
}
