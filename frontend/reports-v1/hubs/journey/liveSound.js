// The sounds of the 3D view, made on the spot with Web Audio (no files to download). The notes climb with the visit: the
// entrance, each stage reached and, at the end, a flourish for the conversion, so the ear follows the person down the funnel.

const NOTES = [523.25, 659.25, 783.99, 1046.5];            // C5, E5, G5, C6: together they are the chord of the conversion
const FLOURISH = [523.25, 659.25, 783.99, 1046.5, 1318.5];
const VOICES = {
  chimes: {type: 'sine', overtone: 2.76, overtoneGain: .28, attack: .004, decay: .9},
  marimba: {type: 'triangle', overtone: 4, overtoneGain: .16, attack: .002, decay: .32},
  arcade: {type: 'square', overtone: 0, overtoneGain: 0, attack: .002, decay: .13},
};
const LOUDNESS = {chimes: .5, marimba: .7, arcade: .16};
const LOUDEST = .6;
const GAP = .085;                         // seconds between two steps: a crowd coming in is a patter, not a wall of sound

class LiveSound {
  constructor() { this.voice = 'chimes'; this.on = false; this.volume = .6; this.moments = 'all'; this.context = null; this.lastStep = 0; this.lastWin = 0; }

  /** What was chosen in Configurações: {on, volume (0 to 1), moments ('all' or 'conversions'), voice}. */
  set(choice) {
    Object.assign(this, choice);
    if (this.output) this.output.gain.value = this.volume * LOUDEST;
  }

  /** The browser only lets sound out after a click or key: call this from one. */
  async unlock() {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return false;
    if (!this.context) {
      this.context = new Context();
      // A locked phone or a call suspends the sound: whoever shows its state has to know.
      this.context.addEventListener('statechange', () => this.onState?.(this.ready));
      this.output = this.context.createGain();
      this.output.gain.value = this.volume * LOUDEST;
      // Many visits at once must not distort.
      const limiter = this.context.createDynamicsCompressor();
      this.output.connect(limiter).connect(this.context.destination);
    }
    if (this.context.state !== 'running') await this.context.resume().catch(() => {});
    return this.context.state === 'running';
  }

  /** The answer to turning the sound on. */
  hello() { if (this.context?.state === 'running') this.note(NOTES[0], this.context.currentTime + .02, .4); }

  /** The browser has let the sound out (whether it is on is another matter). */
  get ready() { return this.context?.state === 'running'; }

  note(frequency, at, volume) {
    const {type, overtone, overtoneGain, attack, decay} = VOICES[this.voice] || VOICES.chimes, loud = volume * (LOUDNESS[this.voice] || .5);
    [[1, 1], [overtone, overtoneGain]].forEach(([times, share]) => {
      if (!times || !share) return;
      const oscillator = this.context.createOscillator(), gain = this.context.createGain();
      oscillator.type = type;
      oscillator.frequency.value = frequency * times;
      gain.gain.setValueAtTime(0, at);
      gain.gain.linearRampToValueAtTime(loud * share, at + attack);
      gain.gain.exponentialRampToValueAtTime(.0001, at + decay * (times === 1 ? 1 : .5));
      oscillator.connect(gain).connect(this.output);
      oscillator.start(at);
      oscillator.stop(at + decay + .05);
      oscillator.onended = () => {oscillator.disconnect(); gain.disconnect();};
    });
  }

  /** Someone came in (stage 0) or reached a stage. */
  step(stage) {
    if (!this.on || !this.ready || this.moments !== 'all') return;
    const now = this.context.currentTime;
    if (now - this.lastStep < GAP) return;
    this.lastStep = now;
    this.note(NOTES[stage] || NOTES[0], now, stage ? .55 : .3);
  }

  flourish(at) {
    FLOURISH.forEach((frequency, index) => this.note(frequency, at + index * .085, .8));
    [NOTES[1], NOTES[2], NOTES[3]].forEach(frequency => this.note(frequency, at + FLOURISH.length * .085 + .04, .55));
  }

  /** Someone converted. */
  win() {
    if (!this.on || !this.ready || this.context.currentTime - this.lastWin < .35) return;
    this.lastWin = this.context.currentTime;
    this.flourish(this.lastWin);
  }

  /** The whole path of a visit that converts, to choose a sound in the panel (even with the sound off). */
  async preview() {
    if (!await this.unlock()) return;
    const now = this.context.currentTime + .02;
    [0, 1, 2].forEach(stage => this.note(NOTES[stage], now + stage * .32, stage ? .55 : .3));
    this.flourish(now + .96);
  }
}

export const speaker = new LiveSound();      // one for the page: changing the window does not ask for the click again
