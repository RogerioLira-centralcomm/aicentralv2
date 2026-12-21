// What the Ao vivo screen reads from the visits. Pure functions: no React, so they run in node tests.

/**
 * The results of a visit, each with its key. The step's position is not part of the key: a long visit drops its oldest
 * steps and would renumber. Two results of the same instant differ by the event's name, then by their order.
 */
export function signalSteps(session) {
  const seen = new Map();
  return session.steps.filter(step => step.signal).map(step => {
    const base = `${session.session_id}:${step.signal}:${step.event_name || ''}:${step.at}`;
    const order = seen.get(base) || 0;
    seen.set(base, order + 1);
    return {step, key: order ? `${base}:${order}` : base};
  });
}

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
    // Distinct pages: the same page loaded again (back from WhatsApp, a refresh) is not another page.
    if (session.steps.some(step => step.kind === 'page_view' && pageKey(step.path) !== key)) entry.inside += 1;
    else if (session.steps.some(step => step.signal || step.kind === 'outbound_click')) entry.outside += 1;
    else entry.stopped += 1;
    landings.set(key, entry);
  });
  return [...landings.values()].filter(item => item.total >= least && item.stopped).sort((a, b) => b.stopped - a.stopped)[0] || null;
}
