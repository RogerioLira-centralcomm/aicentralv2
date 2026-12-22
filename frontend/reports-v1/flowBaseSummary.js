// What the overview of the base flow says, read from the same cards the map draws. Pure: no React.

const sum = (cards, field) => cards.reduce((total, card) => total + Number(card[field] || 0), 0);
export const share = (part, total) => total ? 100 * part / total : 0;

const DEVICES = [['mobile', 'Celular'], ['tablet', 'Tablet'], ['desktop', 'Computador']];

/** Share of each device among the visits whose screen size is known; null when none is. */
export function deviceSplit(devices) {
  const known = DEVICES.reduce((total, [key]) => total + Number(devices?.[key] || 0), 0);
  return known ? DEVICES.map(([key, label]) => ({key, label, sessions: Number(devices[key] || 0), share: share(devices[key] || 0, known)})) : null;
}

/** `base` is the body of /flow/sites/<id>/base. Every visit is on one card of each column it reached. */
export function flowBaseSummary(base) {
  const column = key => base.nodes.filter(node => node.column === key);
  const {sessions, returning, converted} = base.totals;
  const first = column('p1');
  const sources = Object.fromEntries(column('source').map(card => [card.id, card]));
  const originsOf = card => (base.edges || []).filter(edge => edge.to === card.id && sources[edge.from]).sort((a, b) => b.sessions - a.sessions)
    .map(edge => ({platform: sources[edge.from].platform, title: sources[edge.from].title, sessions: edge.sessions, share: share(edge.sessions, card.sessions)}));
  return {
    sessions, returning, converted, rate: base.totals.rate,
    // `exits` of a 1st page are the visits that ended there: they saw one page only.
    onePage: sum(first, 'exits'),
    depth: [['p1', 'Abriram uma página'], ['p2', 'Foram à 2ª página'], ['p3', 'Foram à 3ª página']].map(([key, label]) => {
      const reached = sum(column(key), 'sessions');
      return {key, label, sessions: reached, share: share(reached, sessions)};
    }),
    // convertedShare: the origin's part of all conversions; rate: how many of its own visits converted.
    origins: column('source').map(card => ({...card, share: share(card.sessions, sessions), convertedShare: share(card.converted, converted), rate: share(card.converted, card.sessions)})),
    entries: first.map(card => ({...card, share: share(card.sessions, sessions), exitRate: share(card.exits, card.sessions), origins: originsOf(card), devices: deviceSplit(card.devices), rate: share(card.converted, card.sessions)})),
    signals: column('signal').map(card => ({id: card.id, title: card.title, sessions: card.sessions, share: share(card.sessions, sessions), top: card.by_origin?.[0] || null})),
  };
}
