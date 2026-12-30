const assert = require('node:assert/strict');
const test = require('node:test');
const w = require('../plugin/Windows.js');

const client = (address, ws, cls, title, extra = {}) => ({
  address, mapped: true, class: cls, title, at: [0, 0], focusHistoryID: -1,
  workspace: typeof ws === 'number' ? {id: ws, name: String(ws)} : ws, ...extra,
});

test('pretty class keeps the last segment of reverse-DNS ids', () => {
  assert.equal(w.prettyClass('com.mitchellh.ghostty'), 'Ghostty');
  assert.equal(w.prettyClass('md.obsidian.Obsidian'), 'Obsidian');
  assert.equal(w.prettyClass('brave-browser'), 'Brave browser');
  assert.equal(w.prettyClass(''), 'Window');
});

test('normalize drops unmapped and empty windows and uses the resolver', () => {
  const records = w.normalize([
    client('0x1', 1, 'firefox', 'Docs'),
    client('0x2', 1, 'firefox', 'Hidden', {mapped: false}),
    client('0x3', 1, '', ''),
  ], cls => ({name: 'Firefox', icon: 'file:///firefox.png'}));
  assert.deepEqual(records.map(r => [r.address, r.app, r.icon]), [['0x1', 'Firefox', 'file:///firefox.png']]);
});

test('groups order numbered, then named, then special workspaces', () => {
  const records = w.normalize([
    client('0xa', {id: -98, name: 'special:scratchpad'}, 'kitty', 'scratch'),
    client('0xb', {id: -1337, name: 'notes'}, 'firefox', 'focus'),
    client('0xc', 10, 'firefox', 'ten'),
    client('0xd', 2, 'firefox', 'two'),
  ]);
  const groups = w.group(records, 2);
  assert.deepEqual(groups.map(g => g.badge), ['2', '10', 'notes', 'S']);
  assert.deepEqual(groups.map(g => g.selector), ['2', '10', 'name:notes', '']);
  assert.equal(groups[3].label, 'Scratchpad');
  assert.equal(groups[0].current, true);
  assert.equal(groups[3].special, true);
});

test('windows inside a workspace follow their screen position', () => {
  const records = w.normalize([
    client('0x2', 1, 'b', 'right', {at: [900, 0]}),
    client('0x1', 1, 'a', 'left', {at: [10, 0]}),
  ]);
  assert.deepEqual(w.group(records, 1)[0].windows.map(x => x.title), ['left', 'right']);
});

test('a window group stays together with the window in view on top', () => {
  const grouped = ['0x1', '0x2', '0x3'];
  const records = w.normalize([
    client('0x1', 1, 'ghostty', 'one', {at: [10, 0], grouped, focusHistoryID: 2}),
    client('0x4', 1, 'firefox', 'between', {at: [10, 0], focusHistoryID: 0}),
    client('0x2', 1, 'ghostty', 'two', {at: [10, 0], grouped, visible: true, focusHistoryID: 3}),
    client('0x3', 1, 'ghostty', 'three', {at: [10, 0], grouped, focusHistoryID: 1}),
    client('0x5', 1, 'zed', 'right', {at: [900, 0]}),
  ]);
  const windows = w.group(records, 1)[0].windows;
  assert.deepEqual(windows.map(x => [x.title, x.stack, x.front]), [
    ['between', '', false], ['two', 'first', true], ['one', 'middle', false], ['three', 'last', false], ['right', '', false]]);
});

test('a group on a hidden workspace puts its last focused window on top', () => {
  const grouped = ['0x1', '0x2'];
  const records = w.normalize([
    client('0x1', 2, 'ghostty', 'one', {grouped, focusHistoryID: 5}),
    client('0x2', 2, 'ghostty', 'two', {grouped, focusHistoryID: 1}),
  ]);
  assert.deepEqual(w.group(records, 1)[0].windows.map(x => [x.title, x.stack]), [['two', 'first'], ['one', 'last']]);
});

test('a group with one window left after the filter draws no bracket', () => {
  const grouped = ['0x1', '0x2', 'bad'];
  const records = w.normalize([
    client('0x1', 1, 'ghostty', 'alpha', {grouped}),
    client('0x2', 1, 'ghostty', 'beta', {grouped}),
  ]);
  assert.deepEqual(records[0].members, ['0x1', '0x2']);
  const windows = w.group(w.filter(records, 'alpha'), 1)[0].windows;
  assert.deepEqual(windows.map(x => [x.title, x.stack]), [['alpha', '']]);
});

test('filter needs every token in app, class, title, or workspace', () => {
  const records = w.normalize([
    client('0x1', 1, 'com.mitchellh.ghostty', 'dev@server: ~'),
    client('0x2', 2, 'brave-browser', 'Wayland remote desktop'),
  ]);
  assert.deepEqual(w.filter(records, 'ghostty server').map(r => r.address), ['0x1']);
  assert.deepEqual(w.filter(records, 'WAYLAND').map(r => r.address), ['0x2']);
  assert.equal(w.filter(records, '  ').length, 2);
});

test('initial cursor prefers the previously focused window', () => {
  const records = w.normalize([
    client('0x1', 1, 'a', 'a', {focusHistoryID: 0}),
    client('0x2', 1, 'b', 'b', {focusHistoryID: 1}),
  ]);
  assert.equal(w.initialAddress(records), '0x2');
  assert.equal(w.initialAddress(records.slice(0, 1)), '0x1');
  assert.equal(w.initialAddress([]), '');
});

test('numpad layout puts 7 8 9 on top and 0 S at the bottom, other workspaces below', () => {
  const records = w.normalize([
    client('0x1', 7, 'a', 'seven'), client('0x2', 10, 'a', 'ten'), client('0x3', 1, 'a', 'one'),
    client('0x4', {id: -98, name: 'special:scratchpad'}, 'a', 'scratch'),
    client('0x5', {id: -1337, name: 'notes'}, 'a', 'notes'),
    client('0x6', 12, 'a', 'twelve'), client('0x7', {id: -97, name: 'special:magic'}, 'a', 'magic'),
  ]);
  const rows = w.layout(w.group(records, 1));
  assert.deepEqual(rows.slice(0, 4).map(r => r.map(c => c.slot)), [['7', '8', '9'], ['4', '5', '6'], ['1', '2', '3'], ['0', 'S']]);
  assert.deepEqual(rows.slice(0, 4).map(r => r.map(c => c.group ? c.group.windows[0].title : '')),
    [['seven', '', ''], ['', '', ''], ['one', '', ''], ['ten', 'scratch']]);
  assert.deepEqual(rows[4].map(c => [c.slot, c.extra]), [['12', true], ['notes', true], ['S', true]]);
  assert.equal(w.slotSelector('0'), '10');
  assert.equal(w.slotSelector('S'), '');
  assert.deepEqual(w.ordered(rows).map(g => g.windows[0].title), ['seven', 'one', 'ten', 'scratch', 'twelve', 'notes', 'magic']);
});

test('a numpad slot selects the most recently focused window there, then cycles', () => {
  const records = w.normalize([
    client('0x1', 5, 'a', 'a', {at: [0, 0], focusHistoryID: 4}),
    client('0x2', 5, 'b', 'b', {at: [1, 0], focusHistoryID: 2}),
  ]);
  const rows = w.layout(w.group(records, 1));
  assert.equal(w.slotAddress(rows, '5'), '0x2');
  assert.equal(w.slotAddress(rows, '6'), '');
  assert.equal(w.slotAddress(rows, '5', '0x2'), '0x1');
  assert.equal(w.slotAddress(rows, '5', '0x1'), '0x2');
});

function grid() {
  const records = w.normalize([
    client('a1', 7, 'x', 'a1', {at: [0, 0]}), client('a2', 7, 'x', 'a2', {at: [1, 0]}),
    client('c1', 9, 'x', 'c1'),
    client('d1', 4, 'x', 'd1', {at: [0, 0]}), client('d2', 4, 'x', 'd2', {at: [1, 0]}),
    client('e1', 5, 'x', 'e1'), client('f1', 3, 'x', 'f1'),
  ]);
  return w.layout(w.group(records, 1));
}

test('arrow keys walk tiles and skip empty numpad slots', () => {
  const g = grid();
  assert.equal(w.navigate(g, 'a1', 'down'), 'a2');
  assert.equal(w.navigate(g, 'a2', 'down'), 'd1');
  assert.equal(w.navigate(g, 'd1', 'up'), 'a2');
  assert.equal(w.navigate(g, 'a2', 'right'), 'c1');
  assert.equal(w.navigate(g, 'c1', 'left'), 'a1');
  assert.equal(w.navigate(g, 'c1', 'right'), 'c1');
  assert.equal(w.navigate(g, 'a1', 'up'), 'a1');
  assert.equal(w.navigate(g, 'c1', 'down'), 'e1');
  assert.equal(w.navigate(g, 'e1', 'down'), 'f1');
  assert.equal(w.navigate(g, 'f1', 'up'), 'e1');
});

test('tab order wraps and unknown cursors start at the first window', () => {
  const g = grid();
  assert.equal(w.navigate(g, 'f1', 'next'), 'a1');
  assert.equal(w.navigate(g, 'a1', 'prev'), 'f1');
  assert.equal(w.navigate(g, 'gone', 'down'), 'a1');
  assert.equal(w.navigate(w.layout([]), 'a1', 'down'), '');
});

test('closing moves the cursor to the next window, else the previous', () => {
  const g = grid();
  assert.equal(w.neighbor(g, 'a2'), 'c1');
  assert.equal(w.neighbor(g, 'f1'), 'e1');
  assert.equal(w.neighbor(g, 'gone'), '');
});

const session = (browser, selected, titles) => ({browser, selected,
  tabs: titles.map(t => ({title: t, url: 'https://example.org/' + t, icon: '', pinned: false}))});

test('browser windows get the tabs of the session whose tab matches the title', () => {
  const records = w.normalize([
    client('0x1', 1, 'brave-browser', 'GitHub - Brave'),
    client('0x2', 2, 'brave-browser', 'YouTube - Brave'),
    client('0x3', 3, 'com.mitchellh.ghostty', 'GitHub'),
  ]);
  w.attachTabs(records, [session('brave-browser', 0, ['Mail', 'YouTube']), session('brave-browser', 1, ['Docs', 'GitHub'])]);
  assert.deepEqual(records[0].tabs.map(t => t.title), ['Docs', 'GitHub']);
  assert.equal(records[0].activeTab, 1);
  assert.equal(records[1].activeTab, 1);
  assert.equal(records[1].tabs[1].active, true);
  assert.equal(records[1].tabs[0].active, false);
  assert.deepEqual(records[2].tabs, []);
});

test('filter finds windows by a tab and remembers which tab matched', () => {
  const records = w.attachTabs(w.normalize([client('0x1', 1, 'brave-browser', 'Mail - Brave')]),
    [session('brave-browser', 0, ['Mail', 'Godot docs'])]);
  assert.equal(w.filter(records, 'godot')[0].hit, 1);
  assert.equal(w.filter(records, 'brave godot')[0].hit, 1);
  assert.equal(w.filter(records, 'mail')[0].hit, -1);
  assert.equal(w.filter(records, 'zzz').length, 0);
});

test('visible tabs keep the active and matching tab when the list is cut', () => {
  const tabs = Array.from({length: 20}, (_, k) => ({index: k}));
  const cut = w.visibleTabs(tabs, 5, [15, 2, 18]);
  assert.deepEqual(cut.tabs.map(t => t.index), [0, 1, 2, 15, 18]);
  assert.equal(cut.more, 15);
  assert.equal(w.visibleTabs(tabs.slice(0, 3), 5, [1]).more, 0);
});

test('monitor grids use physical ownership and monitor-local digits', () => {
  const monitor = {id: 7, name: 'HDMI-A-1', description: 'Acme Pen serial'};
  const raw = '0\tDP-3\tAcme View 27\n2\tHDMI-A-1\tAcme Pen serial\n';
  const block = w.monitorBlock(raw, monitor);
  assert.equal(block, 2);
  const records = w.normalize([
    client('0xa', 1, 'a', 'main', {monitor: 1}),
    client('0xb', 21, 'b', 'pen', {monitor: 7}),
    client('0xc', 30, 'b', 'pen zero', {monitor: 7}),
    client('0xd', 5, 'c', 'Guest workspace', {monitor: 7}),
  ]);
  const groups = w.group(w.onMonitor(records, monitor), 21);
  const rows = w.layout(groups, block * 10);
  assert.equal(rows[2][0].group.windows[0].address, '0xb');
  assert.equal(rows[3][0].group.windows[0].address, '0xc');
  assert.equal(rows[2][0].group.selector, '21');
  assert.equal(rows[4][0].group.windows[0].address, '0xd');
  assert.equal(w.onMonitor(records, {...monitor, disabled: true}).length, 0);
  assert.equal(w.monitorBlock(raw, {...monitor, description: 'Different panel'}), undefined);
  assert.equal(w.monitorBlock('3\tHEADLESS-1\tHEADLESS-1\n', {name: 'HEADLESS-1', description: ''}), 3);
  const twins = '0\tDP-1\tAcme View\n1\tDP-2\tAcme View #2\n';
  assert.equal(w.monitorBlock(twins, {name: 'DP-1', description: 'Acme View'}), 0);
  assert.equal(w.monitorBlock(twins, {name: 'DP-2', description: 'Acme View'}), 1);
});

const moving = () => w.group(w.normalize([
  client('0x1', 21, 'kitty', 'block'),
  client('0x2', 30, 'kitty', 'ten'),
  client('0x3', 3, 'kitty', 'foreign'),
  client('0x4', {id: -98, name: 'special:scratchpad'}, 'kitty', 'pad'),
  client('0x5', {id: -97, name: 'special:minimized'}, 'kitty', 'min'),
]), 21);

test('block base follows the connector and survives bad state', () => {
  const state = '0\tHDMI-A-1\tTV\n0\t\tAcme View 27\n1\t\tPanel\n2\tFALLBACK\tFALLBACK\n';
  assert.equal(w.blockBase(state, 'HDMI-A-1'), 0);
  assert.equal(w.blockBase(state, 'FALLBACK'), 20);
  assert.equal(w.blockBase(state, 'DP-9'), 0);
  assert.equal(w.blockBase(state, ''), 0);
  assert.equal(w.blockBase('garbage\tFALLBACK\tx', 'FALLBACK'), 0);
  assert.equal(w.blockBase(undefined, 'HDMI-A-1'), 0);
});

test('slots are relative to the block of the focused monitor', () => {
  const rows = w.layout(moving(), 20);
  assert.equal(w.findCell(rows, '1').group.id, 21);
  assert.equal(w.findCell(rows, '0').group.id, 30);
  assert.equal(w.findCell(rows, '3').group, null);
  assert.equal(w.cellTarget(w.findCell(rows, '3'), 20), '23');
  assert.ok(rows.flat().some(c => c.extra && c.group.id === 3));
});

test('block zero keeps absolute slots', () => {
  assert.equal(w.slotSelector('1'), '1');
  assert.equal(w.slotSelector('0'), '10');
  assert.equal(w.slotSelector('0', 10), '20');
  assert.equal(w.slotSelector('S', 10), '');
});

test('move targets cover filled, empty, and special tiles', () => {
  const rows = w.layout(moving(), 0);
  assert.equal(w.cellTarget(w.findCell(rows, '3'), 0), '3');
  assert.equal(w.cellTarget(w.findCell(rows, '7'), 0), '7');
  assert.equal(w.cellTarget(w.findCell(rows, 'S'), 0), 'special:scratchpad');
  assert.equal(w.cellTarget({slot: 'S', group: null}, 0), 'special:scratchpad');
  assert.equal(w.cellTarget(null, 0), '');
  assert.equal(w.findCell(rows, 'nope'), null);
});

test('a move to the same workspace or no target is refused', () => {
  const win = w.find(moving(), '0x3');
  assert.equal(w.moveAllowed(win, '4'), true);
  assert.equal(w.moveAllowed(win, '3'), false);
  assert.equal(w.moveAllowed(win, ''), false);
  assert.equal(w.moveAllowed(null, '4'), false);
  const pad = w.find(moving(), '0x4');
  assert.equal(w.moveAllowed(pad, 'special:scratchpad'), false);
  assert.equal(w.moveAllowed(pad, '1'), true);
});

test('destination rejects unsafe special names and negative ids', () => {
  assert.equal(w.destination(-98, 'special:scratchpad'), 'special:scratchpad');
  assert.equal(w.destination(-98, 'special:a"b'), '');
  assert.equal(w.destination(-98, 'special'), '');
  assert.equal(w.destination(4, '4'), '4');
  assert.equal(w.destination(-1337, 'notes'), 'name:notes');
  assert.equal(w.destination(-1337, 'a b'), '');
});

test('minimized windows are recognized', () => {
  assert.equal(w.isMinimized('special:minimized'), true);
  assert.equal(w.isMinimized('special:scratchpad'), false);
  assert.equal(w.isMinimized(undefined), false);
});

test('card offset stays on screen', () => {
  assert.equal(w.clampOffset(50, 1000, 600), 50);
  assert.equal(w.clampOffset(300, 1000, 600), 200);
  assert.equal(w.clampOffset(-300, 1000, 600), -200);
  assert.equal(w.clampOffset(80, 600, 800), 0);
  assert.equal(w.clampOffset(-80, 600, 800), 0);
});

test('card resize keeps the opposite edge in place', () => {
  const start = {width: 1000, height: 600, x: 0, y: 0};
  const limits = {minWidth: 400, minHeight: 300, maxWidth: 2000, maxHeight: 1200};
  assert.deepEqual(w.resizeCard(start, 100, 0, {right: true}, limits), {width: 1100, height: 600, x: 50, y: 0});
  assert.deepEqual(w.resizeCard(start, 100, 0, {left: true}, limits), {width: 900, height: 600, x: 50, y: 0});
  assert.deepEqual(w.resizeCard(start, 0, -100, {top: true}, limits), {width: 1000, height: 700, x: 0, y: -50});
  assert.deepEqual(w.resizeCard(start, 50, 40, {right: true, bottom: true}, limits), {width: 1050, height: 640, x: 25, y: 20});
});

test('card resize stops at the limits', () => {
  const start = {width: 1000, height: 600, x: 0, y: 0};
  const limits = {minWidth: 400, minHeight: 300, maxWidth: 1200, maxHeight: 800};
  assert.deepEqual(w.resizeCard(start, -900, 0, {right: true}, limits), {width: 400, height: 600, x: -300, y: 0});
  assert.deepEqual(w.resizeCard(start, 0, 900, {bottom: true}, limits), {width: 1000, height: 800, x: 0, y: 100});
});

test('saved card size needs two positive numbers', () => {
  assert.deepEqual(w.cleanSize({width: 900.4, height: 700}), {width: 900, height: 700});
  assert.equal(w.cleanSize({width: 0, height: 700}), null);
  assert.equal(w.cleanSize({width: 'x'}), null);
  assert.equal(w.cleanSize(null), null);
});

const remoteState = {
  clients: [
    client('0x1', 21, 'kitty', 'left', {monitor: 0}),
    client('0x2', 4, 'firefox', 'right', {monitor: 1}),
    client('0x3', {id: -98, name: 'special:scratchpad'}, 'kitty', 'scratch', {monitor: 1}),
  ],
  monitors: [
    {id: 1, name: 'DP-3', description: 'Acme View 27', focused: true, activeWorkspace: {id: 4, name: '4'}},
    {id: 0, name: 'HDMI-A-1', description: 'Acme View 32', focused: false, activeWorkspace: {id: 21, name: '21'}},
    {id: 2, name: 'eDP-1', description: 'Panel', disabled: true, activeWorkspace: {id: 0, name: ''}},
  ],
  blocks: '0\tDP-3\tAcme View 27\n2\tHDMI-A-1\tAcme View 32\n',
  tabs: [],
};

test('device view starts on the focused monitor with the full keypad', () => {
  const view = w.deviceView(remoteState, null, '', '');
  assert.equal(view.selected, 'DP-3');
  assert.equal(view.base, 0);
  assert.deepEqual(view.rows.slice(0, 4).map(r => r.map(c => c.slot + (c.group ? '*' : ''))),
    [['7', '8', '9'], ['4*', '5', '6'], ['1', '2', '3'], ['0', 'S*']]);
  assert.equal(view.rows[1][0].group.current, true);
  assert.equal(view.windows, 2);
  assert.equal(view.total, 3);
  assert.equal(view.active, 2);
  assert.equal(view.monitors.length, 3);
});

test('device view maps another monitor to its workspace block', () => {
  const view = w.deviceView(remoteState, null, '', 'HDMI-A-1');
  assert.equal(view.base, 20);
  assert.equal(view.rows[2][0].slot, '1');
  assert.equal(view.rows[2][0].group.windows[0].address, '0x1');
  assert.equal(w.cellTarget(view.rows[0][0], view.base), '27');
  assert.equal(w.deviceView(remoteState, null, '', 'eDP-1').windows, 0);
});

test('device view filters across monitors', () => {
  const view = w.deviceView(remoteState, null, 'left', 'DP-3');
  assert.equal(view.windows, 0);
  assert.equal(view.matches, 1);
  assert.deepEqual(w.deviceView(null, null, '', '').rows.length, 4);
});

test('statistics formatting', () => {
  assert.equal(w.formatBytes(512), '512 B');
  assert.equal(w.formatBytes(2048), '2.0 KB');
  assert.equal(w.formatBytes(5 * 1048576), '5.0 MB');
  assert.equal(w.formatDuration(42), '42 s');
  assert.equal(w.formatDuration(3720), '1 h 2 min');
  assert.equal(w.formatMs(2.345), '2.3 ms');
  assert.equal(w.formatMs(null), '–');
});

test('monitor transfer targets the destination active workspace and refuses unavailable outputs', () => {
  const win = {monitorId: 0, workspaceId: 25, workspaceName: '25'};
  const target = {id: 1, disabled: false, activeWorkspace: {id: 3, name: '3'}};
  assert.equal(w.monitorDestination(win, target), '3');
  assert.equal(w.monitorDestination(win, {...target, disabled: true}), '');
  assert.equal(w.monitorDestination(win, {...target, id: 0}), '');
  assert.equal(w.monitorDestination(null, target), '');
  assert.equal(w.monitorDestination(win, {...target, activeWorkspace: null}), '');
});

test('stream statistics read as one line', () => {
  assert.equal(w.formatRate(150000, 1), '1.2 Mbit/s');
  assert.equal(w.formatRate(5000000, 2), '20 Mbit/s');
  assert.equal(w.formatRate(100, 0), '\u2013');
  assert.equal(w.streamLine({frames: 120, seconds: 2, bytes: 300000, latencyMs: 32.4, lost: 0}, 'lost'),
    '60 fps \u00b7 32 ms \u00b7 1.2 Mbit/s');
  assert.equal(w.streamLine({frames: 30, seconds: 1, bytes: 0, encodeMs: 0.7, lost: 2}, 'lost'),
    '30 fps \u00b7 0.7 ms \u00b7 0.0 Mbit/s \u00b7 2 lost');
  assert.equal(w.streamLine(null, 'lost'), '\u2013');
  assert.equal(w.streamLine({frames: 5, seconds: 0}, 'lost'), '\u2013');
});

test('search hits are counted per enabled monitor', () => {
  const records = w.normalize(remoteState.clients);
  assert.deepEqual(w.monitorMatches(records, remoteState.monitors, 'kitty'), {'DP-3': 1, 'HDMI-A-1': 1});
  assert.deepEqual(w.monitorMatches(records, remoteState.monitors, 'left'), {'DP-3': 0, 'HDMI-A-1': 1});
  assert.deepEqual(w.monitorMatches(records, remoteState.monitors, '  '), {});
  assert.deepEqual(w.deviceView(remoteState, null, 'firefox', 'DP-3').counts, {'DP-3': 1, 'HDMI-A-1': 0});
});

test('hits on another monitor are reported only when the selected one has none', () => {
  assert.deepEqual(w.matchesElsewhere({'DP-3': 0, 'HDMI-A-1': 2, 'DP-1': 1}, 'DP-3'),
    {names: ['HDMI-A-1', 'DP-1'], total: 3});
  assert.equal(w.matchesElsewhere({'DP-3': 1, 'HDMI-A-1': 2}, 'DP-3'), null);
  assert.equal(w.matchesElsewhere({'DP-3': 0, 'HDMI-A-1': 0}, 'DP-3'), null);
  assert.equal(w.matchesElsewhere({}, 'DP-3'), null);
});

test('monitor labels name the model and the connector', () => {
  assert.equal(w.monitorLabel({name: 'DP-3', make: 'Acme', model: 'View 27'}), 'Acme View 27 (DP-3)');
  assert.equal(w.monitorLabel({name: 'DP-3', description: 'Acme View 27'}), 'Acme View 27 (DP-3)');
  assert.equal(w.monitorLabel({name: 'DP-3'}), 'DP-3');
  assert.equal(w.monitorLabel(null), '');
});

test('the window menu offers moves only to other usable monitors', () => {
  const [win] = w.normalize([client('0x1', 21, 'kitty', 'left', {monitor: 0, fullscreen: 0})]);
  const local = w.windowMenu(win, remoteState.monitors, false);
  assert.deepEqual(local.map(i => i.action), ['focus', 'bring', 'fullscreen', 'monitor', 'close']);
  assert.deepEqual(local[3], {action: 'monitor', key: 'menuMonitor', monitor: 'DP-3', label: 'Acme View 27 (DP-3)', target: '4'});
  assert.equal(local[2].state, 'set');
  const [full] = w.normalize([client('0x2', 4, 'firefox', 'right', {monitor: 1, fullscreen: 2})]);
  const remote = w.windowMenu(full, remoteState.monitors, true);
  assert.deepEqual(remote.map(i => i.key), ['menuFocusThere', 'menuShow', 'menuFullscreenOff', 'menuMonitor', 'menuClose']);
  assert.equal(remote[2].state, 'unset');
  assert.equal(remote[3].target, '21');
  assert.deepEqual(w.windowMenu(null, remoteState.monitors, false), []);
});

test('app search ranks names that start with the query first', () => {
  const apps = [
    {id: 'org.gnome.Calculator', name: 'Calculator', generic: 'Calculator', keywords: 'math sum'},
    {id: 'libreoffice-calc', name: 'LibreOffice Calc', generic: 'Spreadsheet', keywords: ''},
    {id: 'obsidian', name: 'Obsidian', generic: '', keywords: 'notes'},
    {id: '', name: 'Broken'},
  ];
  assert.deepEqual(w.appMatches(apps, 'calc').map(a => a.id), ['org.gnome.Calculator', 'libreoffice-calc']);
  assert.deepEqual(w.appMatches(apps, 'notes').map(a => a.id), ['obsidian']);
  assert.deepEqual(w.appMatches(apps, 'office spread').map(a => a.id), ['libreoffice-calc']);
  assert.deepEqual(w.appMatches(apps, '').map(a => a.id), ['org.gnome.Calculator', 'libreoffice-calc', 'obsidian']);
  assert.deepEqual(w.appMatches(apps, '', 2).length, 2);
  assert.deepEqual(w.appMatches(null, 'x'), []);
});

test('launch targets follow tiles and the active workspace', () => {
  const group = {target: '4'};
  assert.equal(w.launchTarget({slot: '4', group}, 0), '4');
  assert.equal(w.launchTarget({slot: '7', group: null}, 10), '17');
  assert.equal(w.launchTarget({slot: 'S', group: null}, 0), 'special:scratchpad');
  assert.equal(w.launchTarget({slot: 'x', group: {target: 'special:minimized'}}, 0), '');
  assert.equal(w.launchTarget(null, 0), '');
  assert.equal(w.activeTarget({activeWorkspace: {id: 3, name: '3'}}), '3');
  assert.equal(w.activeTarget({activeWorkspace: {id: -1337, name: 'notes'}}), 'name:notes');
  assert.equal(w.activeTarget({disabled: true, activeWorkspace: {id: 3, name: '3'}}), '');
  assert.equal(w.activeTarget(null), '');
  assert.equal(w.targetLabel('14', 10), '4');
  assert.equal(w.targetLabel('20', 10), '0');
  assert.equal(w.targetLabel('25', 10), '25');
  assert.equal(w.targetLabel('3', 0), '3');
  assert.equal(w.targetLabel('name:notes', 0), 'notes');
  assert.equal(w.targetLabel('special:scratchpad', 0), 'scratchpad');
});

test('workspace names belong to numbered slots of the monitor block', () => {
  assert.equal(w.slotWorkspace({slot: '3', extra: false}, 0), '3');
  assert.equal(w.slotWorkspace({slot: '0', extra: false}, 10), '20');
  assert.equal(w.slotWorkspace({slot: 'S', extra: false}, 0), '');
  assert.equal(w.slotWorkspace({slot: '14', extra: true}, 0), '');
  assert.equal(w.slotWorkspace(null, 0), '');
});

test('workspace names are cleaned, limited, and removed when empty', () => {
  assert.equal(w.cleanName('  Mail \n Chat\u0007 '), 'Mail Chat');
  assert.equal(w.cleanName('x'.repeat(40)).length, w.NAME_MAX);
  assert.deepEqual(w.cleanNames({'3': ' Mail ', '0': 'zero', '-1': 'neg', 'notes': 'n', '12': '', '13': 5}), {'3': 'Mail'});
  assert.deepEqual(w.cleanNames(['Mail']), {});
  assert.deepEqual(w.cleanNames(null), {});
  const names = w.withName({}, '12', ' Code ');
  assert.deepEqual(names, {'12': 'Code'});
  assert.deepEqual(w.withName(names, '12', '   '), {});
  assert.deepEqual(w.withName(names, 'name:notes', 'x'), {'12': 'Code'});
});

test('the filter finds windows by the name of their workspace', () => {
  const records = w.normalize([client('0x1', 3, 'thunderbird', 'Inbox'), client('0x2', 13, 'ghostty', 'shell')]);
  assert.deepEqual(w.filter(records, 'mail', {'3': 'Mail'}).map(r => r.address), ['0x1']);
  assert.deepEqual(w.filter(records, 'mail', {'13': 'Mail'}).map(r => r.address), ['0x2']);
  assert.equal(w.filter(records, 'mail').length, 0);
});

test('English and German catalogs hold the same keys', () => {
  const s = require('../plugin/Strings.js');
  assert.deepEqual(Object.keys(s.catalog.de).sort(), Object.keys(s.catalog.en).sort());
  assert.equal(s.text('fr', 'searchPlaceholder'), s.catalog.en.searchPlaceholder);
});

test('keypad binds mirror the workspace keys on the numeric keypad', () => {
  const s = require('../plugin/shortcut/shortcut.js');
  const binds = w.keypadBinds();
  assert.equal(binds.length, 30);
  assert.ok(binds.every(b => s.parse(b.keys)));
  assert.deepEqual(binds.slice(0, 3).map(b => s.hyprCombo(s.parse(b.keys))),
    ['SUPER + code:87', 'SUPER + SHIFT + code:87', 'SUPER + ALT + SHIFT + code:87']);
  assert.equal(binds[27].keys, 'SUPER + KP_0');
  assert.equal(binds[27].label, 'Switch to workspace 10');
  assert.equal(binds[29].lua, '(o.workspaces and o.workspaces.move_window(10, false)) or hl.dsp.window.move({ workspace = "10", follow = false })');
});

test('media marks the playing tab, also in the background, and keeps it visible', () => {
  const records = w.attachTabs(w.normalize([
    client('0x1', 1, 'brave-browser', 'Docs - Brave', {pid: 50, focusHistoryID: 0}),
    client('0x2', 2, 'sonora', 'Sonora', {pid: 60}),
  ]), [{browser: 'brave-browser', selected: 0, tabs: [{title: 'Docs'}, {title: 'Mail'}, {title: '(2) Talk - YouTube'}]}]);
  w.attachMedia(records, [
    {player: 'org.mpris.MediaPlayer2.brave', pids: [50, 1], status: 'Paused', title: 'Talk', control: true},
    {player: 'org.mpris.MediaPlayer2.sonora', pids: [60], status: 'Playing', title: 'Song', control: true},
    {player: 'org.mpris.MediaPlayer2.gone', pids: [70], status: 'Stopped', title: 'Old'},
  ]);
  assert.equal(records[0].media, null);
  assert.equal(records[0].mediaTab, 2);
  assert.deepEqual(records[0].tabs[2].media, {player: 'org.mpris.MediaPlayer2.brave', playing: false, control: true, title: 'Talk', artist: ''});
  assert.equal(records[0].tabs[0].media, undefined);
  assert.equal(records[1].media.playing, true);
  const shown = w.visibleTabs(records[0].tabs, 2, [records[0].activeTab, records[0].hit, records[0].mediaTab]);
  assert.deepEqual(shown.tabs.map(t => t.index), [0, 2]);
});

test('media prefers the tab that contains the media title over a short tab inside it', () => {
  const records = w.attachTabs(w.normalize([
    client('0x1', 1, 'brave-browser', 'Gemini Neon - Brave', {pid: 50}),
    client('0x2', 2, 'brave-browser', 'Mail - Brave', {pid: 50}),
  ]), [{browser: 'brave-browser', selected: 0, tabs: [{title: 'Gemini Neon'}]},
       {browser: 'brave-browser', selected: 0, tabs: [{title: 'Mail'}, {title: 'Riemann, Gemini Neon: AI NEWS - YouTube'}]}]);
  w.attachMedia(records, [{player: 'p', pids: [50], status: 'Playing', title: 'Riemann, Gemini Neon: AI NEWS'}]);
  assert.equal(records[0].mediaTab, -1);
  assert.equal(records[1].mediaTab, 1);
});

test('media without a matching tab marks the most recent window of its process', () => {
  const records = w.normalize([
    client('0x1', 1, 'mpv', 'a.mkv', {pid: 5, focusHistoryID: 3}),
    client('0x2', 1, 'mpv', 'b.mkv', {pid: 5, focusHistoryID: 1}),
    client('0x3', 1, 'kitty', 'shell', {pid: 4}),
  ]);
  w.attachMedia(records, [{player: 'org.mpris.MediaPlayer2.mpv', pids: [5], status: 'Playing', title: 'x'}]);
  assert.deepEqual(records.map(r => !!r.media), [false, true, false]);
  const remote = w.normalize([client('0x7', 1, 'mpv', 'c', {}), client('0x8', 1, 'mpv', 'd', {})]);
  w.attachMedia(remote, [{player: 'org.mpris.MediaPlayer2.mpv', status: 'Playing', title: 'd', addresses: ['0x7', '0x8']}]);
  assert.deepEqual(remote.map(r => !!r.media), [false, true]);
});

const titles = (list) => list.map(r => r.title);

test('search finds the song and artist of a player and of a background tab', () => {
  const records = w.attachTabs(w.normalize([
    client('0x1', 1, 'sonora', 'Sonora', {pid: 60}),
    client('0x2', 2, 'brave-browser', 'Docs - Brave', {pid: 50}),
    client('0x3', 3, 'kitty', 'shell', {pid: 70}),
  ]), [{browser: 'brave-browser', selected: 0, tabs: [{title: 'Docs'}, {title: 'Talk - YouTube'}]}]);
  w.attachMedia(records, [
    {player: 'a', pids: [60], status: 'Playing', title: 'Training', artist: 'Dream Shore'},
    {player: 'b', pids: [50], status: 'Paused', title: 'Talk', artist: 'AI Search'},
  ]);
  assert.deepEqual(titles(w.filter(records, 'training')), ['Sonora']);
  assert.deepEqual(titles(w.filter(records, 'dream shore')), ['Sonora']);
  const tab = w.filter(records, 'ai search');
  assert.deepEqual(titles(tab), ['Docs - Brave']);
  assert.equal(tab[0].hit, 1);
});

test('media only keeps windows and tabs with media, also with a query', () => {
  const records = w.normalize([
    client('0x1', 1, 'mpv', 'a.mkv', {pid: 5}),
    client('0x2', 1, 'kitty', 'mpv notes', {pid: 6}),
  ]);
  w.attachMedia(records, [{player: 'p', pids: [5], status: 'Paused', title: 'a'}]);
  assert.deepEqual(titles(w.filter(records, '', null, true)), ['a.mkv']);
  assert.deepEqual(titles(w.filter(records, 'mpv', null, true)), ['a.mkv']);
  assert.deepEqual(titles(w.filter(records, 'mpv')), ['a.mkv', 'mpv notes']);
  assert.deepEqual(w.mediaAddresses(records), ['0x1']);
});

test('initials and one skipped run of letters find a window', () => {
  const records = w.normalize([
    client('0x1', 1, 'code', 'Visual Studio Code'),
    client('0x2', 1, 'com.mitchellh.ghostty', 'shell'),
    client('0x3', 1, 'firefox', 'Mail'),
  ]);
  assert.deepEqual(titles(w.filter(records, 'vsc')), ['Visual Studio Code']);
  assert.deepEqual(titles(w.filter(records, 'ghst')), ['shell']);
  assert.deepEqual(titles(w.filter(records, 'gh')), ['shell']);
  assert.deepEqual(titles(w.filter(records, 'xq')), []);
  assert.deepEqual(titles(w.filter(records, 'fx')), []);
});

test('the best match is the strongest hit, then the most recent window', () => {
  const records = w.normalize([
    client('0x1', 1, 'kitty', 'notes about firefox', {focusHistoryID: 1}),
    client('0x2', 1, 'firefox', 'Docs', {focusHistoryID: 4}),
    client('0x3', 1, 'firefox', 'Mail', {focusHistoryID: 2}),
  ]);
  assert.equal(w.bestMatch(w.filter(records, 'fire')), '0x3');
  assert.equal(w.bestMatch(w.filter(records, 'notes')), '0x1');
  assert.equal(w.bestMatch([]), '');
});

test('stream outputs do not count as backup displays', () => {
  const monitors = [{name: 'eDP-1'}, {name: 'SD-1'}, {name: 'DP-1', disabled: true}];
  assert.equal(w.deviceView({monitors}).active, 1);
});

test('Options counts the same peer displays as the overview', () => {
  const source = require('node:fs').readFileSync(require.resolve('../plugin/Overlay.qml'), 'utf8');
  const body = source.split('function peerLines(p) {')[1].split('\n  }')[0];
  const lines = new Function('Windows', 'tr', 'ago', 'p', body);
  const state = {monitors: [{name: 'DP-1'}, {name: 'SD-1'}, {name: 'DP-2', disabled: true}]};
  const rows = lines(w, key => key, () => '', {status: 'connected', state});
  assert.equal(rows.find(([key]) => key === 'windows')[1], '0 · 1 monitors');
});

test('Options consumes window actions and closes on Escape or Ctrl+comma', () => {
  const source = require('node:fs').readFileSync(require.resolve('../plugin/Overlay.qml'), 'utf8');
  const body = source.split('Keys.onPressed: function(event) {')[1].split('\n        }')[0];
  const root = {optionsOpen: true};
  const Qt = {ControlModifier: 1, AltModifier: 2, Key_Escape: 27, Key_Comma: 44, Key_Delete: 127,
    Key_0: 48, Key_9: 57, Key_Return: 13};
  const press = new Function('root', 'Qt', 'event', 'Util', body);
  for (const [key, modifiers] of [[127, 0], [13, 0], [50, 2], [27, 0], [44, 1]]) {
    root.optionsOpen = true;
    const event = {key, modifiers};
    press(root, Qt, event, {editsFilter: () => false});
    assert.equal(event.accepted, true);
    assert.equal(root.optionsOpen, key !== 27 && key !== 44);
  }
});
