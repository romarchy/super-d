const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const test = require('node:test');
const s = require('./shortcut.js');
const t = require('./texts.js');

const OWN = 'Super-D · romarchy.super-d';
const want = (combo, description) => ({combo, description, dispatcher: 'hl.dsp.no_op()'});
const ME = {plugin: 'romarchy.super-d', token: 5};
const held = item => s.format(item.combo) + '|' + item.description;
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
  const inSubmap = {...bind(64, 'D', 'Resize'), submap: 'resize', universal: false};
  assert.deepEqual(s.plan([inSubmap], [want(c, OWN)], [OWN]).bind.length, 1);
  const universal = {...bind(64, 'D', 'Everywhere'), submap: 'resize', universal: true};
  assert.deepEqual(s.plan([universal], [want(c, OWN)], [OWN]).conflicts, [{keys: 'SUPER + D', owners: ['Everywhere'], description: OWN}]);
});

test('the capture submap keeps an escape hatch and releases only itself', () => {
  assert.ok(s.captureLua(ME).includes('hl.define_submap("romarchy-shortcut", function() hl.bind("SUPER + CTRL + ALT + ESCAPE", hl.dsp.submap("reset")) end)'));
  assert.deepEqual(['ok\n', 'error: x: capture held', '', 'no socket'].map(s.submapResult), ['free', 'held', 'unknown', 'unknown']);
});

test('plan binds a free key once and reports a taken one', () => {
  const c = s.parse('SUPER + D');
  const item = want(c, OWN);
  assert.deepEqual(s.plan([], [item], [OWN]), {bind: [item], unbind: [], conflicts: [], bound: []});
  assert.deepEqual(s.plan([bind(64, 'D', OWN)], [item], [OWN]), {bind: [], unbind: [], conflicts: [], bound: [OWN]});
  assert.deepEqual(s.plan([bind(64, 'D', 'Window overview')], [item], [OWN]),
    {bind: [], unbind: [], conflicts: [{keys: 'SUPER + D', owners: ['Window overview'], description: OWN}], bound: []});
});

test('plan removes every own bind on an old key and leaves foreign ones out', () => {
  const c = s.parse('SUPER + D');
  const binds = [bind(65, 'D', OWN), bind(64, 'E', OWN), bind(64, 'E', 'Editor'), bind(65, 'D', OWN)];
  assert.deepEqual(s.plan(binds, [want(c, OWN)], [OWN]).unbind.map(held), ['SUPER + SHIFT + D|' + OWN, 'SUPER + E|' + OWN]);
  assert.deepEqual(s.plan([bind(64, 'D', OWN)], [], [OWN]), {bind: [], unbind: [{combo: c, description: OWN}], conflicts: [], bound: []});
});

test('an own bind gives way to a foreign one and a doubled one is replaced', () => {
  const c = s.parse('SUPER + Y');
  const own = {...bind(64, 'Y', OWN), names: ['Y']};
  const foreign = {...bind(64, '', 'Foreign'), names: ['Y']};
  assert.deepEqual(s.plan([own, foreign], [want(c, OWN)], [OWN]),
    {bind: [], unbind: [{combo: c, description: OWN}], conflicts: [{keys: 'SUPER + Y', owners: ['Foreign'], description: OWN}], bound: []});
  assert.deepEqual(s.plan([own, own], [want(c, OWN)], [OWN]), {bind: [], unbind: [{combo: c, description: OWN}], conflicts: [], bound: []});
});

test('a bind set binds the free keys and names the taken ones', () => {
  const SET = ['Switch to workspace 1 · x', 'Move window to workspace 1 · x'];
  const desired = [want(s.parse('SUPER + KP_1'), SET[0]), want(s.parse('SUPER + SHIFT + KP_1'), SET[1])];
  const binds = [bind(65, 'KP_1', 'Move window to workspace 1')];
  const p = s.plan(binds, desired, [OWN, ...SET]);
  assert.deepEqual(p.bind.map(d => d.description), [SET[0]]);
  assert.deepEqual(p.conflicts, [{keys: 'SUPER + SHIFT + KP_1', owners: ['Move window to workspace 1'], description: 'Move window to workspace 1 · x'}]);
  assert.deepEqual(s.plan([bind(64, 'KP_1', SET[0])], [], [OWN, ...SET]).unbind.map(held), ['SUPER + KP_1|' + SET[0]]);
});

test('Lua calls quote every string', () => {
  const c = s.parse('SUPER + D');
  assert.equal(s.bindLua(c, s.execLua('omarchy-shell shell toggle "x"'), 'A\\B'),
    's.binds["A\\\\B\\nSUPER + D"] = s.binds["A\\\\B\\nSUPER + D"] or {} table.insert(s.binds["A\\\\B\\nSUPER + D"], hl.bind("SUPER + D", hl.dsp.exec_cmd("omarchy-shell shell toggle \\"x\\""), {description = "A\\\\B"}))');
  assert.equal(s.unbindLua(c), 'hl.unbind("SUPER + D")');
  assert.equal(s.bindLua(null, 'x', 'y'), '');
  assert.equal(s.bindLua(c, '', 'y'), '');
  assert.equal(s.quote('a\nb'), '"a\\nb"');
});

const made = [];
process.on('exit', () => made.forEach(dir => fs.rmSync(dir, {recursive: true, force: true})));
const folder = () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shortcut-'));
  made.push(dir);
  return dir;
};
const desktop = (binds, options = {}) => {
  const dir = folder();
  fs.writeFileSync(path.join(dir, 'binds.json'), JSON.stringify(binds.map(b => ({submap: '', submap_universal: 'false', key: '', keycode: 0, ...b}))));
  fs.writeFileSync(path.join(dir, 'options.json'), JSON.stringify({kb_layout: 'us', ...options}));
  fs.writeFileSync(path.join(dir, 'hyprctl'), `#!/usr/bin/python3 -I
import json, os, re, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
if args[0] == "binds": print(open(here + "/binds.json").read())
elif args[0] == "devices": print(open(here + "/options.json").read())
elif args[0] == "getoption":
    value = json.load(open(here + "/options.json")).get(args[1].split(":")[1], "")
    if value == "fails": sys.exit(1)
    print(json.dumps({"bool" if isinstance(value, bool) else "str": value}))
elif args[0] == "eval":
    open(here + "/eval.log", "a").write(args[1] + "\\n")
    print("ok")
    if ("b:remove()" in args[1] and os.path.exists(here + "/handles")) or "hl.unbind" in args[1]:
        binds = json.load(open(here + "/binds.json"))
        json.dump([b for b in binds if b["description"] != "Super-D · romarchy.super-d"], open(here + "/binds.json", "w"))
`, {mode: 0o755});
  const run = command => {
    const out = spawnSync(command[0], command.slice(1), {encoding: 'utf8', env: {...process.env, PATH: dir + ':/usr/bin'}});
    assert.equal(out.status, 0, out.stderr);
    return out.stdout;
  };
  const log = () => fs.existsSync(path.join(dir, 'eval.log')) ? fs.readFileSync(path.join(dir, 'eval.log'), 'utf8') : '';
  return {dir, run, log, read: () => s.parseBinds(run(s.readCommand(ME)))};
};
const taken = (binds, keys) => s.others(binds, s.parse(keys), [OWN]).map(b => b.description);

test('binds on key codes block the key that sits there on the active layout', () => {
  const binds = [{modmask: 64, keycode: 49, description: 'Console'}, {modmask: 64, keycode: 30, description: 'Code U'},
    {modmask: 64, keycode: 29, description: 'Code 29'}, {modmask: 64, keycode: 20, description: 'Code 20'}];
  const us = desktop(binds).read();
  assert.deepEqual([taken(us, 'SUPER + GRAVE'), taken(us, 'SUPER + U'), taken(us, 'SUPER + Y'), taken(us, 'SUPER + Z'), taken(us, 'SUPER + MINUS')],
    [['Console'], ['Code U'], ['Code 29'], [], ['Code 20']]);
  const de = desktop(binds, {kb_layout: 'de'}).read();
  assert.deepEqual([taken(de, 'SUPER + GRAVE'), taken(de, 'SUPER + U'), taken(de, 'SUPER + Y'), taken(de, 'SUPER + Z'), taken(de, 'SUPER + MINUS')],
    [[], ['Code U'], [], ['Code 29'], []]);
});

test('binds on symbols block the same key under another name', () => {
  const binds = [{modmask: 64, key: 'Page_Up', description: 'Page'}, {modmask: 64, key: 'KP_Home', description: 'Pad'},
    {modmask: 64, key: 'ampersand', description: 'And'}, {modmask: 64, key: 'comma', description: 'Comma'}];
  const fr = desktop(binds, {kb_layout: 'fr'}).read();
  assert.deepEqual([taken(fr, 'SUPER + PRIOR'), taken(fr, 'SUPER + KP_7'), taken(fr, 'SUPER + 1'), taken(fr, 'SUPER + COMMA')], [['Page'], ['Pad'], ['And'], ['Comma']]);
});

test('the layout of the main keyboard counts when Hyprland resolves binds by symbol', () => {
  const keyboards = [{main: true, layout: 'us,de', variant: '', options: '', active_layout_index: 1}];
  const binds = [{modmask: 64, keycode: 29, description: 'Code 29'}];
  assert.deepEqual(taken(desktop(binds, {kb_layout: 'us,de', resolve_binds_by_sym: true, keyboards}).read(), 'SUPER + Z'), ['Code 29']);
  assert.deepEqual(taken(desktop(binds, {kb_layout: 'us,de', keyboards}).read(), 'SUPER + Y'), ['Code 29']);
});

test('an unknown layout counts as us, a failed query as a failed read', () => {
  const binds = [{modmask: 64, keycode: 29, description: 'Code 29'}];
  assert.deepEqual(taken(desktop(binds, {kb_layout: 'no-such-layout'}).read(), 'SUPER + Y'), ['Code 29']);
  const command = s.readCommand(ME);
  for (const name of ['kb_layout', 'resolve_binds_by_sym'])
    assert.notEqual(spawnSync(command[0], command.slice(1), {env: {...process.env, PATH: desktop(binds, {[name]: 'fails'}).dir + ':/usr/bin'}}).status, 0);
});

test('reading keeps submaps apart and marks universal binds', () => {
  const binds = desktop([{modmask: 64, key: 'D', submap: 'resize', submap_universal: 'true', description: 'Everywhere'},
    {modmask: 64, key: 'E', submap: 'resize', description: 'Resize'}, {modmask: 65, keycode: 10, description: 'Move "it"'}]).read();
  assert.deepEqual(binds.map(b => [b.key, b.submap, b.universal, b.description]),
    [['D', 'resize', true, 'Everywhere'], ['E', 'resize', false, 'Resize'], ['1', '', false, 'Move "it"']]);
  assert.deepEqual([taken(binds, 'SUPER + D'), taken(binds, 'SUPER + E'), taken(binds, 'SUPER + SHIFT + 1')], [['Everywhere'], [], ['Move "it"']]);
});

test('unreadable output is no empty list', () => {
  assert.equal(s.parseBinds(''), null);
  assert.equal(s.parseBinds('{}'), null);
  assert.deepEqual(s.parseBinds('[]'), []);
  const box = desktop([]);
  fs.writeFileSync(path.join(box.dir, 'binds.json'), 'no socket');
  const command = s.readCommand(ME);
  assert.notEqual(spawnSync(command[0], command.slice(1), {env: {...process.env, PATH: box.dir + ':/usr/bin'}}).status, 0);
});

test('removal takes the own bind and unbinds a key only when nobody else holds it', () => {
  const items = [{combo: s.parse('SUPER + KP_1'), description: OWN}];
  const own = {modmask: 64, keycode: 87, description: OWN};
  const remove = (binds, handles) => {
    const box = desktop(binds);
    if (handles) fs.writeFileSync(path.join(box.dir, 'handles'), OWN);
    const command = s.guardedUnbind(items, [OWN], ME);
    const status = spawnSync(command[0], command.slice(1), {env: {...process.env, PATH: box.dir + ':/usr/bin'}}).status;
    return [status, box.log().includes('b:remove()'), box.log().includes('hl.unbind("SUPER + code:87")')];
  };
  assert.deepEqual(remove([own], true), [0, true, false]);
  assert.deepEqual(remove([own], false), [0, true, true]);
  assert.deepEqual(remove([own, {...own, description: 'Foreign'}], false), [1, true, false]);
  assert.deepEqual(remove([own, {...own, description: 'Resize', submap: 'resize'}], false), [1, true, false]);
  assert.deepEqual(remove([{...own, description: 'Foreign'}], false), [0, false, false]);
  assert.deepEqual(s.guardedUnbind([{combo: null, description: OWN}], OWN, ME), []);
});

test('saving replaces the file in one step and reports a failure', () => {
  const dir = folder();
  const save = target => { const c = s.saveCommand(target, 'a.b.json', '{"keys":"SUPER + \'D\'"}'); return spawnSync(c[0], c.slice(1)).status; };
  assert.equal(save(path.join(dir, 'new')), 0);
  assert.equal(fs.readFileSync(path.join(dir, 'new/a.b.json'), 'utf8'), '{"keys":"SUPER + \'D\'"}\n');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'new')), ['a.b.json']);
  fs.writeFileSync(path.join(dir, 'file'), '');
  assert.notEqual(save(path.join(dir, 'file')), 0);
});

test('digits bind by key code so Shift + digit works on every layout', () => {
  assert.equal(s.hyprCombo(s.parse('SUPER + SHIFT + 1')), 'SUPER + SHIFT + code:10');
  assert.equal(s.hyprCombo(s.parse('SUPER + 0')), 'SUPER + code:19');
  assert.equal(s.unbindLua(s.parse('SUPER + 5')), 'hl.unbind("SUPER + code:14")');
  assert.equal(s.hyprCombo(s.parse('SUPER + SHIFT + ALT + KP_0')), 'SUPER + ALT + SHIFT + code:90');
  assert.equal(s.format(s.fromQt(0x31, 0x10000000 | 0x20000000, 87)), 'SUPER + KP_1');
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
  assert.deepEqual(s.plan(both, [want(c, OWN)], own), {bind: [], unbind: [{combo: c, description: 'Other · x'}], conflicts: [], bound: []});
  assert.deepEqual(s.plan([], [want(c, OWN)], own).bind.length, 1);
});

test("theme colors never use the short name that QtQuick also exports", () => {
  const source = require("node:fs").readFileSync(require("node:path").join(__dirname, "Shortcut.qml"), "utf8")
  assert.deepEqual(source.match(/(^|[^.\w])Color\.\w+/gm), null)
  assert.match(source, /^import qs\.Commons as Commons$/m)
})
