// Super-D logic shared by Overview.qml and the Node tests.
// Records come from `hyprctl -j clients`; nothing here touches Quickshell.

function prettyClass(cls) {
  var name = String(cls || "").trim()
  if (!name) return "Window"
  // Reverse-DNS application ids such as com.mitchellh.ghostty keep their last segment.
  if (/^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+){2,}$/.test(name)) name = name.split(".").pop()
  name = name.replace(/[-_]+/g, " ").trim()
  return name.charAt(0).toUpperCase() + name.slice(1)
}

function isSpecial(name) {
  return /^special(:|$)/.test(String(name || ""))
}

// Tile identity and caption for a Hyprland workspace. Numbered workspaces
// come first, named ones next, special workspaces last.
function workspaceInfo(id, name) {
  var text = String(name || "")
  if (isSpecial(text)) {
    var bare = text.replace(/^special:?/, "") || "special"
    return {key: text, rank: 2, badge: "S", label: prettyClass(bare), sortKey: bare}
  }
  if (id > 0)
    return {key: String(id), rank: 0, badge: String(id), label: text && text !== String(id) ? text : "", sortKey: id}
  return {key: text, rank: 1, badge: text, label: "", sortKey: text}
}

// Workspace selector for Hyprland dispatchers. A negative id reads as a
// relative move there, so named workspaces go by name; unusual names get none.
function selector(id, name) {
  if (id > 0) return String(id)
  var text = String(name || "")
  return !isSpecial(text) && /^[A-Za-z0-9_.-]+$/.test(text) ? "name:" + text : ""
}

var MINIMIZED = "special:minimized"

function isMinimized(name) {
  return String(name || "") === MINIMIZED
}

function destination(id, name) {
  var text = String(name || "")
  if (isSpecial(text)) return /^special:[A-Za-z0-9_.-]+$/.test(text) ? text : ""
  return selector(id, name)
}

function blockBase(stateText, connector) {
  if (!connector) return 0
  for (var line of String(stateText || "").split("\n")) {
    var parts = line.split("\t")
    if (parts.length >= 3 && parts[1] === connector && /^[0-9]+$/.test(parts[0])) return Number(parts[0]) * 10
  }
  return 0
}

// resolve(cls) may return {name, icon} from a desktop entry.
function normalize(clients, resolve) {
  var out = []
  for (var c of clients || []) {
    if (!c || !c.mapped || !c.workspace) continue
    var cls = String(c.class || c.initialClass || "")
    var title = String(c.title || "")
    if (!cls && !title) continue
    var app = resolve ? resolve(cls) : null
    out.push({
      address: String(c.address),
      monitorId: Number(c.monitor),
      cls: cls,
      title: title,
      app: app && app.name ? app.name : prettyClass(cls),
      icon: app && app.icon ? app.icon : "",
      workspaceId: Number(c.workspace.id),
      workspaceName: String(c.workspace.name || ""),
      special: isSpecial(c.workspace.name),
      history: typeof c.focusHistoryID === "number" ? c.focusHistoryID : -1,
      fullscreen: Number(c.fullscreen) > 0,
      pid: typeof c.pid === "number" ? c.pid : 0,
      media: null,
      mediaTab: -1,
      members: Array.isArray(c.grouped) ? c.grouped.filter(function(a) { return typeof a === "string" && /^0x[0-9a-fA-F]{1,16}$/.test(a) }).slice(0, 64) : [],
      inView: c.visible === true,
      stack: "",
      front: false,
      tabs: [],
      activeTab: -1,
      hit: -1,
      x: c.at ? c.at[0] : 0,
      y: c.at ? c.at[1] : 0
    })
  }
  return out
}

// Every whitespace-separated token has to appear in application, class,
// title, workspace name, the name the user gave the workspace, or the media
// title and artist. Tokens of three letters or more also match the initials
// of consecutive words or a word with one skipped run of letters.
function filter(records, query, names, mediaOnly) {
  var tokens = String(query || "").toLowerCase().split(/\s+/).filter(Boolean)
  var out = []
  for (var w of records) {
    if (mediaOnly && !w.media && w.mediaTab < 0) continue
    var given = names ? names[String(w.workspaceId)] || "" : ""
    var app = [w.app, w.cls].join(" ").toLowerCase()
    var hay = [w.title, w.workspaceName, given, mediaText(w.media)].join(" ").toLowerCase()
    var score = scoreTokens(tokens, app, hay)
    var hit = score > 0 || !tokens.length ? -1 : -2
    for (var k = 0; hit === -2 && k < w.tabs.length; k++) {
      var tab = w.tabs[k]
      score = scoreTokens(tokens, app, hay + " " + [tab.title, tab.url, mediaText(tab.media)].join(" ").toLowerCase())
      if (score > 0) hit = k
    }
    if (hit > -2) out.push(Object.assign({}, w, {hit: hit, score: score}))
  }
  return out
}

function mediaText(media) {
  return media ? media.title + " " + (media.artist || "") : ""
}

function words(text) {
  return text.split(/[^\p{L}\p{N}]+/u).filter(Boolean)
}

function initials(token, list) {
  for (var i = 0; i + token.length <= list.length; i++) {
    var k = 0
    while (k < token.length && list[i + k][0] === token[k]) k++
    if (k === token.length) return true
  }
  return false
}

function gapped(token, word) {
  if (word[0] !== token[0]) return false
  for (var i = 1; i < token.length; i++) {
    if (word[i - 1] !== token[i - 1]) return false
    if (word.indexOf(token.slice(i), i + 1) > i) return true
  }
  return false
}

function tokenScore(token, app, hay) {
  var appWords = words(app)
  var hayWords = words(hay)
  if (appWords.some(function(x) { return x.indexOf(token) === 0 })) return 4
  if (hayWords.some(function(x) { return x.indexOf(token) === 0 })) return 3
  if (app.indexOf(token) >= 0 || hay.indexOf(token) >= 0) return 2
  if (token.length < 3) return 0
  if (initials(token, appWords) || initials(token, hayWords)) return 1
  return appWords.concat(hayWords).some(function(x) { return gapped(token, x) }) ? 1 : 0
}

function scoreTokens(tokens, app, hay) {
  var total = 0
  for (var t of tokens) {
    var s = tokenScore(t, app, hay)
    if (!s) return 0
    total += s
  }
  return total
}

function bestMatch(records) {
  var best = null
  for (var w of records) {
    var age = w.history < 0 ? Infinity : w.history
    if (!best || w.score > best.score || (w.score === best.score && age < best.age)) best = {score: w.score, age: age, address: w.address}
  }
  return best ? best.address : ""
}

function mediaAddresses(records) {
  return records.filter(function(w) { return w.media || w.mediaTab >= 0 }).map(function(w) { return w.address })
}

function matches(tokens, hay) {
  return tokens.every(function(t) { return hay.indexOf(t) >= 0 })
}

function attachTabs(records, sessions) {
  var free = (sessions || []).slice()
  for (var w of records) {
    var best = null
    for (var s of free) {
      if (s.browser !== w.cls) continue
      for (var k = 0; k < s.tabs.length; k++) {
        var t = s.tabs[k].title
        if (!t || (w.title !== t && w.title.indexOf(t + " - ") !== 0)) continue
        var score = t.length * 2 + (k === s.selected ? 1 : 0)
        if (!best || score > best.score) best = {score: score, session: s, active: k}
      }
    }
    if (!best) continue
    free.splice(free.indexOf(best.session), 1)
    w.activeTab = best.active
    w.tabs = best.session.tabs.map(function(t, k) {
      return {index: k, title: String(t.title || t.url || ""), url: String(t.url || ""), icon: t.icon ? String(t.icon) : "",
        pinned: !!t.pinned, active: k === best.active}
    })
  }
  return records
}

function mediaOwners(records, m) {
  if (Array.isArray(m.addresses))
    return records.filter(function(w) { return m.addresses.indexOf(w.address) >= 0 })
  for (var pid of m.pids || []) {
    var owned = records.filter(function(w) { return w.pid > 0 && w.pid === pid })
    if (owned.length) return owned
  }
  return []
}

function attachMedia(records, media) {
  var list = (media || []).filter(function(m) { return m && (m.status === "Playing" || m.status === "Paused") })
  list.sort(function(a, b) { return (a.status === "Playing" ? 0 : 1) - (b.status === "Playing" ? 0 : 1) })
  for (var m of list) {
    var owners = mediaOwners(records, m)
    if (!owners.length) continue
    var info = {player: String(m.player || ""), playing: m.status === "Playing", control: !!m.control, title: String(m.title || ""),
      artist: String(m.artist || "")}
    var title = info.title.toLowerCase()
    var best = null
    for (var w of owners) {
      for (var k = 0; title && k < w.tabs.length; k++) {
        if (w.tabs[k].media) continue
        var t = w.tabs[k].title.toLowerCase()
        var score = t === title ? 6 : t.indexOf(title) >= 0 ? 4 : t.length >= 8 && title.indexOf(t) >= 0 ? 2 : 0
        if (!score) continue
        score += k === w.activeTab ? 1 : 0
        if (!best || score > best.score) best = {score: score, win: w, tab: k}
      }
    }
    if (best) {
      best.win.tabs[best.tab].media = info
      if (best.win.mediaTab < 0) best.win.mediaTab = best.tab
      continue
    }
    var free = owners.filter(function(w) { return !w.media })
    if (!free.length) continue
    var pick = free.find(function(w) { return title && w.title.toLowerCase().indexOf(title) >= 0 })
      || free.slice().sort(function(a, b) { return (a.history < 0 ? 1e9 : a.history) - (b.history < 0 ? 1e9 : b.history) })[0]
    pick.media = info
  }
  return records
}

function visibleTabs(tabs, max, keep) {
  if (tabs.length <= max) return {tabs: tabs, more: 0}
  var shown = tabs.slice(0, max)
  var free = max - 1
  for (var k of keep) {
    if (k < max || k >= tabs.length) continue
    while (free >= 0 && keep.indexOf(free) >= 0) free--
    if (free < 0) break
    shown[free--] = tabs[k]
  }
  shown.sort(function(a, b) { return a.index - b.index })
  return {tabs: shown, more: tabs.length - shown.length}
}

function group(records, currentId) {
  var byKey = {}
  var list = []
  for (var w of records) {
    var info = workspaceInfo(w.workspaceId, w.workspaceName)
    var g = byKey[info.key]
    if (!g) {
      g = byKey[info.key] = {key: info.key, id: w.workspaceId, name: w.workspaceName, badge: info.badge,
        label: info.label, rank: info.rank, sortKey: info.sortKey, special: info.rank === 2,
        current: w.workspaceId === currentId, selector: selector(w.workspaceId, w.workspaceName),
        target: destination(w.workspaceId, w.workspaceName), windows: []}
      list.push(g)
    }
    g.windows.push(w)
  }
  list.sort(function(a, b) {
    if (a.rank !== b.rank) return a.rank - b.rank
    return a.rank === 0 ? a.sortKey - b.sortKey : String(a.sortKey).localeCompare(String(b.sortKey))
  })
  // Left to right, then top to bottom, mirrors the tiled layout on screen.
  for (var each of list)
    each.windows.sort(function(a, b) {
      return a.x - b.x || a.y - b.y || a.app.localeCompare(b.app) || a.title.localeCompare(b.title)
    })
  for (var each of list) each.windows = stacks(each.windows)
  return list
}

function frontOf(members) {
  var front = members[0]
  for (var w of members)
    if (w.inView !== front.inView ? w.inView : w.history >= 0 && (front.history < 0 || w.history < front.history)) front = w
  return front
}

function stacks(windows) {
  var out = []
  var done = {}
  for (var w of windows) {
    if (done[w.address]) continue
    var members = w.members.length > 1 ? windows.filter(function(m) { return w.members.indexOf(m.address) >= 0 }) : []
    if (members.length < 2) {
      w.stack = ""
      w.front = false
      out.push(w)
      continue
    }
    var front = frontOf(members)
    members.sort(function(a, b) {
      return (b === front) - (a === front) || w.members.indexOf(a.address) - w.members.indexOf(b.address)
    })
    members.forEach(function(m, i) {
      done[m.address] = true
      m.front = m === front
      m.stack = i === 0 ? "first" : i === members.length - 1 ? "last" : "middle"
      out.push(m)
    })
  }
  return out
}

function flat(groups) {
  var out = []
  for (var g of groups) out = out.concat(g.windows)
  return out
}

function locate(groups, address) {
  for (var g = 0; g < groups.length; g++)
    for (var i = 0; i < groups[g].windows.length; i++)
      if (groups[g].windows[i].address === address) return {g: g, i: i}
  return null
}

function find(groups, address) {
  var at = locate(groups, address)
  return at ? groups[at.g].windows[at.i] : null
}

function firstAddress(groups) {
  return groups.length ? groups[0].windows[0].address : ""
}

var NUMPAD = [["7", "8", "9"], ["4", "5", "6"], ["1", "2", "3"], ["0", "S"]]

function slotOf(group, base) {
  var offset = group.id - (base || 0)
  if (group.rank === 0 && offset >= 1 && offset <= 9) return String(offset)
  if (group.rank === 0 && offset === 10) return "0"
  if (group.name === "special:scratchpad") return "S"
  return ""
}

function slotSelector(slot, base) {
  var offset = base || 0
  if (/^[1-9]$/.test(slot)) return String(offset + Number(slot))
  return slot === "0" ? String(offset + 10) : ""
}

var NAME_MAX = 32

function slotWorkspace(cell, base) {
  return cell && !cell.extra ? slotSelector(cell.slot, base) : ""
}

function cleanName(text) {
  return String(text || "").replace(/[\u0000-\u001f\u007f]/g, "").replace(/\s+/g, " ").trim().slice(0, NAME_MAX).trim()
}

function cleanNames(value) {
  var out = {}
  if (!value || typeof value !== "object" || Array.isArray(value)) return out
  for (var key in value) {
    var name = typeof value[key] === "string" ? cleanName(value[key]) : ""
    if (/^[1-9][0-9]*$/.test(key) && name) out[key] = name
  }
  return out
}

function withName(names, key, text) {
  var out = Object.assign({}, names)
  var name = cleanName(text)
  if (!/^[1-9][0-9]*$/.test(String(key))) return out
  if (name) out[key] = name
  else delete out[key]
  return out
}

function cellTarget(cell, base) {
  if (!cell) return ""
  if (cell.group) return cell.group.target
  if (cell.slot === "S") return "special:scratchpad"
  return slotSelector(cell.slot, base)
}

function findCell(rows, slot) {
  for (var row of rows) for (var cell of row) if (!cell.extra && cell.slot === slot) return cell
  return null
}

function moveAllowed(win, target) {
  return !!win && !!target && target !== destination(win.workspaceId, win.workspaceName)
}

function layout(groups, base) {
  var bySlot = {}
  var extra = []
  for (var g of groups) {
    var slot = slotOf(g, base)
    if (slot && !bySlot[slot]) bySlot[slot] = g
    else extra.push(g)
  }
  var rows = NUMPAD.map(function(row) {
    return row.map(function(slot) { return {slot: slot, group: bySlot[slot] || null, extra: false} })
  })
  for (var r of chunk(extra, 3))
    rows.push(r.map(function(each) { return {slot: each.badge, group: each, extra: true} }))
  return rows
}

function ordered(rows) {
  var out = []
  for (var row of rows) for (var cell of row) if (cell.group) out.push(cell.group)
  return out
}

function locateCell(rows, address) {
  for (var r = 0; r < rows.length; r++)
    for (var c = 0; c < rows[r].length; c++) {
      var g = rows[r][c].group
      if (!g) continue
      for (var i = 0; i < g.windows.length; i++) if (g.windows[i].address === address) return {r: r, c: c, i: i}
    }
  return null
}

function slotAddress(rows, slot, address) {
  for (var row of rows)
    for (var cell of row) {
      if (cell.extra || cell.slot !== slot || !cell.group) continue
      var windows = cell.group.windows
      var k = windows.findIndex(function(w) { return w.address === address })
      if (k >= 0) return windows[(k + 1) % windows.length].address
      var best = windows[0]
      for (var w of windows) if (w.history >= 0 && (best.history < 0 || w.history < best.history)) best = w
      return best.address
    }
  return ""
}

function chunk(groups, columns) {
  var rows = []
  var size = Math.max(1, columns)
  for (var i = 0; i < groups.length; i += size) rows.push(groups.slice(i, i + size))
  return rows
}

// The Alt+Tab habit: start on the previously focused window, else the focused one.
function initialAddress(records) {
  var best = null
  for (var w of records) {
    if (w.history < 0) continue
    if (w.history === 1) return w.address
    if (!best || w.history < best.history) best = w
  }
  return best ? best.address : (records.length ? records[0].address : "")
}

// Arrow keys walk the grid: up and down inside a tile and on into the tile
// above or below, left and right to the neighbouring tile at the same line.
function navigate(rows, address, direction) {
  var all = flat(ordered(rows))
  if (!all.length) return ""
  var at = locateCell(rows, address)
  if (!at) return all[0].address
  if (direction === "next" || direction === "prev") {
    var k = all.findIndex(function(w) { return w.address === address })
    return all[(k + (direction === "next" ? 1 : all.length - 1)) % all.length].address
  }
  var windows = rows[at.r][at.c].group.windows
  if (direction === "down" || direction === "up") {
    var down = direction === "down"
    var inside = at.i + (down ? 1 : -1)
    if (inside >= 0 && inside < windows.length) return windows[inside].address
    for (var r = at.r + (down ? 1 : -1); r >= 0 && r < rows.length; r += down ? 1 : -1) {
      var g = nearest(rows[r], at.c)
      if (g) return (down ? g.windows[0] : g.windows[g.windows.length - 1]).address
    }
    return address
  }
  if (direction === "left" || direction === "right") {
    var step = direction === "right" ? 1 : -1
    for (var c = at.c + step; c >= 0 && c < rows[at.r].length; c += step) {
      var list = rows[at.r][c].group ? rows[at.r][c].group.windows : null
      if (list) return list[Math.min(at.i, list.length - 1)].address
    }
    return address
  }
  return address
}

function nearest(row, column) {
  var best = -1
  for (var c = 0; c < row.length; c++)
    if (row[c].group && (best < 0 || Math.abs(c - column) < Math.abs(best - column))) best = c
  return best < 0 ? null : row[best].group
}

// Where the cursor goes when the window under it closes.
function neighbor(rows, address) {
  var all = flat(ordered(rows))
  var k = all.findIndex(function(w) { return w.address === address })
  if (k < 0) return ""
  if (k + 1 < all.length) return all[k + 1].address
  return k > 0 ? all[k - 1].address : ""
}

function clampOffset(offset, outer, inner) {
  var limit = Math.max(0, Math.floor((outer - inner) / 2))
  return Math.max(-limit, Math.min(limit, Math.round(offset))) || 0
}

function resizeCard(start, dx, dy, edges, limits) {
  var width = start.width, height = start.height, x = start.x, y = start.y
  var maxWidth = Math.max(limits.minWidth, limits.maxWidth), maxHeight = Math.max(limits.minHeight, limits.maxHeight)
  function fit(value, low, high) { return Math.max(low, Math.min(high, Math.round(value))) }
  if (edges.left || edges.right) {
    width = fit(start.width + (edges.right ? dx : -dx), limits.minWidth, maxWidth)
    x = start.x + (edges.right ? 1 : -1) * (width - start.width) / 2
  }
  if (edges.top || edges.bottom) {
    height = fit(start.height + (edges.bottom ? dy : -dy), limits.minHeight, maxHeight)
    y = start.y + (edges.bottom ? 1 : -1) * (height - start.height) / 2
  }
  return {width: width, height: height, x: Math.round(x), y: Math.round(y)}
}

function cleanSize(value) {
  var width = Number(value && value.width), height = Number(value && value.height)
  return isFinite(width) && isFinite(height) && width > 0 && height > 0 ? {width: Math.round(width), height: Math.round(height)} : null
}

function activeMonitorCount(monitors) {
  return monitors.filter(function(m) { return !m.disabled && m.name && !/^SD-[0-9]{1,2}$/.test(m.name) }).length
}

function deviceView(state, resolve, query, selected, mediaOnly) {
  var monitors = ((state && state.monitors) || []).filter(Boolean)
  var output = monitors.find(function(m) { return m.name === selected })
    || monitors.find(function(m) { return m.focused && !m.disabled }) || monitors[0] || null
  var records = attachMedia(attachTabs(normalize((state && state.clients) || [], resolve), (state && state.tabs) || []),
    (state && state.media) || [])
  var shown = filter(onMonitor(records, output), query, null, mediaOnly)
  var block = output ? monitorBlock(state.blocks, output) : undefined
  var base = block === undefined ? 0 : block * 10
  var groups = group(shown, output && output.activeWorkspace ? output.activeWorkspace.id : 0)
  return {
    monitors: monitors,
    selected: output ? String(output.name) : "",
    output: output,
    base: base,
    rows: layout(groups, base),
    windows: shown.length,
    total: records.length,
    matches: filter(records, query, null, mediaOnly).length,
    counts: monitorMatches(records, monitors, query, mediaOnly),
    active: activeMonitorCount(monitors)
  }
}

function formatBytes(n) {
  var value = Number(n) || 0
  if (value < 1024) return value + " B"
  if (value < 1024 * 1024) return (value / 1024).toFixed(value < 10240 ? 1 : 0) + " KB"
  return (value / 1048576).toFixed(value < 10485760 ? 1 : 0) + " MB"
}

function formatDuration(seconds) {
  var s = Math.max(0, Math.floor(Number(seconds) || 0))
  if (s < 60) return s + " s"
  if (s < 3600) return Math.floor(s / 60) + " min"
  if (s < 86400) return Math.floor(s / 3600) + " h " + Math.floor(s % 3600 / 60) + " min"
  return Math.floor(s / 86400) + " d " + Math.floor(s % 86400 / 3600) + " h"
}

function formatMs(ms) {
  if (ms === null || ms === undefined || !isFinite(ms)) return "\u2013"
  return (ms < 10 ? Number(ms).toFixed(1) : String(Math.round(ms))) + " ms"
}

function formatRate(bytes, seconds) {
  var s = Number(seconds) || 0
  if (s <= 0) return "\u2013"
  var mbit = (Number(bytes) || 0) * 8 / s / 1e6
  return (mbit < 10 ? mbit.toFixed(1) : String(Math.round(mbit))) + " Mbit/s"
}

function streamLine(stats, lostWord) {
  if (!stats || !(Number(stats.seconds) > 0)) return "\u2013"
  var parts = [Math.round((Number(stats.frames) || 0) / stats.seconds) + " fps"]
  if (stats.latencyMs !== undefined) parts.push(formatMs(stats.latencyMs))
  else if (stats.encodeMs !== undefined) parts.push(formatMs(stats.encodeMs))
  parts.push(formatRate(stats.bytes, stats.seconds))
  if (Number(stats.lost) > 0) parts.push(stats.lost + " " + lostWord)
  return parts.join(" \u00b7 ")
}

function monitorBlock(raw, monitor) {
  var identity = monitor.description || monitor.name
  var found
  for (var line of String(raw || "").split("\n")) {
    var fields = line.split("\t")
    if (fields.length < 3 || !/^\d+$/.test(fields[0])) continue
    var twin = fields[1] === monitor.name && fields[2].indexOf(identity + " #") === 0
    if (twin) return Number(fields[0])
    if (fields[2] === identity && found === undefined) found = Number(fields[0])
  }
  return found
}

function onMonitor(records, monitor) {
  return monitor && !monitor.disabled ? records.filter(function(w) { return w.monitorId === monitor.id }) : []
}

function monitorDestination(win, monitor) {
  if (!win || !monitor || monitor.disabled || !monitor.activeWorkspace) return ""
  if (win.monitorId === monitor.id) return ""
  return selector(monitor.activeWorkspace.id, monitor.activeWorkspace.name)
}

function monitorLabel(monitor) {
  if (!monitor) return ""
  var label = [monitor.make, monitor.model].filter(Boolean).join(" ") || monitor.description || ""
  return label && label !== monitor.name ? label + " (" + monitor.name + ")" : String(monitor.name || "")
}

// Search hits per enabled monitor name; empty without a query.
function monitorMatches(records, monitors, query, mediaOnly) {
  var counts = {}
  if (!String(query || "").trim() && !mediaOnly) return counts
  var hits = filter(records, query, null, mediaOnly)
  for (var m of monitors || []) {
    if (!m || m.disabled) continue
    counts[m.name] = hits.filter(function(w) { return w.monitorId === m.id }).length
  }
  return counts
}

// The first other monitor with hits, for the hint under the monitor bar.
function matchesElsewhere(counts, selected) {
  var names = Object.keys(counts || {}).filter(function(n) { return n !== selected && counts[n] > 0 })
  if (!names.length || counts[selected] > 0) return null
  return {names: names, total: names.reduce(function(sum, n) { return sum + counts[n] }, 0)}
}

// Context menu entries for a window. Remote windows stream here instead of moving.
function windowMenu(win, monitors, remote) {
  if (!win) return []
  var items = [
    {action: "focus", key: remote ? "menuFocusThere" : "menuFocus"},
    {action: remote ? "show" : "bring", key: remote ? "menuShow" : "menuBring"},
    {action: "fullscreen", key: win.fullscreen ? "menuFullscreenOff" : "menuFullscreen", state: win.fullscreen ? "unset" : "set"}
  ]
  for (var m of monitors || []) {
    var target = monitorDestination(win, m)
    if (target) items.push({action: "monitor", key: "menuMonitor", monitor: String(m.name), label: monitorLabel(m), target: target})
  }
  items.push({action: "close", key: "menuClose"})
  return items
}

function appMatches(apps, query, limit) {
  var tokens = String(query || "").toLowerCase().split(/\s+/).filter(Boolean)
  var whole = tokens.join(" ")
  var out = []
  for (var a of apps || []) {
    if (!a || !a.id) continue
    var name = String(a.name || a.id).toLowerCase()
    if (!matches(tokens, [name, a.generic, a.keywords, a.id].join(" ").toLowerCase())) continue
    var at = whole ? name.indexOf(whole) : 0
    out.push({app: a, rank: at === 0 ? 0 : at > 0 ? 1 : 2, name: name})
  }
  out.sort(function(x, y) { return x.rank - y.rank || (x.name < y.name ? -1 : x.name > y.name ? 1 : 0) })
  return out.slice(0, limit > 0 ? limit : out.length).map(function(x) { return x.app })
}

function launchTarget(cell, base) {
  var target = cellTarget(cell, base)
  return isMinimized(target) ? "" : target
}

function activeTarget(monitor) {
  var ws = monitor && !monitor.disabled ? monitor.activeWorkspace : null
  return ws ? destination(ws.id, ws.name) : ""
}

function targetLabel(target, base) {
  var text = String(target || "")
  if (/^[0-9]+$/.test(text)) {
    var offset = Number(text) - (base || 0)
    if (offset >= 1 && offset <= 9) return String(offset)
    if (offset === 10) return "0"
    return text
  }
  return text.replace(/^(name|special):/, "")
}

function keypadBinds() {
  var out = []
  for (var n = 1; n <= 10; n++) {
    var key = "KP_" + (n % 10)
    var ws = "\"" + n + "\""
    out.push({keys: "SUPER + " + key, label: "Switch to workspace " + n,
      lua: "(o.workspaces and o.workspaces.focus(" + n + ")) or hl.dsp.focus({ workspace = " + ws + " })"})
    out.push({keys: "SUPER + SHIFT + " + key, label: "Move window to workspace " + n,
      lua: "(o.workspaces and o.workspaces.move_window(" + n + ")) or hl.dsp.window.move({ workspace = " + ws + " })"})
    out.push({keys: "SUPER + SHIFT + ALT + " + key, label: "Move window silently to workspace " + n,
      lua: "(o.workspaces and o.workspaces.move_window(" + n + ", false)) or hl.dsp.window.move({ workspace = " + ws + ", follow = false })"})
  }
  return out
}

if (typeof module !== "undefined")
  module.exports = {prettyClass, isSpecial, isMinimized, destination, blockBase, cellTarget, findCell, moveAllowed,
    slotWorkspace, cleanName, cleanNames, withName, NAME_MAX,
    workspaceInfo, selector, normalize, filter, bestMatch, mediaAddresses, attachTabs, attachMedia, visibleTabs, group,
    flat, locate, find, firstAddress, slotOf, slotSelector, layout, ordered, locateCell, slotAddress, chunk,
    initialAddress, navigate, neighbor, clampOffset, resizeCard, cleanSize,
    deviceView, activeMonitorCount, formatBytes, formatDuration, formatMs, formatRate, streamLine,
    monitorBlock, onMonitor, monitorDestination, monitorLabel, monitorMatches, matchesElsewhere, windowMenu,
    appMatches, launchTarget, activeTarget, targetLabel, keypadBinds}
