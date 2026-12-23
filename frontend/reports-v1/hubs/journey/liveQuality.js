// How much the 3D scene asks of the computer. Pure, except for reading the name of the graphics card.

/** From the sharpest to the lightest: pixels per screen pixel and the shortest time between two drawings (ms). */
export const LEVELS = [{ratio: 2, gap: 0}, {ratio: 1.5, gap: 0}, {ratio: 1, gap: 0}, {ratio: 1, gap: 30, plain: true}, {ratio: .75, gap: 45, plain: true}, {ratio: .5, gap: 65, plain: true}, {ratio: .4, gap: 110, plain: true}];
export const LIGHT = 3;                  // "Economizar bateria" and small computers start here
const SOFT = 4;                          // no graphics card: the processor paints every pixel
const SLOW = 24;                         // a screen refresh longer than this (ms) is a late one
const FRAMES = 40, SPAN = 1500, FEWEST = 5;
const CAPPED = 45;                       // up to this interval (ms), a steady delay may be the screen itself: energy saver, 30 Hz
const CALM = 20000;                      // on time for this long: one try at a sharper picture

const SOFTWARE = /swiftshader|llvmpipe|softpipe|software|basic render/i;
let card = null;
/** True when no graphics card draws the page (remote desktop, disabled driver, old computer). Asked once. */
export function paintsBySoftware() {
  if (card == null) {
    card = '';
    try {
      const gl = document.createElement('canvas').getContext('webgl2'), info = gl?.getExtension('WEBGL_debug_renderer_info');
      card = String((gl && gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER)) || '');
      gl?.getExtension('WEBGL_lose_context')?.loseContext();
    } catch { /* the scene finds out by its own pace */ }
  }
  return SOFTWARE.test(card);
}

/** Where to start: what this tab already learned, else what the computer says about itself. */
export const firstLevel = ({software = false, cores = 8, memory = 8, sharp = 1, learned = null} = {}) => {
  const sharpest = sharp > 1.5 ? 0 : sharp > 1 ? 1 : 2;      // no more pixels than the screen has
  const guess = software ? SOFT : cores <= 2 || memory <= 2 ? LIGHT : cores <= 4 ? 2 : sharpest;
  return Math.max(sharpest, guess, Number.isInteger(learned) ? Math.min(learned, LEVELS.length - 1) : 0);
};

/**
 * Follows the time between refreshes and says when to change level. Half of the refreshes late: one level lighter, two
 * when they are very late. The share of late ones, not their average: a single long pause is not a slow computer, and a
 * computer where every refresh takes a second is noticed too. When two lighter levels in a row bring nothing, the interval
 * is the screen's own (energy saver, 30 Hz): the level goes back to what it was and that interval counts as on time.
 */
export class Pace {
  constructor(level, top = 0) { this.level = level; this.top = top; this.tried = false; this.calm = 0; this.slow = SLOW; this.before = null; this.clear(); }

  clear() { this.frames = 0; this.late = 0; this.very = 0; this.span = 0; }

  /** One refresh that took `ms`. Returns true when the level changed. */
  tick(ms) {
    this.frames += 1; this.span += ms; this.late += ms > this.slow; this.very += ms > SLOW * 4;
    if (this.frames < FRAMES && (this.span < SPAN || this.frames < FEWEST)) return false;
    const {frames, late, very, span} = this;
    this.clear();
    if (late * 2 >= frames) {
      this.calm = 0;
      const mean = span / frames;
      if (!this.before || mean < this.before.mean * .85) this.before = {level: this.level, mean, vain: 0};
      else if (mean <= CAPPED && (this.before.vain += 1) >= 2) {
        const changed = this.level !== this.before.level;
        this.level = this.before.level; this.slow = mean * 1.4; this.before = null;
        return changed;
      }
      const next = Math.min(LEVELS.length - 1, this.level + (very * 2 >= frames ? 2 : 1));
      if (next === this.level) return false;
      this.level = next;
      return true;
    }
    this.before = null;
    this.calm += span;
    if (this.calm < CALM || this.tried || this.level <= this.top) return false;
    this.tried = true; this.calm = 0; this.level -= 1;      // once: a computer on the edge must not go back and forth
    return true;
  }
}
