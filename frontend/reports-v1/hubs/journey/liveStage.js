// Where things are on the 3D funnel: lengths, heights and paths. Pure functions, so they can be tested without WebGL.
import {LAST} from './liveFunnel.js';

export const STAGE_LENGTH = 8;
export const TAPER = 4;                  // between two stages, where the funnel narrows
export const WIDEST = 16;
export const LEAST = [WIDEST, 7, 4.5, 3];  // width of each stage with nobody in it: the board is a funnel whatever the numbers
export const FLOOR = .5;
export const LANE_END = WIDEST / 2 + 4;  // where the side lanes end and people disappear
export const LANE_MAX = STAGE_LENGTH * .85, LANE_MIN = .5;
export const LENGTH = STAGE_LENGTH * (LAST + 1) + TAPER * LAST;
export const ENTRANCE = -LENGTH / 2 - 2.5;
const EDGE = .35;                        // people keep this far from the border
const PITCH = STAGE_LENGTH + TAPER;

export const stageX = index => index * PITCH - LENGTH / 2 + STAGE_LENGTH / 2;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

/** Position along the funnel as a stage number: 1 is inside "Se interessaram", 1.5 is halfway to the next one. */
export function progressAt(x) {
  const along = clamp(x + LENGTH / 2, 0, LENGTH), index = Math.min(LAST, Math.floor(along / PITCH));
  return Math.min(LAST, index + clamp((along - index * PITCH - STAGE_LENGTH) / TAPER, 0, 1));
}
/** The stage someone at `x` has entered. */
export const stageAt = x => Math.floor(progressAt(x) + .001);

/** How much the floor is raised at `x`; a negative `rise` goes down to the last stage, which stays at the ground. */
export const levelAt = (x, rise) => (rise >= 0 ? progressAt(x) * rise : (progressAt(x) - LAST) * rise);

/** Half of the funnel's width at `x`. */
export function halfAt(x, widths) {
  const progress = progressAt(x), index = Math.floor(progress);
  return (widths[index] + ((widths[index + 1] ?? widths[index]) - widths[index]) * (progress - index)) / 2;
}

/** Height of the ground under someone: the funnel's floor, sloping down on the side lanes and before the entrance. */
export function groundAt(x, z, widths, rise) {
  const top = FLOOR + levelAt(x, rise), half = halfAt(x, widths);
  if (x < -LENGTH / 2) return top * clamp(1 - (-LENGTH / 2 - x) / 1.2, 0, 1);
  if (z <= half) return top;
  return top + (.12 - top) * clamp((z - half) / Math.max(.5, LANE_END - half - .5), 0, 1);
}

/** A place to stand inside a stage; `seed` keeps each person's place. */
export const spot = (index, width, seed) => ({x: stageX(index) + (seed - .5) * (STAGE_LENGTH - 1.6), z: (((seed * 757.233) % 1) - .5) * Math.max(.4, width - 1.4)});

/** Keeps someone who is walking on the funnel inside its borders. */
export const inside = (x, z, widths) => { const half = Math.max(.1, halfAt(x, widths) - EDGE); return clamp(z, -half, half); };
