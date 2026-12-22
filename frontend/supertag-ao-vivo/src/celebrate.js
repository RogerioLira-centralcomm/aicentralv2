// The moments worth stopping for: a result (Conversão or Sinal) reached on the site. Pure functions: no Vue, no clock.

/** Every result of the visits, oldest first: {at, node, session}. */
export function resultsOf(visits) {
  const list = [];
  for (const session of visits)
    for (const { node, at } of session.outcomes) list.push({ at, node, session });
  return list.sort((a, b) => a.at - b.at);
}

/** The results the screen's clock went over between two ticks. A jump longer than `limit` seconds (a tab that slept, the
 * slider moved, another period opened) is not something that just happened, so it celebrates nothing. */
export function crossed(results, before, now, limit) {
  if (now <= before || now - before > limit) return [];
  return results.filter((item) => item.at > before && item.at <= now);
}

/** The newest conversion up to second `t`; with none yet, the newest signal. */
export function latestResult(results, t) {
  let signal = null;
  for (let i = results.length - 1; i >= 0; i -= 1) {
    if (results[i].at > t) continue;
    if (results[i].node.type === "Conversão") return results[i];
    signal ??= results[i];
  }
  return signal;
}
