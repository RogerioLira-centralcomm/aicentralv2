// The people of the 3D view, drawn in batches: one InstancedMesh per body part and colour, shared by everyone of the same
// character. Three hundred visitors cost a few dozen draw calls instead of thousands.
import * as THREE from 'three';
import {mergeGeometries} from 'three/examples/jsm/utils/BufferGeometryUtils.js';

const SKINS = ['#f2d3bd', '#e0ac8a', '#c68863', '#8d5a3b', '#f6dcc8', '#b07250'].map(value => new THREE.Color(value));
const HAIRS = ['#2b1d14', '#4a3123', '#101828', '#7a4b26', '#c79a5b', '#5b5b5b'].map(value => new THREE.Color(value));
const PANTS = '#344054', INK = '#101828', WHITE = '#ffffff';
export const PERSON_SCALE = 1.5;         // big enough to see and click with the whole funnel in view

/* ------------------------------------------------------------------------------------------------ the parts of a body */
const box = (w, h, d) => new THREE.BoxGeometry(w, h, d);
const tube = (top, bottom, height, sides = 7) => new THREE.CylinderGeometry(top, bottom, height, sides);
const ball = (radius, detail = 1) => new THREE.IcosahedronGeometry(radius, detail);
const dome = (radius, share = 2.1) => new THREE.SphereGeometry(radius, 8, 6, 0, Math.PI * 2, 0, Math.PI / share);
const ring = (radius, thick, arc = Math.PI * 2) => new THREE.TorusGeometry(radius, thick, 5, 14, arc);

// [joint, slot, geometry, [x, y, z], shade or colour, [rx, ry, rz]]. Slots: cloth (the origin's colour), skin and hair vary by
// person; fixed keeps its own colour. Joints turn around their own origin: hips, shoulders, neck.
const eyes = [-.075, .075].map(x => ['head', 'fixed', box(.035, .05, .02), [x, .02, .19], INK]);
const face = [['head', 'skin', ball(.2), [0, 0, 0]], ...eyes];
const hair = [['head', 'hair', dome(.215), [0, .03, 0], WHITE, [-.25, 0, 0]]];
const torso = [['torso', 'cloth', tube(.21, .25, .58), [0, .9, 0]]];
const legs = (color = PANTS, shoe = INK) => ['legL', 'legR'].flatMap(joint => [
  [joint, 'fixed', tube(.085, .068, .5, 6), [0, -.25, 0], color], [joint, 'fixed', box(.13, .09, .22), [0, -.55, .035], shoe]]);
const arms = ['armL', 'armR'].flatMap(joint => [
  [joint, 'cloth', tube(.065, .055, .42, 6), [0, -.21, 0]], [joint, 'skin', ball(.06, 0), [0, -.46, 0]]]);
const phone = [['phone', 'fixed', box(.1, .17, .03), [0, -.5, .07], INK]];
const body = [...face, ...torso, ...arms];

const CHARACTER_PARTS = {
  people: [...body, ...hair, ...legs(), ...phone],
  students: [...body, ...hair, ...legs('#475467', '#f9fafb'),
    ['torso', 'fixed', box(.34, .42, .17), [0, .95, -.28], '#f79009'], ['torso', 'fixed', box(.24, .17, .06), [0, .86, -.39], '#dc6803'],
    ['torso', 'fixed', box(.045, .4, .03), [-.12, .98, .205], '#dc6803'], ['torso', 'fixed', box(.045, .4, .03), [.12, .98, .205], '#dc6803'],
    ['armL', 'fixed', box(.06, .24, .18), [-.03, -.42, .06], '#12b76a'], ['armL', 'fixed', box(.035, .21, .17), [-.03, -.42, .075], WHITE], ...phone],
  graduates: [...face, ...hair, ...arms, ...legs(INK),
    ['torso', 'cloth', tube(.2, .36, .92, 8), [0, .76, 0]], ['torso', 'fixed', box(.07, .52, .03), [-.09, .92, .235], '#fdb022', [-.1, 0, 0]],
    ['torso', 'fixed', box(.07, .52, .03), [.09, .92, .235], '#fdb022', [-.1, 0, 0]],
    ['head', 'fixed', tube(.2, .215, .12, 8), [0, .14, -.01], INK], ['head', 'fixed', box(.5, .035, .5), [0, .22, -.01], INK, [0, Math.PI / 4, 0]],
    ['head', 'fixed', box(.02, .2, .02), [.24, .13, .06], '#fdb022'], ['head', 'fixed', ball(.035, 0), [.24, .03, .06], '#fdb022'],
    ['armL', 'fixed', tube(.045, .045, .3, 7), [0, -.47, .05], '#fef0c7', [Math.PI / 2, 0, 0]], ['armL', 'fixed', tube(.05, .05, .05, 7), [0, -.47, .05], '#d92d20', [Math.PI / 2, 0, 0]], ...phone],
  patients: [...face, ...hair, ...arms, ...legs('#f2d3bd', '#b2ddff'),
    ['torso', 'cloth', tube(.2, .34, .78, 8), [0, .82, 0]], ['torso', 'fixed', tube(.345, .36, .06, 8), [0, .44, 0], WHITE],
    ['torso', 'fixed', box(.15, .05, .03), [-.1, 1.0, .215], WHITE, [-.15, 0, 0]], ['torso', 'fixed', box(.05, .15, .03), [-.1, 1.0, .215], WHITE, [-.15, 0, 0]],
    ['head', 'fixed', tube(.214, .214, .07, 9), [0, .1, 0], WHITE], ['head', 'fixed', box(.06, .02, .02), [.09, .1, .205], '#f04438'], ['head', 'fixed', box(.02, .06, .02), [.09, .1, .205], '#f04438'],
    ['armR', 'fixed', tube(.066, .066, .05, 7), [0, -.38, 0], WHITE], ...phone],
  health: [...face, ...hair, ...torso, ...legs('#98a2b3', WHITE),
    ['torso', 'fixed', box(.13, .74, .36), [-.2, .8, -.02], WHITE], ['torso', 'fixed', box(.13, .74, .36), [.2, .8, -.02], WHITE], ['torso', 'fixed', box(.4, .74, .08), [0, .8, -.23], WHITE],
    ['torso', 'fixed', ring(.13, .022, Math.PI), [0, 1.1, .2], '#344054', [0, 0, Math.PI]], ['torso', 'fixed', box(.02, .16, .02), [0, .92, .25], '#344054'], ['torso', 'fixed', tube(.045, .045, .03, 8), [0, .84, .255], '#98a2b3', [Math.PI / 2, 0, 0]],
    ...['armL', 'armR'].flatMap(joint => [[joint, 'fixed', tube(.075, .07, .42, 6), [0, -.21, 0], WHITE], [joint, 'skin', ball(.06, 0), [0, -.46, 0]]]),
    ['armL', 'cloth', box(.04, .28, .2), [-.03, -.46, .06]], ['armL', 'fixed', box(.03, .24, .17), [-.05, -.46, .06], WHITE], ...phone],
  corporate: [...body, ...hair, ...legs('#1d2939'),
    ['torso', 'fixed', box(.15, .4, .03), [0, 1.0, .205], WHITE, [-.07, 0, 0]], ['torso', 'fixed', box(.05, .33, .03), [0, .98, .228], '#b42318', [-.07, 0, 0]],
    ['torso', 'cloth', tube(.255, .28, .16), [0, .62, 0], '#d0d5dd'],
    ['armL', 'fixed', box(.09, .26, .4), [0, -.66, 0], '#7a4b26'], ['armL', 'fixed', box(.095, .05, .06), [0, -.61, .1], '#fdb022'], ['armL', 'fixed', box(.03, .05, .14), [0, -.51, 0], INK], ...phone],
  shoppers: [...body, ...hair, ...legs('#6941c6', WHITE),
    ['head', 'fixed', dome(.228, 2.4), [0, .05, 0], '#f04438'], ['head', 'fixed', box(.26, .03, .2), [0, .09, .25], '#d92d20'],
    ['armL', 'fixed', box(.12, .3, .28), [-.03, -.72, 0], '#f670c7'], ['armL', 'fixed', box(.02, .1, .14), [-.03, -.53, 0], WHITE],
    ['armL', 'fixed', box(.1, .22, .2), [-.15, -.66, .04], '#fdb022'], ...phone],
  workers: [...body, ...legs('#1849a9', '#7a4b26'),
    ['head', 'fixed', dome(.25, 2), [0, .06, 0], '#fdb022'], ['head', 'fixed', tube(.29, .29, .03, 10), [0, .07, .03], '#fdb022'], ['head', 'fixed', box(.06, .05, .42), [0, .29, 0], '#dc6803'],
    ['torso', 'fixed', box(.1, .56, .05), [-.13, .92, .205], '#f79009', [-.06, 0, 0]], ['torso', 'fixed', box(.1, .56, .05), [.13, .92, .205], '#f79009', [-.06, 0, 0]],
    ['torso', 'fixed', box(.36, .5, .05), [0, .92, -.21], '#f79009'], ['torso', 'fixed', tube(.262, .268, .06), [0, .82, 0], '#fef7c3'],
    ['torso', 'fixed', tube(.266, .27, .07), [0, .64, 0], '#7a4b26'], ...phone],
  athletes: [...face, ...hair, ...torso, ['head', 'cloth', tube(.217, .217, .06, 9), [0, .1, 0]],
    ['torso', 'fixed', tube(.255, .29, .22), [0, .56, 0], INK],
    ...['legL', 'legR'].flatMap(joint => [[joint, 'skin', tube(.08, .065, .5, 6), [0, -.25, 0]], [joint, 'fixed', box(.14, .1, .25), [0, -.55, .04], '#f04438'], [joint, 'fixed', tube(.074, .074, .08, 6), [0, -.44, 0], WHITE]]),
    ...['armL', 'armR'].flatMap(joint => [[joint, 'skin', tube(.062, .052, .44, 6), [0, -.22, 0]], [joint, 'fixed', tube(.064, .064, .05, 6), [0, -.38, 0], WHITE]]),
    ['armL', 'fixed', tube(.05, .05, .2, 7), [0, -.52, .04], '#2ed3b7'], ['armL', 'fixed', tube(.025, .025, .05, 7), [0, -.395, .04], WHITE], ...phone],
  travelers: [...body, ...hair, ...legs('#a47148'),
    ['head', 'fixed', tube(.17, .21, .15, 9), [0, .22, -.02], '#e9d7b0'], ['head', 'fixed', tube(.36, .36, .025, 12), [0, .15, -.02], '#e9d7b0'], ['head', 'fixed', tube(.212, .216, .04, 9), [0, .175, -.02], '#7a4b26'],
    ['torso', 'fixed', box(.12, .1, .1), [0, .95, .26], INK], ['torso', 'fixed', tube(.035, .035, .05, 8), [0, .95, .33], '#98a2b3', [Math.PI / 2, 0, 0]],
    ['body', 'fixed', box(.3, .46, .2), [-.52, .34, -.12], '#0e9384'], ['body', 'fixed', box(.31, .03, .21), [-.52, .42, -.12], '#107569'], ['body', 'fixed', box(.31, .03, .21), [-.52, .26, -.12], '#107569'],
    ['body', 'fixed', box(.16, .28, .02), [-.52, .7, -.2], '#98a2b3'], ['body', 'fixed', box(.26, .07, .08), [-.52, .07, -.12], INK], ...phone],
};
const HEIGHTS = {students: .9};          // the younger ones are a little shorter

const JOINTS = ['body', 'torso', 'head', 'legL', 'legR', 'armL', 'armR', 'phone'];
const PIVOTS = {body: [0, 0], torso: [0, 0], head: [0, 1.36], legL: [-.1, .62], legR: [.1, .62], armL: [-.29, 1.14], armR: [.29, 1.14], phone: [.29, 1.14]};
const RAISED = new Set(['torso', 'head', 'armL', 'armR', 'phone']);   // what goes up and down with the step

/** The parts of a character merged by joint and slot: [{joint, slot, geometry}]. */
function partsOf(kind) {
  const groups = new Map(), turn = new THREE.Euler(), matrix = new THREE.Matrix4(), color = new THREE.Color();
  CHARACTER_PARTS[kind].forEach(([joint, slot, source, [x, y, z], shade = WHITE, rotation]) => {
    const geometry = source.index ? source.toNonIndexed() : source.clone();
    geometry.deleteAttribute('uv');
    matrix.makeRotationFromEuler(rotation ? turn.set(...rotation) : turn.set(0, 0, 0)).setPosition(x, y, z);
    geometry.applyMatrix4(matrix);
    color.set(shade);
    const count = geometry.attributes.position.count, colors = new Float32Array(count * 3);
    for (let index = 0; index < count; index += 1) color.toArray(colors, index * 3);
    geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    const key = `${joint}:${slot}`;
    groups.set(key, [...(groups.get(key) || []), geometry]);
  });
  return [...groups].map(([key, list]) => { const [joint, slot] = key.split(':'); return {joint, slot, geometry: mergeGeometries(list)}; });
}

/* ------------------------------------------------------------------------------------------------------------ the poses */
/** Angles of the joints for the frame: walking, waving in the conversion stage, or reading on the phone. */
function pose(target, mode, phase, reduced) {
  const swing = reduced ? 0 : Math.sin(phase);
  target.bob = 0; target.head = 0; target.legL = 0; target.legR = 0; target.phone = false;
  if (mode === 'walk') {
    target.legL = swing * .7; target.legR = -swing * .7;
    target.armL = -swing * .6; target.armLz = -.08; target.armR = swing * .6; target.armRz = .08;
    target.bob = Math.abs(swing) * .04;
  } else if (mode === 'wave') {
    target.armL = 0; target.armLz = -.12; target.armR = 0; target.armRz = 2.6 + (reduced ? 0 : Math.sin(phase * 2.5) * .35);
    target.bob = reduced ? 0 : Math.max(0, Math.sin(phase * 1.2)) * .1;
    target.head = -.15;
  } else {
    target.armL = 0; target.armLz = -.1; target.armR = -1.15; target.armRz = .25; target.phone = true;
    target.bob = reduced ? 0 : Math.sin(phase * .5) * .01;
    target.head = .35 + (reduced ? 0 : Math.sin(phase * .3) * .05);   // looking down at the phone
  }
  return target;
}

/* ------------------------------------------------------------------------------------------------------------ the crowd */
const STEP = 64;                         // the batches grow in steps, not one by one
const HIDDEN = new THREE.Matrix4().makeScale(0, 0, 0);

export class Crowd {
  constructor(scene) {
    this.scene = scene;
    this.kinds = new Map();
    // Two materials for everyone; the colour of each person goes with the instance.
    this.material = new THREE.MeshLambertMaterial({vertexColors: true, flatShading: true});
    this.shadows = this.batch(new THREE.CircleGeometry(.38, 16).rotateX(-Math.PI / 2), new THREE.MeshBasicMaterial({color: INK, transparent: true, opacity: .18, depthWrite: false}), STEP);
    this.shadows.renderOrder = 3;
    this.rings = this.batch(new THREE.TorusGeometry(.22, .05, 6, 20).rotateX(Math.PI / 2), new THREE.MeshBasicMaterial(), STEP);
    this.base = new THREE.Matrix4(); this.local = new THREE.Matrix4(); this.whole = new THREE.Matrix4();
    this.turn = new THREE.Quaternion(); this.up = new THREE.Vector3(0, 1, 0); this.at = new THREE.Vector3(); this.size = new THREE.Vector3();
    this.euler = new THREE.Euler(); this.angles = {}; this.color = new THREE.Color(); this.ray = new THREE.Ray();
  }

  batch(geometry, material, capacity) {
    const mesh = new THREE.InstancedMesh(geometry, material, capacity);
    mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    mesh.frustumCulled = false;          // one box around everyone would hide them all when it leaves the view
    mesh.count = 0;
    this.scene.add(mesh);
    return mesh;
  }

  /** The same batch with room for more. */
  grow(mesh, needed) {
    if (mesh.instanceMatrix.count >= needed) return mesh;
    const bigger = this.batch(mesh.geometry, mesh.material, Math.ceil(needed / STEP) * STEP);
    bigger.renderOrder = mesh.renderOrder;
    this.scene.remove(mesh);
    mesh.dispose();
    return bigger;
  }

  kind(id) {
    if (!this.kinds.has(id)) this.kinds.set(id, {parts: partsOf(id).map(part => ({...part, mesh: this.batch(part.geometry, this.material, STEP)})), owners: []});
    return this.kinds.get(id);
  }

  /** Draws `people`: [{kind, x, y, z, turn, scale, seed, color, ring, mode, phase}], all of them visible. */
  draw(people, reduced) {
    const groups = new Map();
    people.forEach(person => { const list = groups.get(person.kind); if (list) list.push(person); else groups.set(person.kind, [person]); });
    this.kinds.forEach((kind, id) => { if (!groups.has(id)) { kind.owners.length = 0; kind.parts.forEach(part => {part.mesh.count = 0;}); } });
    this.shadows = this.grow(this.shadows, people.length);
    this.rings = this.grow(this.rings, people.length);
    let shadows = 0, rings = 0;
    groups.forEach((list, id) => {
      const kind = this.kind(id);
      kind.parts.forEach(part => { const mesh = this.grow(part.mesh, list.length); if (mesh !== part.mesh) { part.mesh = mesh; kind.owners.length = 0; } mesh.count = list.length; });
      let recolored = false;
      list.forEach((person, index) => {
        const scale = PERSON_SCALE * person.scale * (HEIGHTS[id] || 1) * (.95 + person.seed * .1);
        this.base.compose(this.at.set(person.x, person.y, person.z), this.turn.setFromAxisAngle(this.up, person.turn), this.size.setScalar(scale));
        const angles = pose(this.angles, person.mode, person.phase, reduced);
        const joints = {};
        JOINTS.forEach(joint => {
          const [px, py] = PIVOTS[joint], arm = joint === 'armR' || joint === 'phone';
          this.euler.set(arm ? angles.armR : joint === 'body' || joint === 'torso' ? 0 : angles[joint], 0, arm ? angles.armRz : joint === 'armL' ? angles.armLz : 0);
          this.local.makeRotationFromEuler(this.euler).setPosition(px, py + (RAISED.has(joint) ? angles.bob : 0), 0);
          joints[joint] = (this.matrices ||= {})[joint] ||= new THREE.Matrix4();
          if (joint === 'phone' && !angles.phone) joints[joint].copy(HIDDEN); else joints[joint].multiplyMatrices(this.base, this.local);
        });
        // The colours only go to the card again when somebody changes place in the batch.
        const owner = `${person.id}|${person.color}`, repaint = kind.owners[index] !== owner;
        if (repaint) { kind.owners[index] = owner; recolored = true; }
        kind.parts.forEach(({joint, slot, mesh}) => {
          mesh.setMatrixAt(index, joints[joint]);
          if (repaint && slot !== 'fixed') mesh.setColorAt(index, slot === 'cloth' ? this.color.set(person.color) : slot === 'skin' ? SKINS[Math.floor(person.seed * 997) % SKINS.length] : HAIRS[Math.floor(person.seed * 613) % HAIRS.length]);
        });
        this.local.makeTranslation(0, .025, 0);
        this.shadows.setMatrixAt(shadows, this.whole.multiplyMatrices(this.base, this.local));
        shadows += 1;
        if (person.ring) {
          this.local.makeRotationZ(reduced ? 0 : Math.sin(person.phase * .7) * .12).setPosition(0, 1.92 + angles.bob, 0);
          this.rings.setMatrixAt(rings, this.whole.multiplyMatrices(this.base, this.local));
          this.rings.setColorAt(rings, this.color.set(person.ring));
          rings += 1;
        }
      });
      kind.parts.forEach(({mesh}) => { mesh.instanceMatrix.needsUpdate = true; if (recolored && mesh.instanceColor) mesh.instanceColor.needsUpdate = true; });
    });
    this.shadows.count = shadows; this.shadows.instanceMatrix.needsUpdate = true;
    this.rings.count = rings; this.rings.instanceMatrix.needsUpdate = true;
    if (this.rings.instanceColor) this.rings.instanceColor.needsUpdate = true;
  }

  /** Who is under the pointer: the nearest person whose body (feet to head) the ray crosses. */
  pick(raycaster, people) {
    const feet = new THREE.Vector3(), head = new THREE.Vector3(), hit = new THREE.Vector3();
    let best = null, nearest = Infinity;
    people.forEach(person => {
      const height = PERSON_SCALE * person.scale;
      feet.set(person.x, person.y + .2 * height, person.z); head.set(person.x, person.y + 1.5 * height, person.z);
      if (raycaster.ray.distanceSqToSegment(feet, head, hit) > (.34 * height) ** 2) return;
      const distance = hit.distanceTo(raycaster.ray.origin);
      if (distance < nearest) { nearest = distance; best = person; }
    });
    return best;
  }

  dispose() {
    this.kinds.forEach(kind => kind.parts.forEach(({mesh}) => { this.scene.remove(mesh); mesh.geometry.dispose(); mesh.dispose(); }));
    [this.shadows, this.rings].forEach(mesh => { this.scene.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); mesh.dispose(); });
    this.material.dispose();
    this.kinds.clear();
  }
}
