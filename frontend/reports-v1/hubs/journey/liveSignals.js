// What the Ao vivo screen reads from the visits. Pure functions: no React, so they run in node tests.

/** One result of a visit. The step's position is not part of it: a long visit drops its oldest steps and would renumber. */
export const signalKey = (session, step) => `${session.session_id}:${step.signal}:${step.at}`;

/** How much the visit read, in one line. `duration` turns seconds into words. */
export function visitSummary(session, duration) {
  return [`${session.pages} ${session.pages === 1 ? 'página' : 'páginas'}`,
    session.engaged_seconds > 0 && duration(session.engaged_seconds),
    session.max_scroll && `rolou ${session.max_scroll}%`].filter(Boolean).join(' · ');
}

/**
 * What became of the visits that landed on the busiest page and already ended: saw another page (`inside`), left through
 * a link or a contact (`outside`: sign-up site, WhatsApp, another domain), or stopped there. People still online are
 * left out: they have not decided yet. Null with fewer than `least` ended visits or when nobody stopped.
 */
export function firstPageOutcome(people, pageKey, least = 5) {
  const landings = new Map();
  people.forEach(session => {
    const first = (session.steps || []).find(step => step.kind === 'page_view');
    if (!first || session.active) return;
    const key = pageKey(first.path);
    const entry = landings.get(key) || {path: first.path, total: 0, stopped: 0, inside: 0, outside: 0};
    entry.total += 1;
    if (session.pages > 1) entry.inside += 1;
    else if (session.steps.some(step => step.signal || step.kind === 'outbound_click')) entry.outside += 1;
    else entry.stopped += 1;
    landings.set(key, entry);
  });
  return [...landings.values()].filter(item => item.total >= least && item.stopped).sort((a, b) => b.stopped - a.stopped)[0] || null;
}
