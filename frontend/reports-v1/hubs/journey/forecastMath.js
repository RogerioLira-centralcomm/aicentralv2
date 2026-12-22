/** The simulator's arithmetic, the same as reports_forecast_model.py: tests/fixtures/forecast_simulation.json keeps both in step. */
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export function simulate(origins, gap, {media = {}, closed = 0, effects = []} = {}) {
  let visits = 0, conversions = 0;
  const byOrigin = {};
  const boost = effects.reduce((total, effect) => total * (1 + effect / 100), 1);
  for (const [key, base] of Object.entries(origins)) {
    const factor = Math.max(0, media[key] ?? 1), count = base.visits * factor;
    const converted = (base.conversions * factor + count * (gap[key]?.gain_per_visit || 0) * clamp(closed, 0, 1)) * boost;
    visits += count; conversions += converted;
    byOrigin[key] = {visits: count, conversions: converted};
  }
  return {visits, conversions, byOrigin};
}

export function conversionScore(rate, scale) {
  for (let at = 1; at < scale.length; at += 1) {
    const [left, low] = scale[at - 1], [right, high] = scale[at];
    if (rate <= right) return Math.round(low + (high - low) * (rate - left) / (right - left));
  }
  return 100;
}

export function mobileScore(gap, closed = 0, media = {}) {
  let weight = 0, sum = 0;
  for (const [key, item] of Object.entries(gap)) {
    const visits = item.mobile_visits * Math.max(0, media[key] ?? 1);
    const ratio = item.mobile_rate / item.desktop_rate;
    weight += visits; sum += Math.min(1, ratio + Math.max(0, 1 - ratio) * clamp(closed, 0, 1)) * visits;
  }
  return weight ? Math.round(sum / weight * 100) : null;
}

export function originsScore(conversions) {
  const values = Object.values(conversions), total = values.reduce((sum, value) => sum + value, 0);
  if (!total) return null;
  const effective = 1 / values.reduce((sum, value) => sum + (value / total) ** 2, 0);
  return Math.round(Math.min(100, (effective - 1) / 3 * 100));
}

/** The five scores of a scenario. Speed and navigation do not move: nothing measured says how a change would move them. */
export function simulatedRadar(result, base, scenario, {media = {}, closed = 0} = {}) {
  const now = Object.fromEntries(result.radar.map(axis => [axis.key, axis.score]));
  const rate = side => side.visits ? side.conversions / side.visits : 0;
  const change = rate(base) ? rate(scenario) / rate(base) : 1;
  const conversions = Object.fromEntries(result.origins.map(row => {
    const before = base.byOrigin[row.key]?.conversions;
    return [row.key, before ? row.conversions * scenario.byOrigin[row.key].conversions / before : row.conversions];
  }));
  return {...now, conversion: conversionScore((result.now.rate || 0) * change, result.scale), mobile: mobileScore(result.gap, closed, media) ?? now.mobile, origins: originsScore(conversions)};
}

/** What a ChatGPT Ads budget buys, by the person's own cost per click. Conversions use a rate the person picks, never the free visits' one. */
export function adsEstimate({daily, cpc, rate, days = 30}) {
  if (!(daily > 0) || !(cpc > 0)) return null;
  const cost = daily * days, clicks = cost / cpc, conversions = clicks * (rate || 0) / 100;
  return {cost, clicks, conversions, costPerConversion: conversions > 0 ? cost / conversions : null};
}

/** A polygon's points; axes without a score are left out, never drawn as zero. */
export function polygon(scores, order, radius, center) {
  return order.map((key, at) => [key, at]).filter(([key]) => scores[key] != null).map(([key, at]) => {
    const angle = -Math.PI / 2 + at * 2 * Math.PI / order.length, reach = radius * scores[key] / 100;
    return [center + reach * Math.cos(angle), center + reach * Math.sin(angle)];
  });
}
