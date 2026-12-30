const assert = require('node:assert/strict');
const test = require('node:test');
const s = require('./shortcut.js');
const t = require('./texts.js');

const OWN = 'Super-D · romarchy.super-d';
const want = (combo, description) => ({combo, description, dispatcher: 'hl.dsp.no_op()'});
const bind = (modmask, key, description) => ({modmask, key, description, dispatcher: '__lua', arg: '1'});

test('parse accepts known modifiers and one key in any order and case', () => {
  assert.equal(s.format(s.parse('super + d')), 'SUPER + D');
  assert.equal(s.format(s.parse('SHIFT + SUPER + F12')), 'SUPER + SHIFT + F12');
  assert.equal(s.format(s.parse('CTRL+ALT+PERIOD')), 'CTRL + ALT + PERIOD');
});

test('parse refuses everything that could reach Lua unchecked', () => {
  for (const text of ['D', 'SUPER', 'SUPER + ', 'SUPER + D + E', 'HYPER + D', 'SUPER + SUPER + D', 'SUPER + F25',
    'SUPER + D") os.execute("x', 'SUPER + "', 'SUPER + code:40', '', null, undefined, 42])
    assert.equal(s.parse(text), null, String(text));
});

test('label shows a readable combination', () => {
  assert.equal(s.label(s.parse('SUPER + SHIFT + PERIOD')), 'Super + Shift + .');
  assert.equal(s.label(s.parse('SUPER + KP_7')), 'Super + Num 7');
  assert.equal(s.label({mods: ['CTRL'], key: ''}), 'Ctrl');
});

test('modmask and key match hyprctl binds', () => {
  const c = s.parse('SUPER + SHIFT + D');
  assert.equal(s.mask(c), 65);
  assert.equal(s.matches(bind(65, 'D', ''), c), true);
  assert.equal(s.matches(bind(65, 'd', ''), c), true);
  assert.equal(s.matches(bind(64, 'D', ''), c), false);
  assert.equal(s.format(s.fromBind(bind(77, 'F12', ''))), 'SUPER + CTRL + ALT + SHIFT + F12');
  assert.equal(s.fromBind(bind(66, 'D', '')), null);
  assert.equal(s.fromBind(bind(64, 'XF86AudioMute', '')), null);
});

test('Qt key events become combinations', () => {
  const META = 0x10000000, SHIFT = 0x02000000, CTRL = 0x04000000;
  assert.equal(s.format(s.fromQt(0x44, META)), 'SUPER + D');
  assert.equal(s.format(s.fromQt(0x01000039, META | SHIFT)), 'SUPER + SHIFT + F10');
  assert.equal(s.format(s.fromQt(0x2e, CTRL)), 'CTRL + PERIOD');
  assert.deepEqual(s.fromQt(0x01000022, META | CTRL), {mods: ['SUPER', 'CTRL'], key: ''});
  assert.deepEqual(s.fromQt(0x44, 0), {mods: [], key: 'D'});
  assert.equal(s.fromQt(0x01000000, META), null);
  assert.equal(s.format(s.fromQt(0x21, META | SHIFT, 10)), 'SUPER + SHIFT + 1');
  assert.equal(s.format(s.fromQt(0x3d, META | SHIFT, 19)), 'SUPER + SHIFT + 0');
  assert.equal(s.format(s.fromQt(0xa7, META | SHIFT, 12)), 'SUPER + SHIFT + 3');
  assert.equal(s.format(s.fromQt(0x3d, CTRL, 21)), 'CTRL + EQUAL');
  assert.equal(s.fromQt(0xdf, META, 20), null);
});

test('binds of other submaps do not count as conflicts', () => {
  const c = s.parse('SUPER + D');
  const inSubmap = {...bind(64, 'D', 'Resize'), submap: 'resize', submap_universal: false};
  assert.deepEqual(s.plan([inSubmap], [want(c, OWN)], [OWN]).bind.length, 1);
  const universal = {...bind(64, 'D', 'Everywhere'), submap: 'resize', submap_universal: 'true'};
  assert.deepEqual(s.plan([universal], [want(c, OWN)], [OWN]).conflicts, [{keys: 'SUPER + D', owners: ['Everywhere'], description: OWN}]);
});

test('the capture submap keeps an escape hatch and releases only itself', () => {
  assert.equal(s.captureLua(), 'hl.define_submap("romarchy-shortcut", function() hl.bind("SUPER + CTRL + ALT + ESCAPE", hl.dsp.submap("reset")) end) hl.dispatch(hl.dsp.submap("romarchy-shortcut"))');
  assert.equal(s.releaseLua(), 'if hl.get_current_submap() == "romarchy-shortcut" then hl.dispatch(hl.dsp.submap("reset")) end');
});

test('plan binds a free key once and reports a taken one', () => {
  const c = s.parse('SUPER + D');
  const item = want(c, OWN);
  assert.deepEqual(s.plan([], [item], [OWN]), {bind: [item], unbind: [], conflicts: [], bound: []});
  assert.deepEqual(s.plan([bind(64, 'D', OWN)], [item], [OWN]), {bind: [], unbind: [], conflicts: [], bound: [OWN]});
  assert.deepEqual(s.plan([bind(64, 'D', 'Window overview')], [item], [OWN]),
    {bind: [], unbind: [], conflicts: [{keys: 'SUPER + D', owners: ['Window overview'], description: OWN}], bound: []});
});

test('plan removes own binds on old keys but never a shared key', () => {
  const c = s.parse('SUPER + D');
  const binds = [bind(65, 'D', OWN), bind(64, 'E', OWN), bind(64, 'E', 'Editor'), bind(65, 'D', OWN)];
  assert.deepEqual(s.plan(binds, [want(c, OWN)], [OWN]).unbind, ['SUPER + SHIFT + D']);
  assert.deepEqual(s.plan([bind(64, 'D', OWN)], [], [OWN]), {bind: [], unbind: ['SUPER + D'], conflicts: [], bound: []});
});

test('a bind set binds the free keys and names the taken ones', () => {
  const SET = ['Switch to workspace 1 · x', 'Move window to workspace 1 · x'];
  const desired = [want(s.parse('SUPER + KP_1'), SET[0]), want(s.parse('SUPER + SHIFT + KP_1'), SET[1])];
  const binds = [bind(65, 'KP_1', 'Move window to workspace 1')];
  const p = s.plan(binds, desired, [OWN, ...SET]);
  assert.deepEqual(p.bind.map(d => d.description), [SET[0]]);
  assert.deepEqual(p.conflicts, [{keys: 'SUPER + SHIFT + KP_1', owners: ['Move window to workspace 1'], description: 'Move window to workspace 1 · x'}]);
  assert.deepEqual(s.plan([bind(64, 'KP_1', SET[0])], [], [OWN, ...SET]).unbind, ['SUPER + KP_1']);
});

test('Lua calls quote every string', () => {
  const c = s.parse('SUPER + D');
  assert.equal(s.bindLua(c, s.execLua('omarchy-shell shell toggle "x"'), 'A\\B'),
    'hl.bind("SUPER + D", hl.dsp.exec_cmd("omarchy-shell shell toggle \\"x\\""), {description = "A\\\\B"})');
  assert.equal(s.unbindLua(c), 'hl.unbind("SUPER + D")');
  assert.equal(s.bindLua(null, 'x', 'y'), '');
  assert.equal(s.bindLua(c, '', 'y'), '');
  assert.equal(s.quote('a\nb'), '"a\\nb"');
});

test('the guarded unbind checks ownership before it unbinds', () => {
  const cmd = s.guardedUnbind(s.parse('SUPER + KP_1'), [OWN, 'Other own']);
  assert.equal(cmd[0], 'python3');
  assert.deepEqual(cmd.slice(3, 7), ['64', 'KP_1', JSON.stringify([OWN, 'Other own']), 'hl.unbind("SUPER + code:87")']);
  assert.equal(JSON.parse(cmd[7])['87'], 'KP_1');
  assert.deepEqual(s.guardedUnbind(null, OWN), []);
});

test('digits bind by key code so Shift + digit works on every layout', () => {
  assert.equal(s.hyprCombo(s.parse('SUPER + SHIFT + 1')), 'SUPER + SHIFT + code:10');
  assert.equal(s.hyprCombo(s.parse('SUPER + 0')), 'SUPER + code:19');
  assert.equal(s.unbindLua(s.parse('SUPER + 5')), 'hl.unbind("SUPER + code:14")');
  assert.equal(s.hyprCombo(s.parse('SUPER + SHIFT + ALT + KP_0')), 'SUPER + ALT + SHIFT + code:90');
  assert.equal(s.format(s.fromQt(0x31, 0x10000000 | 0x20000000, 87)), 'SUPER + KP_1');
});

const PLAIN = `bindd
\tmodmask: 65
\tsubmap: 
\tkey: SUPER + SHIFT + code:10
\tkeycode: 0
\tcatchall: false
\tdescription: Move window to workspace 1
\tdispatcher: __lua
\targ: 119

bindd
\tmodmask: 64
\tsubmap: 
\tkey: D
\tkeycode: 0
\tdescription: Super-D · romarchy.super-d

bind
\tmodmask: 0
\tsubmap: resize
\tkey: l
\tdescription: 
`;

test('plain hyprctl output yields keys that the JSON leaves empty', () => {
  const binds = s.parsePlain(PLAIN);
  assert.deepEqual(binds.map(b => [b.modmask, b.key, b.submap, b.description]), [
    [65, '1', '', 'Move window to workspace 1'], [64, 'D', '', OWN], [0, 'L', 'resize', '']]);
  assert.deepEqual(s.plan(binds, [want(s.parse('SUPER + SHIFT + 1'), OWN)], [OWN]).conflicts,
    [{keys: 'SUPER + SHIFT + 1', owners: ['Move window to workspace 1'], description: OWN}]);
  assert.deepEqual(s.plan(binds, [want(s.parse('SUPER + D'), OWN)], [OWN]).bound, [OWN]);
});

test('stored state falls back to undecided when it is broken', () => {
  assert.deepEqual(s.cleanState({status: 'on', keys: 'super + d', set: 'on'}), {status: 'on', keys: 'SUPER + D', set: 'on'});
  assert.deepEqual(s.cleanState({status: 'off'}), {status: 'off', keys: '', set: 'undecided'});
  assert.deepEqual(s.cleanState({status: 'on', keys: 'nope', set: 'maybe'}), {status: 'undecided', keys: '', set: 'undecided'});
  assert.deepEqual(s.cleanState(null), {status: 'undecided', keys: '', set: 'undecided'});
});

test('both languages carry the same texts and placeholders', () => {
  assert.deepEqual(Object.keys(t.catalog.de).sort(), Object.keys(t.catalog.en).sort());
  for (const key of Object.keys(t.catalog.en)) {
    const holes = text => (text.match(/\{\w+\}/g) || []).sort();
    assert.deepEqual(holes(t.catalog.de[key]), holes(t.catalog.en[key]), key);
  }
  assert.equal(t.text('de', 'use', {keys: 'Super + D'}), 'Super + D verwenden');
  assert.equal(t.text('fr', 'none'), 'No shortcut');
});

test('a key serves one action, the first one wins', () => {
  const c = s.parse('SUPER + D');
  const p = s.plan([], [want(c, OWN), want(c, 'Other · x')], [OWN, 'Other · x']);
  assert.deepEqual(p.bind.map((b) => b.description), [OWN]);
  assert.deepEqual(p.conflicts, [{keys: 'SUPER + D', owners: [OWN], description: 'Other · x'}]);
});

test('a leftover action on a wanted key goes first and the wanted one follows', () => {
  const c = s.parse('SUPER + D');
  const own = [OWN, 'Other · x'];
  const both = [bind(64, 'D', OWN), bind(64, 'D', 'Other · x')];
  assert.deepEqual(s.plan(both, [want(c, OWN)], own), {bind: [], unbind: ['SUPER + D'], conflicts: [], bound: []});
  assert.deepEqual(s.plan([], [want(c, OWN)], own).bind.length, 1);
});
