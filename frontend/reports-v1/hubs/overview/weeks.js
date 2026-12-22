// The last whole week (Monday to Sunday) against the ones before it. Pure functions: no React, so they run in node tests.
export const WEEKS = ['week1', 'week2', 'week3', 'week4', 'week5'];   // week1 is the latest; the API also sends week6, only to judge week5

/**
 * Whole weeks before the last one that are fair to compare with. A week counts only when the one before it also had data:
 * the week a site or an account started (or the oldest one still kept) is partial and would make any growth look bigger.
 */
export const comparable = (weeks, field) => WEEKS.slice(1).filter((key, index) => {
  const older = `week${index + 3}`;
  return Number(weeks?.[key]?.[field] || 0) > 0 && Number(weeks?.[older]?.[field] || 0) > 0;
});

/** Average of the given weeks, field by field; null without weeks, and null in a field some week does not have. */
export function average(weeks, keys) {
  if (!keys.length) return null;
  return Object.fromEntries(Object.keys(weeks[keys[0]]).map(field => {
    const values = keys.map(key => weeks[key][field]);
    return [field, values.some(value => value == null) ? null : values.reduce((sum, value) => sum + Number(value), 0) / keys.length];
  }));
}
