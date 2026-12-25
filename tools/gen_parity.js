/*
 * Parity fixtures: run the game's own simulation code (util.js, db.js, sim.js) and record
 * reference results that tests/test_parity.py compares with the Python port.
 *
 *   tools/run_js.sh tools/gen_parity.js "<game>.app/Contents/Resources/web" > tests/fixtures/parity.json
 *   (or simply: tools/gen_parity.sh)
 *
 * Works with Node.js or macOS's JavaScriptCore. Browser-only parts of the game (map, UI, sound,
 * terrain tiles) are replaced by small stubs: an open ocean of configurable depth, no land masses.
 */
'use strict';
const IS_NODE = typeof process !== 'undefined' && process.versions && process.versions.node;
const ARGS = IS_NODE ? process.argv.slice(2) : (typeof arguments !== 'undefined' ? Array.from(arguments) : []);
const read = IS_NODE ? (p) => require('fs').readFileSync(p, 'utf8') : (p) => readFile(p);
const out = IS_NODE ? (s) => process.stdout.write(s + '\n') : (s) => print(s);

const WEB = (ARGS[0] || '/Applications/Echiquier Theaters of Operations.app/Contents/Resources/web').replace(/\/$/, '');
const JS = WEB + '/en/js/';
// db2.js (more equipment) only exists since game version 1.2
const sources = ['util.js', 'db.js', 'db2.js', 'sim.js'].map(f => { try { return read(JS + f).replace(/^'use strict';/, ''); } catch (e) { if (f === 'db2.js') return ''; throw e; } });
let version = null;
try { const pl = read(WEB + '/../../Info.plist'); const m = pl.match(/CFBundleShortVersionString<\/key>\s*<string>([^<]+)</); version = m && m[1]; } catch (e) { }

// ------------------------------------------------------------------ stubs (evaluated before the game code)
const STUBS = `
var navigator = { platform: 'MacIntel', userAgent: 'parity' };
var localStorage = { getItem() { return null; }, setItem() { } };
var Terrain = { depth: 3000, thermocline: 330,
  elev(lat, lon) { return -this.depth; }, crossesLand() { return false; }, los() { return true; } };
`;

// ------------------------------------------------------------------ harness (evaluated after, same scope)
const HARNESS = `
function fx(kind) { __fx.push(kind); }
function msg() { }
function removeWeapon() { }
function applyDamage() { }
function unitLabelFor() { return ''; }
const __fx = [];
const R6 = (x) => (x == null ? null : typeof x === 'number' ? Math.round(x * 1e9) / 1e9 : x);

function freshSim(o) {
  Sim.units = []; Sim.weapons = []; Sim.idx = new Map(); Sim.sides = {}; Sim.missions = [];
  Sim.weather = { sea: o.sea ?? 3, clouds: o.clouds ?? 0.3 }; Sim.t = o.t ?? 43200;
  Terrain.depth = o.depth ?? 3000; Terrain.thermocline = o.thermo ?? 330;
  addSide({ id: 'blue', name: 'Blue', rel: { red: 'H' }, prof: o.prof || 'regular' });
  addSide({ id: 'red', name: 'Red', rel: { blue: 'H' }, prof: o.prof || 'regular' });
}
function mk(spec, side, lat, lon) {
  const u = makeUnit(spec.key, side, lat, lon, { loadout: spec.loadout, alt: spec.alt, hdg: spec.hdg || 0 });
  if (spec.alt != null) u.alt = spec.alt;
  if (spec.spd != null) u.spd = spec.spd;
  if (spec.thr) u.thr = spec.thr;
  if (spec.snork) u.snork = true;
  if (spec.evading) u.evadeUntil = Sim.t + 60;
  if (spec.dmg) u.dmg = spec.dmg;
  if (spec.ping) u.sonarAct = true;
  if (spec.emcon) u.doctrine.radar = 'passive';
  return u;
}
function prep(u) {   // what sensorSweep computes before calling detectOne
  u._dom = domainOf(u); u._h = tgtH(u); u._emit = emitting(u); u.sonarPing = pinging(u);
  u._emitR = 0; u._emitMil = false;
  if (u._emit) for (const s of u.sensors) {
    if (s.dead || !s.on) continue; const x = SENSORS[s.k]; if (x.type !== 'radar') continue;
    if (!x.civ && docOf(u, 'radar') !== 'active') continue;
    u._emitR = Math.max(u._emitR, x.range || 30); if (!x.civ) u._emitMil = true;
  }
}

const F = { meta: {}, geo: [], rng: [], units: [], smax: {}, envelope: [], pk: [], detect: [] };

// --- geodesy
const PTS = [[38, 24, 39.2, 25.7], [60.1, 5.2, 59.4, -2.3], [-33.9, 151.2, -34.5, 152.8], [24.5, 56.3, 26.6, 56.2],
             [0.5, 179.8, -0.4, -179.6], [70.1, 20.5, 71.4, 33.3], [12.6, 43.3, 12.6, 43.31]];
for (const [a, b, c, d] of PTS) F.geo.push({ args: [a, b, c, d], dist: distNm(a, b, c, d), fdist: fdist(a, b, c, d),
  brg: bearing(a, b, c, d), dest: destPoint(a, b, 63.5, 120), hz: horizonNm(Math.abs(a) * 300, Math.abs(c) * 10) });

// --- generator
for (const seed of [1, 42, 123456789, -7, 4294967295]) { const g = mulberry32(seed); const xs = []; for (let i = 0; i < 12; i++) xs.push(g()); F.rng.push({ seed, xs }); }

// --- per-platform physics
freshSim({});
for (const key of Object.keys(PLATFORMS)) {
  const p = PLATFORMS[key]; if (!['ship', 'sub', 'air'].includes(p.type)) continue;
  const u = mk({ key }, 'blue', 38, 24);
  const r = { key, type: p.type, sensH: sensH(u), tgtH: tgtH(u), speedFor: {}, noise: {}, seaCap: {}, dmgMax: {} };
  for (const thr of p.type === 'air' ? ['loiter', 'cruise', 'mil', 'ab'] : ['stop', 'creep', 'cruise', 'full', 'flank']) r.speedFor[thr] = speedFor(u, thr);
  if (p.type !== 'air') {
    for (const alt of p.type === 'sub' ? [0, -50, -300, -900] : [0]) for (const v of [0, 5, 10, 15, 22, 30]) {
      u.alt = alt; u.spd = v; u.snork = false; r.noise[alt + '/' + v] = noiseOf(u);
      if (p.type === 'sub' && alt === -50) { u.snork = true; r.noise[alt + '/' + v + '/snork'] = noiseOf(u); u.snork = false; }
    }
    if (p.type === 'sub') { r.cav = {}; for (const alt of [-50, -300, -900]) { u.alt = alt; r.cav[alt] = cavSpeed(u); } u.alt = -300; }
    for (let s = 0; s <= 9; s++) { Sim.weather.sea = s; const v = seaCap(u); r.seaCap[s] = v === Infinity ? null : v; }
    Sim.weather.sea = 3;
  }
  for (const f of [0, 0.2, 0.5, 0.8]) { u.dmg = (p.dp || 1) * f; r.dmgMax[f] = dmgMaxSpeed(u); }
  F.units.push(r);
}
for (const k of Object.keys(SENSORS)) F.smax[k] = sMax(SENSORS[k]);

// --- launch envelope (max range found by bisection on inEnvelope)
freshSim({});
for (const wk of Object.keys(WEAPONS)) {
  const w = WEAPONS[wk]; if (w.cls !== 'AAM' && w.cls !== 'SAM') continue;
  const shooter = w.cls === 'AAM' ? 'RAFALE-M' : 'DDG51';
  for (const alt of w.cls === 'AAM' ? [5000, 25000, 45000] : [0]) for (const asp of [0, 45, 90, 135, 180]) for (const er of ['max', 'normal', 'nez']) for (const ident of [false, true]) {
    const u = mk({ key: shooter, alt }, 'blue', 38, 24);
    const t = mk({ key: ident ? 'TU-22M3' : 'SU-35S', alt: 25000 }, 'red', 38.5, 24);
    const bt = bearing(t.lat, t.lon, u.lat, u.lon);
    const c = { hdg: normDeg(bt + asp), lat: t.lat, lon: t.lon, motion: true, cls: ident ? 2 : 1 };
    // inside [min, R] only: start the bisection at the minimum range
    let lo = w.min || 0, hi = w.rng * 3;
    const open = inEnvelope(u, w, { dom: 'air', c, t, d: lo }, er);
    if (open) for (let i = 0; i < 60; i++) { const m = (lo + hi) / 2; if (inEnvelope(u, w, { dom: 'air', c, t, d: m }, er)) lo = m; else hi = m; }
    F.envelope.push({ weapon: wk, shooter, alt, aspect: asp, eng: er, agile: !ident, R: open ? lo : null });
    Sim.units = []; Sim.idx = new Map();
  }
}

// --- single-shot Pk (resolveImpact; threshold of rnd() found by bisection)
function pkOf(c) {
  let lo = 0, hi = 1;
  for (let i = 0; i < 50; i++) {
    const m = (lo + hi) / 2;
    freshSim({ prof: c.prof });
    let t;
    if (c.msl) t = { isWpn: true, db: WEAPONS[c.target], key: c.target, spd: c.tspd, alt: c.talt, side: 'red', lat: 38, lon: 24 };
    else { t = mk({ key: c.target, alt: c.talt }, 'red', 38, 24); if (c.evading) t.evadeUntil = Sim.t + 30; if (c.decoy) t.decoyUsed = true; }
    const w = { db: WEAPONS[c.weapon], key: c.weapon, side: 'blue', launcher: 'none', spd: c.mspd ?? WEAPONS[c.weapon].spd, lat: 38, lon: 24, alt: 0 };
    if (c.cm) w._cm = c.cm; if (c.lost) w.lost = true;
    RNG = () => m; __fx.length = 0;
    resolveImpact(w, t);
    if (__fx[0] === 'hit') lo = m; else hi = m;
  }
  return lo;
}
const PKC = [];
for (const prof of ['novice', 'regular', 'veteran', 'elite']) {
  PKC.push({ weapon: 'METEOR', target: 'SU-35S', talt: 25000, prof });
  PKC.push({ weapon: 'AIM-120D', target: 'SU-35S', talt: 25000, prof, mspd: 1200 });
  PKC.push({ weapon: 'MICA-IR', target: 'F-16C', talt: 15000, prof, evading: true, cm: 0.7 });
  PKC.push({ weapon: 'SM-6', target: 'P800', msl: true, tspd: 1450, talt: 30, prof });
  PKC.push({ weapon: '9M96E2', target: 'LRASM', msl: true, tspd: 500, talt: 25, prof });
  PKC.push({ weapon: 'ESSM', target: 'ZIRCON', msl: true, tspd: 4800, talt: 60000, prof });
  PKC.push({ weapon: 'HARPOON', target: 'STEREG', prof, cm: 0.85 });
  PKC.push({ weapon: 'MU90', target: 'KILO', talt: -300, prof, decoy: true });
  PKC.push({ weapon: 'R-77-1', target: 'TU-22M3', talt: 30000, prof, lost: true });
}
for (const c of PKC) F.pk.push(Object.assign({}, c, { pk: pkOf(c) }));

// --- detection (detectOne), sequences of draws from a seeded generator
const DC = [];
const add = (o) => DC.push(Object.assign({ n: 40, seed: 1000 + DC.length }, o));
for (const d of [10, 18, 19.5, 40, 120, 160]) add({ obs: { key: 'DDG51' }, sensor: 'SPY1D', tgt: { key: 'HARPOON', msl: true, alt: 25 }, d });
for (const d of [30, 100, 140, 175]) add({ obs: { key: 'DDG51' }, sensor: 'SPY1D', tgt: { key: 'SU-35S', alt: 25000 }, d });
for (const d of [30, 80, 110]) add({ obs: { key: 'E-2D', alt: 28000 }, sensor: 'APY9', tgt: { key: 'SU-34', alt: 500 }, d, sea: 5 });
for (const d of [8, 14]) add({ obs: { key: 'DDG51' }, sensor: 'SPS67', tgt: { key: 'KILO', alt: -40, snork: true }, d, sea: 4 });
for (const d of [20, 60, 150, 210]) add({ obs: { key: 'FREMM' }, sensor: 'VIGILE', tgt: { key: 'STEREG' }, d });
for (const night of [false, true]) for (const d of [5, 12]) add({ obs: { key: 'FREMM' }, sensor: 'VIS', tgt: { key: 'BUYAN' }, d, t: night ? 3600 : 43200 });
for (const thr of ['cruise', 'ab']) for (const d of [25, 45, 70]) add({ obs: { key: 'RAFALE-M', alt: 30000 }, sensor: 'OSF', tgt: { key: 'SU-35S', alt: 30000, thr }, d, clouds: 0.2 });
for (const spd of [3, 8, 14]) for (const d of [2, 5, 9, 33]) add({ obs: { key: 'FREMM', spd: 10 }, sensor: 'CAPTAS', tgt: { key: 'KILO', alt: -300, spd }, d });
for (const d of [3, 6, 12]) add({ obs: { key: 'FREMM', spd: 10 }, sensor: 'UMS4110', tgt: { key: 'VIRGINIA', alt: -500, spd: 25 }, d, thermo: 200 });
for (const d of [2, 4]) add({ obs: { key: 'FREMM', spd: 10 }, sensor: 'UMS4110', tgt: { key: 'KILO', alt: -300, spd: 4 }, d, sAct: true });
for (const d of [3, 8]) add({ obs: { key: 'VIRGINIA', alt: -400, spd: 5 }, sensor: 'BQQ10', tgt: { key: 'KILO', alt: -200, spd: 6 }, d, depth: 50 });
for (const d of [1.5, 4]) add({ obs: { key: 'KILO', alt: -200, spd: 3 }, sensor: 'MGK400', tgt: { key: 'FREMM', spd: 12 }, d, held: true });
for (const d of [0.05, 0.3, 0.9]) add({ obs: { key: 'ATL2', alt: 300 }, sensor: 'MAD', tgt: { key: 'KILO', alt: -200, spd: 4 }, d });

for (const c of DC) {
  freshSim(c);
  const o = mk(c.obs, 'blue', 38, 24);
  const p = destPoint(38, 24, c.brg ?? 30, c.d);
  let t;
  if (c.tgt.msl) {
    t = { isWpn: true, db: WEAPONS[c.tgt.key], key: c.tgt.key, id: 'W1', side: 'red', lat: p[0], lon: p[1], alt: c.tgt.alt, spd: WEAPONS[c.tgt.key].spd, hdg: 210 };
  } else t = mk(c.tgt, 'red', p[0], p[1]);
  t.hdg = 210; o.hdg = c.obs.hdg ?? 30;
  for (const u of Sim.units) prep(u);
  if (t.isWpn) { t._dom = domainOf(t); t._h = tgtH(t); t._emit = false; }
  const sd = SENSORS[c.sensor]; if (!sd) throw new Error('unknown sensor ' + c.sensor);
  const hO = sensH(o), d = fdist(o.lat, o.lon, t.lat, t.lon);
  RNG = mulberry32(c.seed);
  const seq = [];
  for (let i = 0; i < c.n; i++) {
    const r = detectOne(o, hO, sd, t, d, null, !!c.sAct, !!c.held, null);
    seq.push(r ? { q: r.q, unc: R6(r.unc), cls: r.cls, bo: !!r.bo, motion: !!r.motion, fc: !!r.fc, emit: !!r.emit, bErr: R6(r.bErr ?? null) } : null);
  }
  F.detect.push(Object.assign({}, c, { olat: o.lat, olon: o.lon, ospd: o.spd, oalt: o.alt, ohdg: o.hdg, tlat: t.lat, tlon: t.lon, tspd: t.spd, talt: t.alt, thdg: t.hdg, d, hO, seq }));
}
F;
`;

const F = new Function(STUBS + sources.join('\n;\n') + '\n;\n' + HARNESS.replace(/\nF;\n$/, '\nreturn F;\n'))();
F.meta = { generated_by: 'tools/gen_parity.js', game_version: version, source: 'web/en/js/{util,db,sim}.js',
  counts: { geo: F.geo.length, rng: F.rng.length, units: F.units.length, envelope: F.envelope.length, pk: F.pk.length, detect: F.detect.length } };
out(JSON.stringify(F));
