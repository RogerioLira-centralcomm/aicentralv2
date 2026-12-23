// The last whole week (Monday to Sunday) against the ones before it. Pure functions: no React, so they run in node tests.
import {addDays, toIsoDay} from '../../friendlyDates.js';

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

/**
 * The period in weeks, Monday to Sunday: [{start, end, count, partial}] in order, summing `field` of the daily rows. The
 * first and the last week are cut at the period, and `partial` says so: a week with two days is not a drop.
 */
export function weeksWithin(start, end, rows, field) {
  const values = new Map((rows || []).map(row => [toIsoDay(row.date), Number(row[field] || 0)]));
  const out = [];
  for (let day = start; day <= end; day = addDays(day, 1)) {
    const monday = new Date(`${day}T00:00:00Z`).getUTCDay() === 1;
    if (monday || !out.length) out.push({start: day, end: day, count: 0, days: 0});
    const week = out.at(-1);
    week.end = day; week.days += 1; week.count += values.get(day) || 0;
  }
  return out.map(({days, ...week}) => ({...week, partial: days < 7}));
}
