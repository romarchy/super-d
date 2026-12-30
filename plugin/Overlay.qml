import QtQuick
import QtQuick.Controls
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland
import QtQuick.Effects
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Windows.js" as Windows
import "Strings.js" as Strings
import "shortcut"

Item {
  id: root

  property var shell: null
  property var manifest: null

  property bool opened: false
  property bool loaded: false
  property string filterText: ""
  property var records: []
  property var lastSnapshot: null
  property var media: []
  property bool mediaOnly: false
  property var groups: []
  readonly property var rows: Windows.layout(groups, base)
  property string cursor: ""
  // Takes the cursor when the selected window disappears, e.g. after closing it.
  property string fallbackCursor: ""
  property var current: ({id: 0, selector: ""})
  property var shownSpecials: ({})
  readonly property int base: block === undefined ? 0 : block * 10
  property string dragAddress: ""
  property var dragWin: null
  property point dragPoint: Qt.point(0, 0)
  property var dropTile: null
  property string dropMonitor: ""
  property bool dragPending: false
  property var lastPointer: null
  property point cardOffset: Qt.point(0, 0)
  property var cardSize: null
  readonly property int cardMinWidth: root.sp(520)
  readonly property int cardMinHeight: root.headerHeight + root.footerHeight + root.sp(220)
  readonly property Item dragLayer: dragOverlay
  readonly property int dragThreshold: root.sp(8)
  property var appCache: ({})
  readonly property int defaultZoom: 3
  property int zoom: defaultZoom
  readonly property real uiScale: Math.pow(1.1, zoom - 4)
  property bool refreshQueued: false
  property string lang: "en"
  property bool showDevices: false
  property bool shareWindows: false
  property bool allowControl: false
  property string dragDevice: ""
  property var dropRemoteMonitor: null
  property bool remotePending: false
  property var remoteErrors: ({})
  property var remoteSelection: ({})
  property var collapsedDevices: []
  property var workspaceNames: ({})
  property var naming: null
  property int actSeq: 0
  property bool settingsReady: false
  property bool saveFailed: false
  property bool optionsOpen: false
  property var menu: null
  property int menuIndex: 0
  property Item cursorEntry: null
  property var localApps: []
  property var remoteApps: ({})
  property var launcher: null
  property string launcherQuery: ""
  property int launcherIndex: 0
  readonly property var launcherApps: launcher
    ? Windows.appMatches(launcher.device ? (remoteApps[launcher.device] || []) : localApps, launcherQuery, 9) : []
  readonly property bool launcherLoading: !!launcher && (launcher.device ? !remoteApps[launcher.device] : !appsProc.loaded)
  readonly property var searchApps: filterText && selectedOutput && !selectedOutput.disabled ? Windows.appMatches(localApps, filterText, 6) : []
  readonly property string searchTarget: Windows.activeTarget(selectedOutput)
  readonly property string searchLabel: Windows.targetLabel(searchTarget, base)
  property var peers: []
  property var linkLocal: null
  property var remoteViews: []
  property string remoteKey: ""
  property bool linkRestart: false
  property real clock: Date.now() / 1000
  readonly property bool linkWanted: settingsReady && (showDevices || shareWindows)
  readonly property var peerByIp: {
    var map = {}
    for (var p of peers) map[p.ip] = p
    return map
  }
  property var monitors: []
  property string selectedMonitor: ""
  property string monitorError: ""
  readonly property var selectedOutput: monitors.find(function(m) { return m.name === selectedMonitor }) || null
  readonly property int activeMonitorCount: Windows.activeMonitorCount(monitors)
  readonly property var monitorRecords: Windows.onMonitor(records, selectedOutput)
  readonly property var matchCounts: Windows.monitorMatches(records, monitors, filterText, mediaOnly)
  readonly property var elsewhere: Windows.matchesElsewhere(matchCounts, selectedMonitor)
  readonly property var block: selectedOutput ? Windows.monitorBlock(blockState.text(), selectedOutput) : undefined
  readonly property string monitorActionPath: Qt.resolvedUrl("monitor-action.py").toString().replace(/^file:\/\//, "")

  readonly property string pluginId: (manifest && manifest.id) || "romarchy.super-d"
  readonly property string appsPath: Qt.resolvedUrl("apps.py").toString().replace(/^file:\/\//, "")
  readonly property string mediaPath: Qt.resolvedUrl("media.py").toString().replace(/^file:\/\//, "")
  readonly property string tabsPath: Qt.resolvedUrl("browser-tabs.py").toString().replace(/^file:\/\//, "")
  readonly property string actionPath: Qt.resolvedUrl("window-action.sh").toString().replace(/^file:\/\//, "")
  readonly property string linkPath: Qt.resolvedUrl("link.py").toString().replace(/^file:\/\//, "")
  readonly property string stateDir: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/super-d"

  // Popup surface tokens, the same the Omarchy panels use.
  readonly property color background: Commons.Color.popups.background
  readonly property color foreground: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property color scrim: Commons.Color.menu.scrim
  readonly property var borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, root.sp(2)))
  readonly property color cursorFill: Style.selectedFillFor(foreground, accent)
  readonly property color hoverFill: Style.hoverFillFor(foreground, accent)
  readonly property color tileFill: Util.alpha(foreground, 0.035)
  readonly property color tileBorder: Util.alpha(foreground, 0.14)
  readonly property int radius: Math.round(Style.cornerRadius * uiScale)
  readonly property string fontFamily: Style.font.family

  function px(size) { return Math.max(8, Math.round((size + 4) * uiScale)) }
  function sp(size) { return Math.max(1, Math.round(Style.space(size) * uiScale)) }
  function tr(key) { return Strings.text(lang, key) }
  readonly property int pad: Math.round(Style.spacing.panelPadding * uiScale)
  readonly property int gap: root.sp(14)
  readonly property int tilePad: root.sp(14)
  readonly property int entryPad: root.sp(8)
  readonly property int iconSize: px(Style.font.title) + root.sp(8)
  readonly property int lineHeight: Math.max(iconSize, px(Style.font.body) + 4)
  readonly property int slotSize: px(Style.font.display)
  readonly property int chipHeight: px(Style.font.caption) + root.sp(12)
  readonly property int faviconSize: px(Style.font.caption) + root.sp(4)
  readonly property int maxTabs: 12
  readonly property int headerHeight: Math.max(root.sp(46), px(Style.font.heading) + root.sp(26))
  readonly property real footerHeight: footer.implicitHeight
  readonly property int columns: 3
  readonly property real innerMaxWidth: Math.floor(cardSize ? Math.min(cardSize.width, panel.width) : panel.width * 0.92 * Math.min(1, uiScale)) - 2 * pad - Border.left(borderSpec) - Border.right(borderSpec)
  readonly property int tileMaxWidth: cardSize ? panel.width : root.sp(600) + Math.round(88 * uiScale)
  readonly property real tileWidth: Math.floor(Math.min(tileMaxWidth, (innerMaxWidth - (columns - 1) * gap) / columns))
  readonly property real chipMaxWidth: Math.max(root.sp(110), tileWidth * 0.34)
  readonly property real gridWidth: columns * tileWidth + (columns - 1) * gap
  readonly property int windowCount: Windows.flat(groups).length
  readonly property string summary: filterText || mediaOnly
    ? tr("summaryFiltered").replace("%1", windowCount).replace("%2", monitorRecords.length)
    : windowCount + " " + tr(windowCount === 1 ? "windowOne" : "windowMany") + " · " + groups.length
      + " " + tr(groups.length === 1 ? "workspaceOne" : "workspaceMany")

  readonly property var focusedScreen: {
    var name = Hyprland.focusedMonitor ? Hyprland.focusedMonitor.name : ""
    for (var s of Quickshell.screens) if (s.name === name) return s
    return Quickshell.screens.length ? Quickshell.screens[0] : null
  }

  function open(payloadJson) {
    opened = true
    loaded = false
    selectedMonitor = ""
    monitorError = ""
    filterText = ""
    mediaOnly = false
    cursor = ""
    lastPointer = null
    records = []
    lastSnapshot = null
    groups = []
    // Desktop entries can change between summons; a fresh lookup is cheap.
    appCache = ({})
    optionsOpen = false
    menu = null
    launcher = null
    refresh()
    if (!appsProc.running) appsProc.running = true
    tellLink()
    Qt.callLater(function() { keyCatcher.forceActiveFocus() })
  }

  function close() {
    cancelDrag()
    opened = false
    refreshQueued = false
    snapshotProc.discard = true
    refreshTimer.stop()
    lateRefreshTimer.stop()
    mediaSoon.stop()
    loaded = false
    optionsOpen = false
    menu = null
    launcher = null
    naming = null
    tellLink()
  }

  function startNaming(key) {
    if (!key) return
    menu = null
    launcher = null
    naming = {key: key, text: workspaceNames[key] || ""}
    keyCatcher.forceActiveFocus()
  }

  function nameCursorTile() {
    var at = Windows.locateCell(rows, cursor)
    var cell = at ? rows[at.r][at.c] : null
    if (!cell) for (var row of rows) for (var c of row) if (!cell && c.group && c.group.current) cell = c
    startNaming(Windows.slotWorkspace(cell, base))
  }

  function setNamingText(text) {
    if (naming) naming = {key: naming.key, text: String(text).slice(0, Windows.NAME_MAX)}
  }

  function commitNaming() {
    if (!naming) return
    setWorkspaceName(naming.key, naming.text)
    naming = null
  }

  function setWorkspaceName(key, text) {
    workspaceNames = Windows.withName(workspaceNames, key, text)
    saveTimer.restart()
    if (filterText) rebuild()
  }

  function linkCommand() {
    return ["bash", "-c", "mkdir -p \"$1\" && chmod 700 \"$1\" && log=\"$1/link.log\" && "
      + "{ [ ! -f \"$log\" ] || [ \"$(stat -c%s \"$log\")\" -lt 1000000 ] || : > \"$log\"; } && shift && exec python3 -B \"$@\" 2>>\"$log\"",
      "bash", stateDir, linkPath, showDevices ? "--show" : "--no-show", shareWindows ? "--share" : "--no-share",
      allowControl ? "--control" : "--no-control", "--state", stateDir]
  }

  function startLink() {
    if (linkWanted && !linkProc.running) {
      linkProc.command = linkCommand()
      linkProc.running = true
    }
  }

  function restartLink() {
    if (linkProc.running) {
      linkRestart = true
      linkProc.running = false
    } else startLink()
  }

  function tellLink() {
    if (linkProc.running) linkProc.write("visible " + (opened ? 1 : 0) + "\n")
  }

  function linkMessage(line) {
    var data
    try { data = JSON.parse(line) } catch (e) { return }
    if (data && data.t === "result") { remoteResult(data); return }
    if (data && data.t === "apps" && data.device) {
      var known = Object.assign({}, remoteApps)
      known[data.device] = data.apps || []
      remoteApps = known
      return
    }
    if (!data || data.t !== "peers") return
    clock = Date.now() / 1000
    linkLocal = data.local || null
    peers = data.peers || []
    rebuildRemote(false)
  }

  function rebuildRemote(force) {
    if (dragAddress) {
      remotePending = true
      return
    }
    remotePending = false
    var shown = showDevices ? peers.filter(function(p) { return !!p.state }) : []
    var key = filterText + "\n" + mediaOnly + "\n" + JSON.stringify(remoteSelection) + "\n"
      + shown.map(function(p) { return p.ip + ":" + p.rev + ":" + p.stale }).join(",")
    if (!force && key === remoteKey) return
    remoteKey = key
    remoteViews = shown.map(function(p) {
      return {ip: p.ip, host: p.host, view: Windows.deviceView(p.state, appFor, filterText, remoteSelection[p.ip] || "", mediaOnly)}
    }).filter(function(r) { return !(filterText || mediaOnly) || r.view.matches > 0 })
  }

  function setShowDevices(value) {
    showDevices = value
    saveTimer.restart()
    rebuildRemote(true)
    restartLink()
  }

  function setDeviceCollapsed(host, value) {
    if (!host || value === collapsedDevices.indexOf(host) >= 0) return
    collapsedDevices = value ? collapsedDevices.concat([host]) : collapsedDevices.filter(function(h) { return h !== host })
    saveTimer.restart()
  }

  function setAllowControl(value) {
    allowControl = value
    saveTimer.restart()
    restartLink()
  }

  function remoteAct(device, message) {
    if (!linkProc.running || !device) return
    actSeq += 1
    linkProc.write("act " + JSON.stringify(Object.assign({}, message, {device: device, id: actSeq})) + "\n")
  }

  function remoteResult(data) {
    if (data.ok) return
    var text = actionError(data.error)
    if (!opened) {
      var p = peerByIp[data.device]
      Quickshell.execDetached(["notify-send", "-a", tr("appName"), (p ? p.host + ": " : "") + tr("errTitle"), text])
      return
    }
    var errors = Object.assign({}, remoteErrors)
    errors[data.device] = text
    remoteErrors = errors
    errorTimer.restart()
  }

  function remoteShow(device, win) {
    if (!linkProc.running || !device || !win) return
    actSeq += 1
    linkProc.write("show " + JSON.stringify({device: device, id: actSeq, address: win.address}) + "\n")
    dismiss()
  }

  function actionError(text) {
    var known = {"unknown window": "errWindow", "already there": "errThere", "control off": "errControl",
      "not connected": "errOffline", "connection lost": "errOffline", "unknown device": "errOffline",
      "timed out": "errTimeout", "unknown monitor": "errMonitor", "already shown": "errShown",
      "last monitor": "lastMonitor", "stream screen did not appear": "errStream", "stream setup failed": "errStream",
      "viewer failed": "errViewer", "unknown app": "errApp", "unknown player": "errPlayer", "no window appeared": "errNoWindow", "too many streams": "errStreams", "stream build failed": "errBuild", "close pending": "errClosePending"}
    return known[text] ? tr(known[text]) : tr("errFailed") + ": " + text
  }

  function selectRemoteMonitor(device, name) {
    var selection = Object.assign({}, remoteSelection)
    selection[device] = name
    remoteSelection = selection
    rebuildRemote(true)
  }

  function remoteToggleMonitor(device, view) {
    if (view && view.output && (view.output.disabled || view.active > 1))
      remoteAct(device, {op: "monitor", monitor: view.selected, action: view.output.disabled ? "enable" : "disable"})
  }

  function remoteFocusSlot(device, monitor, slot) {
    var where = Windows.slotSelector(slot)
    if (where && monitor) remoteAct(device, {op: "monitor-workspace", monitor: monitor, slot: Number(where)})
  }

  function remoteFocus(device, win) {
    if (win) remoteAct(device, {op: "focus", address: win.address})
  }

  function remoteClose(device, win) {
    if (win) remoteAct(device, {op: "close", address: win.address})
  }

  function remoteTab(device, win, index) {
    if (win && index >= 0 && index < win.tabs.length)
      remoteAct(device, index === win.activeTab ? {op: "focus", address: win.address}
        : {op: "tab", address: win.address, index: index, count: win.tabs.length})
  }

  function remoteWorkspace(device, group) {
    if (group && group.selector) remoteAct(device, {op: "workspace", target: group.selector})
  }

  function setShareWindows(value) {
    shareWindows = value
    saveTimer.restart()
    restartLink()
  }

  function setLang(value) {
    if (value !== "en" && value !== "de") return
    lang = value
    saveTimer.restart()
  }

  function peerStatus(p) {
    if (!p) return ""
    return p.stale ? tr("stale") : tr(p.status)
  }

  function localLines() {
    var l = linkLocal
    if (!l) return []
    var lines = [[tr("address"), l.ip ? l.ip + ":" + l.port : tr("noTailscale")]]
    if (l.sharing) {
      lines.push([tr("seenBy"), l.watchers.length ? l.watchers.join(", ") : tr("nobody")])
      lines.push([tr("capture"), Windows.formatMs(l.snapshotMs)])
      lines.push([tr("events"), String(l.events)])
      lines.push([tr("changes"), String(l.changes)])
      lines.push([tr("sent"), Windows.formatBytes(l.sent)])
      lines.push([tr("allowControl"), l.control ? tr("on") : tr("off")])
      lines.push([tr("actions"), tr("actionsCount").replace("%1", l.actionsServed).replace("%2", l.actionsRefused)])
    }
    for (var shown of l.showing || [])
      lines.push([tr("streamIn") + " \u00b7 " + shown.host, Windows.streamLine(shown.stats, tr("lostFrames"))])
    for (var sent of l.streaming || [])
      lines.push([tr("streamOut") + " \u00b7 " + sent.host, Windows.streamLine(sent.stats, tr("lostFrames"))])
    return lines
  }

  function peerLines(p) {
    if (!p || (p.status !== "connected" && !p.stale && !p.updates)) return [[tr("address"), p ? p.ip : ""]]
    var st = p.state || {}
    return [
      [tr("latency"), Windows.formatMs(p.rtt) + "  (" + tr("average") + " " + Windows.formatMs(p.rttAvg) + ")"],
      [tr("windows"), String((st.clients || []).length) + " · " + Windows.activeMonitorCount(st.monitors || [])
        + " " + tr("monitors")],
      [tr("connectedFor"), p.status === "connected" && p.since ? Windows.formatDuration(clock - p.since) : "–"],
      [tr("lastUpdate"), ago(p.lastUpdate)],
      [tr("updates"), String(p.updates)],
      [tr("received"), Windows.formatBytes(p.received)],
      [tr("reconnects"), String(p.reconnects)],
      [tr("remoteControl"), p.control ? tr("on") : tr("off")],
      [tr("address"), p.ip]
    ]
  }

  function ago(epoch) {
    return epoch ? tr("ago").replace("%1", Windows.formatDuration(clock - epoch)) : "–"
  }

  function dismiss() {
    close()
    if (shell && typeof shell.hide === "function") shell.hide(pluginId)
  }

  function refresh() {
    if (!opened) return
    if (dragAddress) dragPending = true
    else if (snapshotProc.running) refreshQueued = true
    else { snapshotProc.discard = false; snapshotProc.running = true }
    if (!mediaProc.running) mediaProc.running = true
  }

  function receive(raw) {
    if (!opened) return
    if (dragAddress) { dragPending = true; return }
    var data
    try { data = JSON.parse(raw) } catch (e) {
      refreshTimer.restart()
      return
    }
    var specials = {}
    var focused = {id: 0, selector: ""}
    var focusedName = ""
    for (var m of data.monitors || []) {
      if (m.focused && m.activeWorkspace) {
        focused = {id: m.activeWorkspace.id, selector: Windows.selector(m.activeWorkspace.id, m.activeWorkspace.name)}
        focusedName = m.name
      }
      if (m.specialWorkspace && m.specialWorkspace.name) specials[m.specialWorkspace.name] = true
    }
    monitors = data.monitors || []
    if (!monitors.some(function(m) { return m.name === selectedMonitor }))
      selectedMonitor = ((monitors.find(function(m) { return m.focused && !m.disabled }) || monitors[0]) || {name: ""}).name
    current = focused
    shownSpecials = specials
    lastSnapshot = data
    records = buildRecords(data)
    var first = !loaded
    loaded = true
    rebuild()
    if (first) cursor = filterText.trim() || mediaOnly ? Windows.bestMatch(Windows.flat(groups)) : Windows.initialAddress(monitorRecords)
  }

  function buildRecords(data) {
    return Windows.attachMedia(Windows.attachTabs(Windows.normalize(data.clients || [], appFor), data.tabs || []), media)
  }

  function receiveMedia(raw) {
    var list
    try { list = JSON.parse(raw) } catch (e) { return }
    if (!Array.isArray(list) || JSON.stringify(list) === JSON.stringify(media)) return
    media = list
    if (!opened || !lastSnapshot || dragAddress) return
    records = buildRecords(lastSnapshot)
    rebuild()
  }

  function toggleMedia(device, info) {
    if (!info || !info.player || !info.control) return
    if (device) remoteAct(device, {op: "media", player: info.player})
    else {
      Quickshell.execDetached(["bash", "-c", "mkdir -p \"$1\" && chmod 700 \"$1\" && exec python3 -B \"$2\" toggle \"$3\" 2>>\"$1/actions.log\"",
        "bash", stateDir, mediaPath, info.player])
      mediaSoon.restart()
    }
  }

  function rebuild() {
    groups = Windows.group(Windows.filter(monitorRecords, filterText, workspaceNames, mediaOnly), selectedOutput && selectedOutput.activeWorkspace ? selectedOutput.activeWorkspace.id : 0)
    if (!Windows.locate(groups, cursor))
      cursor = Windows.locate(groups, fallbackCursor) ? fallbackCursor : (Windows.flat(Windows.ordered(rows))[0] || {address: ""}).address
    fallbackCursor = ""
  }

  function setFilter(text) {
    menu = null
    launcher = null
    filterText = text
    cursor = ""
    rebuild()
    if (text.trim()) cursor = Windows.bestMatch(Windows.flat(groups)) || cursor
    rebuildRemote(false)
  }

  function setMediaOnly(value) {
    menu = null
    launcher = null
    mediaOnly = value
    rebuild()
    rebuildRemote(true)
    if (value) {
      var list = Windows.flat(groups)
      var playing = list.filter(function(w) {
        return (w.media && w.media.playing) || (w.mediaTab >= 0 && w.tabs[w.mediaTab].media.playing)
      })
      cursor = Windows.bestMatch(playing.length ? playing : list) || cursor
    }
  }

  function nextMedia() {
    if (!mediaOnly) { setMediaOnly(true); return }
    var list = Windows.mediaAddresses(Windows.flat(Windows.ordered(rows)))
    if (!list.length) return
    cursor = list[(list.indexOf(cursor) + 1) % list.length]
  }

  function toggleCursorMedia() {
    var w = Windows.find(groups, cursor)
    if (w) toggleMedia("", w.media || (w.mediaTab >= 0 ? w.tabs[w.mediaTab].media : null))
  }

  function move(direction) {
    cursor = Windows.navigate(rows, cursor, direction)
  }

  function selectSlot(slot) {
    var address = Windows.slotAddress(rows, slot, cursor)
    if (address) cursor = address
  }

  function appFor(cls) {
    if (appCache[cls]) return appCache[cls]
    var entry = cls ? DesktopEntries.heuristicLookup(cls) : null
    var icon = entry && entry.icon ? String(entry.icon) : ""
    var source = icon.charAt(0) === "/" ? Util.fileUrl(icon) : (icon ? Quickshell.iconPath(icon, true) : "")
    if (!source && cls) source = Quickshell.iconPath(cls, true)
    var info = {name: entry && entry.name ? String(entry.name) : Windows.prettyClass(cls), icon: source || ""}
    appCache[cls] = info
    return info
  }

  // Detached processes have no console; failures go to actions.log.
  function run(args) {
    Quickshell.execDetached(["bash", "-c", "mkdir -p \"$1\" && chmod 700 \"$1\" && log=\"$1/actions.log\" && shift && exec bash \"$@\" 2>>\"$log\"",
      "bash", stateDir, actionPath].concat(args))
  }

  function specialFor(w) {
    return w.special && !shownSpecials[w.workspaceName] ? w.workspaceName.replace(/^special:?/, "") : ""
  }

  function jump(address) {
    var w = Windows.find(groups, address)
    if (!w) return
    if (Windows.isMinimized(w.workspaceName) && current.selector) { bring(address); return }
    if (w.hit >= 0 && w.hit !== w.activeTab) { jumpTab(address, w.hit); return }
    dismiss()
    run(["focus", w.address, specialFor(w)])
  }

  function jumpTab(address, index) {
    var w = Windows.find(groups, address)
    if (!w || index < 0 || index >= w.tabs.length) return
    dismiss()
    if (index === w.activeTab) run(["focus", w.address, specialFor(w)])
    else run(["tab", w.address, String(index), String(w.tabs.length), specialFor(w)])
  }

  function bring(address) {
    var w = Windows.find(groups, address)
    if (!w) return
    if (!current.selector) { jump(address); return }
    dismiss()
    run(["bring", w.address, current.selector])
  }

  function moveWindow(address, target) {
    if (!selectedOutput || selectedOutput.disabled) return false
    if (!Windows.moveAllowed(Windows.find(groups, address), target)) return false
    run(["move", address, target, selectedMonitor])
    refreshTimer.restart()
    lateRefreshTimer.restart()
    return true
  }

  function moveToMonitor(name, address) {
    var win = Windows.find(groups, address || cursor)
    var monitor = monitors.find(function(m) { return m.name === name })
    var target = Windows.monitorDestination(win, monitor)
    if (!target) return
    run(["move", win.address, target, name])
    selectMonitor(name)
    fallbackCursor = win.address
    refreshTimer.restart()
    lateRefreshTimer.restart()
  }

  function moveToSlot(slot) {
    moveWindow(cursor, Windows.cellTarget(Windows.findCell(rows, slot), base))
  }

  function pointerMoved(item, x, y) {
    var point = item.mapToItem(null, x, y)
    var moved = !!lastPointer && (lastPointer.x !== point.x || lastPointer.y !== point.y)
    lastPointer = point
    return moved
  }

  function beginDrag(win, point, device) {
    menu = null
    launcher = null
    dragWin = win
    dragPoint = point
    dragDevice = device || ""
    dragAddress = win.address
  }

  function cancelDrag() {
    var pending = dragPending
    dragAddress = ""
    dragDevice = ""
    dragWin = null
    dropTile = null
    dropMonitor = ""
    dropRemoteMonitor = null
    dragPending = false
    if (pending && opened) refresh()
    if (remotePending) rebuildRemote(true)
  }

  function finishDrag() {
    var address = dragAddress
    var device = dragDevice
    var tile = dropTile
    var monitor = dropMonitor
    var remoteMonitor = dropRemoteMonitor
    var dragged = dragWin
    if (device) {
      cancelDrag()
      var where = remoteMonitor ? Windows.monitorDestination(dragged, remoteMonitor) : tile ? Windows.cellTarget(tile.cell, tile.base) : ""
      var output = remoteMonitor ? remoteMonitor.name : tile ? tile.monitorName : ""
      if (Windows.moveAllowed(dragged, where) && output)
        remoteAct(device, {op: "move", address: address, target: where, monitor: output})
      return
    }
    var target = tile ? Windows.cellTarget(tile.cell, base) : ""
    var win = Windows.find(groups, address)
    cancelDrag()
    if (monitor) moveToMonitor(monitor, address)
    else if (Windows.moveAllowed(win, target)) moveWindow(address, target)
  }

  function closeWindow(address) {
    if (!Windows.find(groups, address)) return
    fallbackCursor = Windows.neighbor(rows, address)
    run(["close", address])
    refreshTimer.restart()
  }

  function focusSlot(slot) {
    if (!selectedOutput || selectedOutput.disabled) return
    var where = Windows.slotSelector(slot)
    if (!where) return
    dismiss()
    run(["monitor-workspace", selectedMonitor, where])
  }

  function focusWorkspace(group) {
    if (Windows.isMinimized(group.name)) return
    if (group.special) {
      dismiss()
      if (!shownSpecials[group.name]) run(["special", group.name.replace(/^special:?/, "")])
    } else if (group.selector) {
      dismiss()
      run(["workspace", group.selector])
    }
  }

  function windowFor(device, address) {
    if (!device) return Windows.find(groups, address)
    var r = remoteViews.find(function(v) { return v.ip === device })
    if (!r) return null
    for (var row of r.view.rows)
      for (var c of row)
        for (var w of (c.group ? c.group.windows : []))
          if (w.address === address) return w
    return null
  }

  function openMenu(item, x, y, device, win) {
    if (!win || !item) return
    var r = device ? remoteViews.find(function(v) { return v.ip === device }) : null
    if (device && !r) return
    var point = item.mapToItem(card, x, y)
    optionsOpen = false
    launcher = null
    menuIndex = 0
    menu = {device: device || "", win: win, items: Windows.windowMenu(win, r ? r.view.monitors : monitors, !!device),
      x: point.x, y: point.y}
    keyCatcher.forceActiveFocus()
  }

  function openCursorMenu() {
    var entry = cursorEntry
    if (entry && entry.win && entry.win.address === cursor) openMenu(entry, sp(24), entry.height, "", entry.win)
  }

  function menuLabel(item) {
    return item.action === "monitor" ? tr(item.key).replace("%1", item.label) : tr(item.key)
  }

  function stepMenu(delta) {
    if (menu && menu.items.length) menuIndex = (menuIndex + delta + menu.items.length) % menu.items.length
  }

  function runMenu(item) {
    var m = menu
    menu = null
    if (!m || !item) return
    var win = m.win
    if (m.device) {
      if (item.action === "focus") remoteFocus(m.device, win)
      else if (item.action === "show") remoteShow(m.device, win)
      else if (item.action === "fullscreen") remoteAct(m.device, {op: "fullscreen", address: win.address, action: item.state})
      else if (item.action === "monitor") remoteAct(m.device, {op: "move", address: win.address, target: item.target, monitor: item.monitor})
      else if (item.action === "close") remoteClose(m.device, win)
      return
    }
    if (item.action === "focus") jump(win.address)
    else if (item.action === "bring") bring(win.address)
    else if (item.action === "fullscreen") fullscreenWindow(win.address, item.state)
    else if (item.action === "monitor") moveToMonitor(item.monitor, win.address)
    else if (item.action === "close") closeWindow(win.address)
  }

  function fullscreenWindow(address, state) {
    var w = Windows.find(groups, address)
    if (!w || (state !== "set" && state !== "unset")) return
    dismiss()
    run(["focus-fullscreen", w.address, state, specialFor(w)])
  }

  function appIcon(app) {
    var icon = String((app && app.icon) || "")
    if (icon.charAt(0) === "/") return Util.fileUrl(icon)
    return (icon ? Quickshell.iconPath(icon, true) : "") || Quickshell.iconPath("application-x-executable", true)
  }

  function openLauncher(item, x, y, device, cell, base, monitor) {
    var target = Windows.launchTarget(cell, base)
    if (!item || !target || !monitor) return
    var point = item.mapToItem(card, x, y)
    optionsOpen = false
    menu = null
    launcherQuery = ""
    launcherIndex = 0
    launcher = {device: device || "", target: target, monitor: monitor, label: cell.slot || target, x: point.x, y: point.y}
    if (device && linkProc.running) linkProc.write("visible 1\n")
    keyCatcher.forceActiveFocus()
  }

  function openCursorLauncher() {
    if (!selectedOutput || selectedOutput.disabled) return
    var at = Windows.locateCell(rows, cursor)
    var cell = at ? rows[at.r][at.c] : null
    if (!cell) for (var row of rows) for (var c of row) if (!cell && c.group && c.group.current) cell = c
    if (!cell) cell = Windows.findCell(rows, "1")
    var item = cursorEntry && at ? cursorEntry : header
    openLauncher(item, at ? sp(24) : header.width / 2 - sp(210), item.height, "", cell, base, selectedMonitor)
  }

  function setLauncherQuery(text) {
    launcherQuery = text
    launcherIndex = 0
  }

  function stepLauncher(delta) {
    var count = launcherApps.length
    if (count) launcherIndex = (launcherIndex + delta + count) % count
  }

  function launchApp(app, show) {
    var l = launcher
    launcher = null
    if (!l || !app) return
    if (l.device) {
      if (!linkProc.running) return
      actSeq += 1
      linkProc.write("launch " + JSON.stringify({device: l.device, id: actSeq, app: app.id, target: l.target,
        monitor: l.monitor, show: !!show}) + "\n")
      if (show) dismiss()
      return
    }
    dismiss()
    run(["launch", app.id, l.target, l.monitor, "follow", (app.classes || []).join(",")])
  }

  function launchSearch(app) {
    if (!app || !searchTarget || !selectedOutput || selectedOutput.disabled) return
    launcher = {device: "", target: searchTarget, monitor: selectedMonitor, label: searchLabel, x: 0, y: 0}
    launchApp(app, false)
  }

  function changeZoom(delta) {
    zoom = delta === 0 ? defaultZoom : Math.max(-4, Math.min(8, zoom + delta))
    saveTimer.restart()
  }

  function reveal(item) {
    if (!item || flick.height <= 0) return
    var top = item.mapToItem(grid, 0, 0).y
    var upper = top - tilePad - slotSize
    var lower = top + item.height + gap
    var maxY = Math.max(0, flick.contentHeight - flick.height)
    if (upper < flick.contentY) flick.contentY = Math.max(0, upper)
    else if (lower > flick.contentY + flick.height) flick.contentY = Math.min(maxY, lower - flick.height)
  }

  Process {
    id: appsProc
    property bool loaded: false
    command: ["python3", "-B", root.appsPath]
    stdout: StdioCollector {
      onStreamFinished: {
        try { root.localApps = JSON.parse(text) } catch (e) { root.localApps = [] }
        appsProc.loaded = true
      }
    }
  }

  Process {
    id: snapshotProc
    property bool discard: false
    command: ["bash", "-c", "printf '{\"clients\":'; hyprctl -j clients; printf ',\"monitors\":'; hyprctl -j monitors all; "
      + "tabs=$(python3 \"$1\" 2>/dev/null) || tabs='[]'; printf ',\"tabs\":%s}' \"${tabs:-[]}\"", "bash", root.tabsPath]
    stdout: StdioCollector { onStreamFinished: if (!snapshotProc.discard) root.receive(text) }
    onExited: if (root.refreshQueued) { root.refreshQueued = false; Qt.callLater(root.refresh) }
  }

  // Window titles change often (terminals, players); one refresh per burst.
  Connections {
    target: Hyprland
    enabled: root.opened
    function onRawEvent(event) {
      if (/^(openwindow|closewindow|movewindow|windowtitle|workspace|renameworkspace|activespecial|monitor|moveworkspace|createworkspace|destroyworkspace|focusedmon)/.test(event.name)) {
        refreshTimer.restart()
        lateRefreshTimer.restart()
      }
    }
  }
  Connections {
    target: Quickshell
    enabled: root.opened
    function onScreensChanged() { root.dismiss() }
  }
  Timer { id: refreshTimer; interval: 150; onTriggered: root.refresh() }
  Timer { id: mediaSoon; interval: 300; onTriggered: if (!mediaProc.running) mediaProc.running = true }
  Timer { interval: 2000; repeat: true; running: root.opened; onTriggered: if (!mediaProc.running) mediaProc.running = true }

  Process {
    id: mediaProc
    command: ["python3", "-B", root.mediaPath]
    stdout: StdioCollector { onStreamFinished: root.receiveMedia(text) }
  }
  Timer { id: lateRefreshTimer; interval: 3000; onTriggered: root.refresh() }

  FileView {
    id: blockState
    path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/omarchy/monitors/workspaces"
    printErrors: false
    watchChanges: true
    blockLoading: true
    onFileChanged: { reload(); if (root.opened) root.refresh() }
  }

  function selectMonitor(name) {
    cancelDrag()
    menu = null
    launcher = null
    naming = null
    selectedMonitor = name
    cursor = ""
    rebuild()
    flick.contentY = 0
    keyCatcher.forceActiveFocus()
  }

  function toggleMonitor() {
    if (!selectedOutput || monitorProc.running) return
    if (!selectedOutput.disabled && activeMonitorCount <= 1) return
    monitorError = ""
    monitorProc.command = ["python3", monitorActionPath, selectedMonitor, selectedOutput.disabled ? "enable" : "disable"]
    monitorProc.running = true
  }

  Process {
    id: monitorProc
    stderr: StdioCollector {
      onStreamFinished: if (text.trim()) {
        console.error("Super-D monitor action: " + text)
        monitorLog.command = ["python3", "-c", "import pathlib,sys; p=pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True,exist_ok=True); p.parent.chmod(0o700); p.open('a').write(sys.argv[2])", root.stateDir + "/actions.log", text]
        monitorLog.running = true
      }
    }
    onExited: function(exitCode, exitStatus) {
      if (exitCode !== 0) root.monitorError = root.tr("monitorError")
      root.selectedMonitor = ""
      root.refresh()
      lateRefreshTimer.restart()
    }
  }
  Process { id: monitorLog }

  FileView {
    path: root.stateDir + "/view.json"
    printErrors: false
    onLoaded: {
      try {
        var view = JSON.parse(text())
        if (!view || typeof view !== "object" || Array.isArray(view)) return
        var z = Number(view.zoom)
        if (isFinite(z)) root.zoom = Math.max(-4, Math.min(8, Math.round(z)))
        root.cardSize = Windows.cleanSize(view.cardSize)
        if (view.lang === "en" || view.lang === "de") root.lang = view.lang
        if (typeof view.showDevices === "boolean") root.showDevices = view.showDevices
        if (typeof view.shareWindows === "boolean") root.shareWindows = view.shareWindows
        if (typeof view.allowControl === "boolean") root.allowControl = view.allowControl
        root.workspaceNames = Windows.cleanNames(view.workspaceNames)
        if (Array.isArray(view.collapsedDevices))
          root.collapsedDevices = view.collapsedDevices.filter(function(h) { return typeof h === "string" && h !== "" })
      } catch (e) { return }
      root.settingsReady = true
    }
    onLoadFailed: function(error) { root.settingsReady = error === FileViewError.FileNotFound }
  }
  onLinkWantedChanged: linkWanted ? startLink() : (linkProc.running = false)
  Timer {
    id: saveTimer
    interval: 400
    onTriggered: {
      if (!root.settingsReady) return
      if (saveProc.running) restart()
      else saveProc.running = true
    }
  }
  Process {
    id: saveProc
    onExited: function(code, status) { root.saveFailed = code !== 0 || status !== 0 }
    command: ["sh", "-c", "mkdir -p \"$1\" && chmod 700 \"$1\" && printf '%s\\n' \"$2\" > \"$1/view.json.$$\""
      + " && mv -fT \"$1/view.json.$$\" \"$1/view.json\" || { rm -f \"$1/view.json.$$\"; exit 1; }", "sh", root.stateDir,
      JSON.stringify({zoom: root.zoom, lang: root.lang, showDevices: root.showDevices, shareWindows: root.shareWindows,
        allowControl: root.allowControl, cardSize: root.cardSize, collapsedDevices: root.collapsedDevices, workspaceNames: root.workspaceNames})]
  }

  Process {
    id: linkProc
    stdinEnabled: true
    stdout: SplitParser { onRead: function(line) { root.linkMessage(line) } }
    onRunningChanged: if (running) root.tellLink()
    onExited: {
      root.peers = []
      root.linkLocal = null
      root.rebuildRemote(true)
      if (root.linkRestart) {
        root.linkRestart = false
        Qt.callLater(root.startLink)
      } else if (root.linkWanted) linkRetry.restart()
    }
  }
  Timer { id: linkRetry; interval: 3000; onTriggered: root.startLink() }
  Timer { id: errorTimer; interval: 5000; onTriggered: root.remoteErrors = ({}) }

  Shortcut {
    id: shortcut
    pluginId: "romarchy.super-d"
    pluginName: "Super-D"
    purpose: ({en: Strings.text("en", "shortcutPurpose"), de: Strings.text("de", "shortcutPurpose")})
    defaultKeys: "SUPER + D"
    command: "omarchy-shell shell toggle romarchy.super-d"
    lang: root.lang
    ask: root.settingsReady
    set: ({
      title: {en: Strings.text("en", "keypadTitle"), de: Strings.text("de", "keypadTitle")},
      text: {en: Strings.text("en", "keypadText"), de: Strings.text("de", "keypadText")},
      summary: {en: [1, 2, 3].map(function(n) { return Strings.text("en", "keypadLine" + n) }),
        de: [1, 2, 3].map(function(n) { return Strings.text("de", "keypadLine" + n) })},
      binds: Windows.keypadBinds()
    })
  }

  IpcHandler {
    target: "super-d"
    function status(): string {
      return JSON.stringify({opened: root.opened, loaded: root.loaded, filter: root.filterText, cursor: root.cursor,
        selectedMonitor: root.selectedMonitor, monitors: root.monitors, monitorError: root.monitorError, block: root.block,
        columns: root.columns, zoom: root.zoom, uiScale: root.uiScale, cardWidth: card.width, cardHeight: card.height, cardScale: card.scale, current: root.current, base: root.base, dragging: root.dragAddress,
        menu: root.menu ? {device: root.menu.device, address: root.menu.win.address, index: root.menuIndex,
          items: root.menu.items.map(root.menuLabel)} : null,
        matchCounts: root.matchCounts, elsewhere: root.elsewhere, mediaOnly: root.mediaOnly,
        launcher: root.launcher ? {device: root.launcher.device, target: root.launcher.target, monitor: root.launcher.monitor,
          query: root.launcherQuery, index: root.launcherIndex, loading: root.launcherLoading,
          apps: root.launcherApps.map(function(a) { return a.id })} : null,
        apps: root.localApps.length, remoteApps: Object.keys(root.remoteApps).map(function(k) { return k + ":" + root.remoteApps[k].length }),
        searchApps: root.searchApps.map(function(a) { return a.id }), searchTarget: root.searchTarget,
        optionsOpen: root.optionsOpen, showDevices: root.showDevices, shareWindows: root.shareWindows,
        allowControl: root.allowControl, remoteErrors: root.remoteErrors, collapsedDevices: root.collapsedDevices,
        workspaceNames: root.workspaceNames, naming: root.naming,
        link: {running: linkProc.running, local: root.linkLocal},
        devices: root.peers.map(function(p) {
          return {host: p.host, ip: p.ip, status: p.status, stale: p.stale, rtt: p.rtt, control: p.control,
            windows: p.state ? (p.state.clients || []).length : 0}
        }),
        remote: root.remoteViews.map(function(r) {
          return {host: r.host, ip: r.ip, windows: r.view.windows, total: r.view.total, selected: r.view.selected,
            monitors: r.view.monitors.map(function(m) { return m.name + (m.disabled ? " off" : "") }),
            slots: r.view.rows.map(function(row) { return row.map(function(c) { return c.slot + (c.group ? "*" : "") }) })}
        }),
        offset: [card.anchors.horizontalCenterOffset, card.anchors.verticalCenterOffset],
        groups: root.groups.map(function(g) {
          return {key: g.key, badge: g.badge, label: g.label, current: g.current,
            windows: g.windows.map(function(w) {
              return {address: w.address, app: w.app, title: w.title, icon: w.icon !== "", tabs: w.tabs.length, activeTab: w.activeTab, hit: w.hit,
                media: w.media, mediaTab: w.mediaTab, tabMedia: w.mediaTab >= 0 ? w.tabs[w.mediaTab].media : null, stack: w.stack, front: w.front}
            })}
        })})
    }
    function monitor(name: string): void { root.selectMonitor(name) }
    function moveToMonitor(name: string): void { root.moveToMonitor(name) }
    function toggleMonitor(): void { root.toggleMonitor() }
    function filter(text: string): void { root.setFilter(text) }
    function move(direction: string): void { root.move(direction) }
    function slot(name: string): void { root.selectSlot(name) }
    function slots(): string {
      return JSON.stringify(root.rows.map(function(row) { return row.map(function(c) { return c.slot + (c.group ? "*" : "") }) }))
    }
    function select(address: string): void { if (Windows.locate(root.groups, address)) root.cursor = address }
    function activate(mode: string): void {
      if (mode === "bring") root.bring(root.cursor)
      else if (mode === "close") root.closeWindow(root.cursor)
      else root.jump(root.cursor)
    }
    function contextMenu(device: string, address: string): void {
      var win = root.windowFor(device, address)
      if (win) root.openMenu(card, card.width / 2, card.height / 3, device, win)
    }
    function mediaFilter(on: bool): void { root.setMediaOnly(on) }
    function nextMedia(): void { root.nextMedia() }
    function playPause(device: string, address: string): void {
      var win = root.windowFor(device, address)
      if (win) root.toggleMedia(device, win.media || (win.mediaTab >= 0 ? win.tabs[win.mediaTab].media : null))
    }
    function menuPick(index: int): void { if (root.menu) root.runMenu(root.menu.items[index]) }
    function launcherOpen(device: string, slot: string): void {
      if (!device) {
        root.openLauncher(card, card.width / 2, card.height / 3, "", Windows.findCell(root.rows, slot), root.base, root.selectedMonitor)
        return
      }
      var r = root.remoteViews.find(function(v) { return v.ip === device })
      if (r) root.openLauncher(card, card.width / 2, card.height / 3, device, Windows.findCell(r.view.rows, slot), r.view.base, r.view.selected)
    }
    function launcherFilter(text: string): void { if (root.launcher) root.setLauncherQuery(text) }
    function launcherPick(index: int, show: bool): void { if (root.launcher) root.launchApp(root.launcherApps[index], show) }
    function launchSearch(index: int): void { root.launchSearch(root.searchApps[index]) }
    function zoom(delta: int): void { root.changeZoom(delta) }
    function shortcut(): string { return shortcut.statusJson() }
    function shortcutUse(keys: string): bool { return shortcut.accept(keys) }
    function shortcutNone(): void { shortcut.decline() }
    function shortcutChoose(): void { shortcut.open() }
    function keypadUse(): void { shortcut.setAccept() }
    function keypadNone(): void { shortcut.setDecline() }
    function keypadChoose(): void { shortcut.openSet() }
    function rename(slot: string): void { root.startNaming(Windows.slotWorkspace(Windows.findCell(root.rows, slot), root.base)) }
    function nameKey(text: string): void { root.setNamingText(text) }
    function nameDone(save: bool): void { if (save) root.commitNaming(); else root.naming = null }
    function options(open: bool): void { root.optionsOpen = open && root.opened }
    function act(device: string, message: string): void {
      try { root.remoteAct(device, JSON.parse(message)) } catch (e) {}
    }
    function show(device: string, address: string): void { root.remoteShow(device, {address: address}) }
    function control(allow: bool): void { if (allow !== root.allowControl) root.setAllowControl(allow) }
    function remoteMonitor(device: string, name: string): void { root.selectRemoteMonitor(device, name) }
    function collapse(host: string, collapsed: bool): void { root.setDeviceCollapsed(host, collapsed) }
    function devices(show: bool, share: bool): void {
      if (show !== root.showDevices) root.setShowDevices(show)
      if (share !== root.shareWindows) root.setShareWindows(share)
    }
    function moveTo(address: string, slot: string): void {
      root.moveWindow(address, Windows.cellTarget(Windows.findCell(root.rows, slot), root.base))
    }
  }

  PanelWindow {
    id: panel
    visible: root.opened && !!root.focusedScreen
    screen: root.focusedScreen
    anchors { top: true; bottom: true; left: true; right: true }
    color: "transparent"
    WlrLayershell.namespace: "romarchy-super-d"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
    exclusionMode: ExclusionMode.Ignore

    Rectangle { anchors.fill: parent; color: root.scrim }
    MouseArea { anchors.fill: parent; onClicked: root.dismiss() }

    BorderSurface {
      id: card
      anchors.centerIn: parent
      anchors.horizontalCenterOffset: Windows.clampOffset(root.cardOffset.x, panel.width, width)
      anchors.verticalCenterOffset: Windows.clampOffset(root.cardOffset.y, panel.height, height)
      width: root.cardSize ? Math.min(root.cardSize.width, panel.width) : root.gridWidth + card.contentLeftInset + card.contentRightInset
      height: root.cardSize ? Math.min(root.cardSize.height, panel.height) : Math.min(Math.floor(panel.height * 0.92), root.headerHeight + monitorBar.height + root.gap * 2 + Math.max(grid.implicitHeight, root.sp(120))
        + root.gap + root.footerHeight + card.contentTopInset + card.contentBottomInset)
      radius: root.radius
      color: root.background
      borderSpec: root.borderSpec
      padding: root.pad
      opacity: root.loaded ? 1 : 0
      Behavior on opacity { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

      MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

      Repeater {
        model: [
          {left: true, top: true}, {top: true}, {right: true, top: true}, {right: true},
          {right: true, bottom: true}, {bottom: true}, {left: true, bottom: true}, {left: true}
        ]

        MouseArea {
          required property var modelData
          readonly property int edge: root.sp(6)
          readonly property int corner: root.sp(18)
          readonly property bool sideX: !!(modelData.left || modelData.right)
          readonly property bool sideY: !!(modelData.top || modelData.bottom)
          property point pressPoint: Qt.point(0, 0)
          property var start: null
          z: 100
          x: modelData.right ? card.width - width : 0
          y: modelData.bottom ? card.height - height : 0
          width: sideX ? (sideY ? corner : edge) : card.width
          height: sideY ? (sideX ? corner : edge) : card.height
          hoverEnabled: true
          cursorShape: sideX && sideY
            ? ((modelData.left && modelData.top) || (modelData.right && modelData.bottom) ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor)
            : sideX ? Qt.SizeHorCursor : Qt.SizeVerCursor
          onPressed: function(event) {
            pressPoint = mapToItem(null, event.x, event.y)
            start = {width: card.width, height: card.height, x: card.anchors.horizontalCenterOffset, y: card.anchors.verticalCenterOffset}
          }
          onPositionChanged: function(event) {
            if (!pressed || !start) return
            var point = mapToItem(null, event.x, event.y)
            var next = Windows.resizeCard(start, point.x - pressPoint.x, point.y - pressPoint.y, modelData,
              {minWidth: root.cardMinWidth, minHeight: root.cardMinHeight, maxWidth: panel.width, maxHeight: panel.height})
            root.cardSize = {width: next.width, height: next.height}
            root.cardOffset = Qt.point(Windows.clampOffset(next.x, panel.width, next.width), Windows.clampOffset(next.y, panel.height, next.height))
          }
          onReleased: if (start) { start = null; saveTimer.restart() }
          onDoubleClicked: { root.cardSize = null; saveTimer.restart() }
        }
      }

      Item {
        id: keyCatcher
        anchors.fill: parent
        focus: true
        Keys.priority: Keys.BeforeItem
        Keys.onPressed: function(event) {
          var ctrl = event.modifiers & Qt.ControlModifier
          var shift = event.modifiers & Qt.ShiftModifier
          var keypad = event.modifiers & Qt.KeypadModifier
          var alt = event.modifiers & Qt.AltModifier
          if (root.optionsOpen) {
            if (event.key === Qt.Key_Escape || (ctrl && event.key === Qt.Key_Comma && !event.isAutoRepeat))
              root.optionsOpen = false
          } else if (root.dragAddress) {
            if (event.key === Qt.Key_Escape) root.cancelDrag()
          } else if (root.menu) {
            if (event.key === Qt.Key_Escape || event.key === Qt.Key_Menu) root.menu = null
            else if (event.key === Qt.Key_Up || event.key === Qt.Key_Backtab) root.stepMenu(-1)
            else if (event.key === Qt.Key_Down || event.key === Qt.Key_Tab) root.stepMenu(1)
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.runMenu(root.menu.items[root.menuIndex])
          } else if (root.launcher) {
            if (event.key === Qt.Key_Escape) root.launcher = null
            else if (event.key === Qt.Key_Up || event.key === Qt.Key_Backtab) root.stepLauncher(-1)
            else if (event.key === Qt.Key_Down || event.key === Qt.Key_Tab) root.stepLauncher(1)
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)
              root.launchApp(root.launcherApps[root.launcherIndex], shift && !!root.launcher.device)
            else if (Util.editsFilter(event, root.launcherQuery)) root.setLauncherQuery(Util.editedFilter(event, root.launcherQuery))
            else if (!ctrl && event.text && event.text.length === 1
                && event.text.charCodeAt(0) >= 32 && event.text.charCodeAt(0) !== 127)
              root.setLauncherQuery(root.launcherQuery + event.text)
            else return
          } else if (root.naming) {
            if (event.key === Qt.Key_Escape) root.naming = null
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.commitNaming()
            else if (Util.editsFilter(event, root.naming.text)) root.setNamingText(Util.editedFilter(event, root.naming.text))
            else if (!ctrl && event.text && event.text.length === 1
                && event.text.charCodeAt(0) >= 32 && event.text.charCodeAt(0) !== 127)
              root.setNamingText(root.naming.text + event.text)
          } else if (event.key === Qt.Key_F2) root.nameCursorTile()
          else if (ctrl && event.key === Qt.Key_N) root.openCursorLauncher()
          else if (ctrl && event.key === Qt.Key_M) root.nextMedia()
          else if (ctrl && event.key === Qt.Key_Space) root.toggleCursorMedia()
          else if (ctrl && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) root.launchSearch(root.searchApps[0])
          else if (event.key === Qt.Key_Menu || (shift && event.key === Qt.Key_F10)) root.openCursorMenu()
          else if (alt && event.key >= Qt.Key_0 && event.key <= Qt.Key_9) root.moveToSlot(String(event.key - Qt.Key_0))
          else if (alt && event.key === Qt.Key_S) root.moveToSlot("S")
          else if (ctrl && event.key === Qt.Key_Comma && !event.isAutoRepeat) root.optionsOpen = true
          else if (event.key === Qt.Key_Escape) {
            if (root.filterText) root.setFilter("")
            else if (root.mediaOnly) root.setMediaOnly(false)
            else root.dismiss()
          } else if (ctrl && (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal)) root.changeZoom(1)
          else if (ctrl && event.key === Qt.Key_Minus) root.changeZoom(-1)
          else if (ctrl && event.key === Qt.Key_0) root.changeZoom(0)
          else if (keypad && !ctrl && event.key >= Qt.Key_0 && event.key <= Qt.Key_9) root.selectSlot(String(event.key - Qt.Key_0))
          else if (Util.editsFilter(event, root.filterText)) root.setFilter(Util.editedFilter(event, root.filterText))
          else if (event.key === Qt.Key_Up) root.move("up")
          else if (event.key === Qt.Key_Down) root.move("down")
          else if (event.key === Qt.Key_Left) root.move("left")
          else if (event.key === Qt.Key_Right) root.move("right")
          else if (event.key === Qt.Key_Tab) root.move("next")
          else if (event.key === Qt.Key_Backtab) root.move("prev")
          else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (!root.cursor && root.searchApps.length) root.launchSearch(root.searchApps[0])
            else if (shift) root.bring(root.cursor)
            else root.jump(root.cursor)
          } else if (event.key === Qt.Key_Delete) root.closeWindow(root.cursor)
          else if (!ctrl && event.text && event.text.length === 1
              && event.text.charCodeAt(0) >= 32 && event.text.charCodeAt(0) !== 127)
            root.setFilter(root.filterText + event.text)
          else return
          event.accepted = true
        }
      }

      Item {
        anchors.fill: parent
        anchors.topMargin: card.contentTopInset
        anchors.rightMargin: card.contentRightInset
        anchors.bottomMargin: card.contentBottomInset
        anchors.leftMargin: card.contentLeftInset

        Rectangle {
          id: header
          width: parent.width
          height: root.headerHeight
          radius: Math.min(root.radius, root.sp(10))
          gradient: Gradient {
            GradientStop { position: 0; color: Util.alpha(root.foreground, 0.07) }
            GradientStop { position: 1; color: Util.alpha(root.foreground, 0.03) }
          }
          border.width: 1
          border.color: root.filterText ? Util.alpha(root.accent, 0.75) : Util.alpha(root.foreground, 0.12)
          Behavior on border.color { ColorAnimation { duration: 120 } }

          MouseArea {
            id: headerMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            property point pressPoint: Qt.point(0, 0)
            property point startOffset: Qt.point(0, 0)
            onPressed: function(event) {
              pressPoint = mapToItem(null, event.x, event.y)
              startOffset = Qt.point(card.anchors.horizontalCenterOffset, card.anchors.verticalCenterOffset)
            }
            onPositionChanged: function(event) {
              if (!pressed) return
              var point = mapToItem(null, event.x, event.y)
              root.cardOffset = Qt.point(
                Windows.clampOffset(startOffset.x + point.x - pressPoint.x, panel.width, card.width),
                Windows.clampOffset(startOffset.y + point.y - pressPoint.y, panel.height, card.height))
            }
            onDoubleClicked: root.cardOffset = Qt.point(0, 0)
          }

          Rectangle {
            x: parent.radius
            width: parent.width - 2 * parent.radius
            height: 1
            color: Util.alpha(root.foreground, 0.16)
          }

          Text {
            id: searchGlyph
            anchors.left: parent.left
            anchors.leftMargin: root.sp(16)
            anchors.verticalCenter: parent.verticalCenter
            text: "\uf002"
            color: root.filterText ? root.accent : root.foreground
            opacity: root.filterText ? 1 : 0.55
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.title)
          }
          Text {
            id: queryText
            anchors.left: searchGlyph.right
            anchors.leftMargin: root.sp(14)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, Math.min(implicitWidth, summaryText.x - x - root.sp(24)))
            textFormat: Text.PlainText
            text: root.filterText || root.tr("searchPlaceholder")
            color: root.foreground
            opacity: root.filterText ? 1 : 0.5
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.heading)
            elide: Text.ElideRight
          }
          Rectangle {
            anchors.left: root.filterText ? queryText.right : queryText.left
            anchors.leftMargin: root.filterText ? root.sp(2) : -root.sp(4)
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(2, root.sp(2))
            height: root.px(Style.font.heading) + root.sp(4)
            color: root.accent
            SequentialAnimation on opacity {
              running: root.opened
              loops: Animation.Infinite
              NumberAnimation { to: 0; duration: 530; easing.type: Easing.InOutSine }
              NumberAnimation { to: 1; duration: 530; easing.type: Easing.InOutSine }
            }
          }
          Text {
            id: summaryText
            anchors.right: mediaButton.left
            anchors.rightMargin: root.sp(18)
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: root.loaded ? root.summary.toUpperCase() : ""
            color: root.foreground
            opacity: 0.55
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
            font.bold: true
            font.letterSpacing: 1.4
          }
          Text {
            id: mediaButton
            anchors.right: gear.left
            anchors.rightMargin: root.sp(18)
            anchors.verticalCenter: parent.verticalCenter
            text: "\uf028"
            color: root.mediaOnly ? root.accent : root.foreground
            opacity: root.mediaOnly || mediaMouse.containsMouse ? 0.95 : 0.5
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.title)

            MouseArea {
              id: mediaMouse
              anchors.fill: parent
              anchors.margins: -root.sp(8)
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: root.setMediaOnly(!root.mediaOnly)
            }
          }
          Text {
            id: gear
            anchors.right: grip.left
            anchors.rightMargin: root.sp(18)
            anchors.verticalCenter: parent.verticalCenter
            text: ""
            color: root.optionsOpen ? root.accent : root.foreground
            opacity: root.optionsOpen || gearMouse.containsMouse ? 0.95 : 0.5
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.title)

            MouseArea {
              id: gearMouse
              anchors.fill: parent
              anchors.margins: -root.sp(8)
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: root.optionsOpen = !root.optionsOpen
            }
          }
          Text {
            id: grip
            anchors.right: parent.right
            anchors.rightMargin: root.sp(16)
            anchors.verticalCenter: parent.verticalCenter
            text: ""
            color: headerMouse.pressed ? root.accent : root.foreground
            opacity: headerMouse.pressed || headerMouse.containsMouse ? 0.9 : 0.45
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.title)
          }
        }

        Column {
          id: monitorBar
          anchors.top: header.bottom
          anchors.topMargin: root.gap
          width: parent.width
          spacing: root.sp(8)
          Item {
            width: parent.width
            height: Math.max(monitorFlow.implicitHeight, monitorActions.height)
          Flow {
            id: monitorFlow
            width: Math.max(0, parent.width - monitorActions.width - root.sp(16))
            spacing: root.sp(8)
            Repeater {
              model: root.monitors
              MonitorChip {
                required property var modelData
                monitor: modelData
                maxWidth: monitorBar.width
                selected: root.selectedMonitor === modelData.name
                matches: modelData.name in root.matchCounts ? root.matchCounts[modelData.name] : -1
                dropValid: root.dropMonitor === modelData.name && !!Windows.monitorDestination(root.dragWin, modelData)
                dropEnabled: root.dragAddress !== "" && root.dragDevice === "" && !!Windows.monitorDestination(root.dragWin, modelData)
                onDropEntered: {
                  root.dropTile = null
                  root.dropRemoteMonitor = null
                  root.dropMonitor = modelData.name
                }
                onDropExited: if (root.dropMonitor === modelData.name) root.dropMonitor = ""
                onPicked: function(shift) {
                  if (shift) root.moveToMonitor(modelData.name)
                  else root.selectMonitor(modelData.name)
                }
              }
            }
          }
            Row {
              id: monitorActions
              anchors.right: parent.right
              anchors.top: parent.top
              spacing: root.sp(12)
              Button {
                text: root.tr(root.selectedOutput && root.selectedOutput.disabled ? "enable" : "disable")
                enabled: !!root.selectedOutput && !monitorProc.running && (root.selectedOutput.disabled || root.activeMonitorCount > 1)
                opacity: enabled ? 1 : 0.4
                bordered: true
                foreground: root.foreground
                fontSize: root.px(Style.font.body)
                onClicked: root.toggleMonitor()
              }
              Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, monitorBar.width * 0.4)
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                text: root.monitorError || (root.activeMonitorCount <= 1 ? root.tr("lastMonitor") : "")
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.caption)
              }
            }
          }
          Text {
            width: parent.width
            textFormat: Text.PlainText
            text: root.elsewhere
              ? root.tr("matchesElsewhere").replace("%1", root.elsewhere.total).replace("%2", root.elsewhere.names.join(", "))
              : root.tr("moveMonitorHint")
            wrapMode: Text.Wrap
            color: root.elsewhere ? root.accent : root.foreground
            opacity: root.elsewhere ? 1 : 0.65
            font.bold: !!root.elsewhere
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
          }
        }

        Flickable {
          id: flick
          anchors.top: monitorBar.bottom
          anchors.topMargin: root.gap
          anchors.bottom: footer.top
          anchors.bottomMargin: root.gap
          anchors.horizontalCenter: parent.horizontalCenter
          width: root.gridWidth
          contentWidth: width
          contentHeight: grid.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          interactive: contentHeight > height
          ScrollBar.vertical: ScrollBar { policy: flick.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
          Behavior on contentY { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }

          Column {
            id: grid
            width: root.gridWidth
            spacing: root.gap

            Flow {
              visible: root.searchApps.length > 0
              width: grid.width
              spacing: root.sp(8)

              Text {
                height: root.chipHeight
                verticalAlignment: Text.AlignVCenter
                rightPadding: root.sp(4)
                textFormat: Text.PlainText
                text: root.tr("appsFound").toUpperCase()
                color: root.foreground
                opacity: 0.45
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.caption)
                font.bold: true
                font.letterSpacing: 1.4
              }

              Repeater {
                model: root.searchApps

                Rectangle {
                  id: appChip
                  required property var modelData
                  required property int index
                  readonly property bool first: index === 0
                  width: Math.min(root.chipMaxWidth, chipRow.implicitWidth + root.sp(20))
                  height: root.chipHeight
                  radius: height / 2
                  color: chipMouse.containsMouse ? root.hoverFill : Util.alpha(root.foreground, 0.05)
                  border.width: 1
                  border.color: first ? Util.alpha(root.accent, 0.8) : Util.alpha(root.foreground, 0.14)

                  Row {
                    id: chipRow
                    anchors.left: parent.left
                    anchors.leftMargin: root.sp(10)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: root.sp(8)

                    Image {
                      anchors.verticalCenter: parent.verticalCenter
                      width: root.faviconSize
                      height: root.faviconSize
                      source: root.appIcon(appChip.modelData)
                      sourceSize: Qt.size(root.faviconSize * 2, root.faviconSize * 2)
                      fillMode: Image.PreserveAspectFit
                      asynchronous: true
                      smooth: true
                    }
                    Text {
                      anchors.verticalCenter: parent.verticalCenter
                      width: Math.min(implicitWidth, root.chipMaxWidth - root.faviconSize - root.sp(38))
                      textFormat: Text.PlainText
                      text: appChip.modelData.name
                      color: appChip.first ? root.accent : root.foreground
                      elide: Text.ElideRight
                      font.family: root.fontFamily
                      font.pixelSize: root.px(Style.font.caption)
                    }
                  }
                  MouseArea {
                    id: chipMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.launchSearch(appChip.modelData)
                  }
                }
              }

              Text {
                height: root.chipHeight
                verticalAlignment: Text.AlignVCenter
                leftPadding: root.sp(6)
                textFormat: Text.PlainText
                text: root.searchApps.length ? root.tr("appsHint").replace("%1", root.searchApps[0].name)
                  .replace("%2", root.searchLabel) : ""
                color: root.foreground
                opacity: 0.5
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.caption)
              }
            }

            Repeater {
              model: root.rows

              Column {
                id: gridRow
                required property var modelData
                required property int index
                width: grid.width
                spacing: root.gap

                Text {
                  visible: gridRow.index === 4
                  topPadding: root.sp(4)
                  textFormat: Text.PlainText
                  text: root.tr("other").toUpperCase()
                  color: root.foreground
                  opacity: 0.45
                  font.family: root.fontFamily
                  font.pixelSize: root.px(Style.font.caption)
                  font.bold: true
                  font.letterSpacing: 1.4
                }

                Row {
                  id: tileRow
                  spacing: root.gap
                  readonly property real tallest: {
                    var h = 0
                    for (var i = 0; i < children.length; i++) h = Math.max(h, children[i].implicitHeight || 0)
                    return h
                  }

                  Repeater {
                    model: gridRow.modelData

                    SlotTile {
                      required property var modelData
                      cell: modelData
                      width: root.tileWidth
                      height: tileRow.tallest
                    }
                  }
                }
              }
            }

            Repeater {
              model: root.remoteViews

              DeviceSection {
                required property var modelData
                remote: modelData
                width: grid.width
              }
            }
          }
        }

        Text {
          anchors.centerIn: flick
          visible: root.loaded && root.filterText && root.groups.length === 0 && root.remoteViews.length === 0 && !root.elsewhere
          textFormat: Text.PlainText
          text: root.tr("noMatch").replace("%1", root.filterText)
          color: root.foreground
          opacity: 0.7
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.title)
        }

        Flow {
          id: footer
          anchors.bottom: parent.bottom
          anchors.horizontalCenter: parent.horizontalCenter
          width: root.gridWidth
          spacing: root.sp(18)

          Repeater {
            model: [
              [root.tr("keyEnter"), root.tr("hintJump")], [root.tr("keyBring"), root.tr("hintBring")], [root.tr("keyDelete"), root.tr("hintClose")], [root.tr("keyMenu"), root.tr("hintMenu")], [root.tr("keyLaunch"), root.tr("hintLaunch")],
              [root.tr("keyMedia"), root.tr("hintMedia")], [root.tr("keyPlay"), root.tr("hintPlay")],
              ["Num 0–9", root.tr("hintNumpad")], ["Alt 0–9", root.tr("hintMove")], ["F2", root.tr("hintName")], [root.tr("keyDrag"), root.tr("hintDrag")],
              [root.tr("keyClick"), root.tr("hintTab")],
              [root.tr("keyZoom"), root.tr("hintSize")], [root.tr("keyOptions"), root.tr("hintOptions")], [root.tr("keyEsc"), root.tr("hintDismiss")]
            ]

            Row {
              required property var modelData
              spacing: root.sp(7)

              Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                width: keyText.implicitWidth + root.sp(12)
                height: keyText.implicitHeight + root.sp(4)
                radius: Math.min(root.radius, root.sp(4))
                color: Util.alpha(root.foreground, 0.06)
                border.width: 1
                border.color: Util.alpha(root.foreground, 0.16)

                Text {
                  id: keyText
                  anchors.centerIn: parent
                  textFormat: Text.PlainText
                  text: modelData[0]
                  color: root.foreground
                  opacity: 0.8
                  font.family: root.fontFamily
                  font.pixelSize: root.px(Style.font.caption)
                  font.bold: true
                }
              }
              Text {
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: modelData[1]
                color: root.foreground
                opacity: 0.5
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.caption)
              }
            }
          }
        }
      }

      MouseArea {
        anchors.fill: parent
        visible: root.optionsOpen
        onClicked: root.optionsOpen = false
      }

      BorderSurface {
        id: optionsCard
        visible: root.optionsOpen
        anchors.right: parent.right
        anchors.rightMargin: card.contentRightInset
        y: card.contentTopInset + root.headerHeight + root.sp(8)
        width: Math.min(card.width - card.contentLeftInset - card.contentRightInset, root.sp(560))
        height: Math.min(optionsColumn.implicitHeight + optionsCard.contentTopInset + optionsCard.contentBottomInset,
          card.height - y - card.contentBottomInset)
        radius: root.radius
        color: root.background
        borderSpec: root.borderSpec
        padding: root.pad

        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

        Flickable {
          id: optionsFlick
          anchors.fill: parent
          anchors.topMargin: optionsCard.contentTopInset
          anchors.rightMargin: optionsCard.contentRightInset
          anchors.bottomMargin: optionsCard.contentBottomInset
          anchors.leftMargin: optionsCard.contentLeftInset
          contentWidth: width
          contentHeight: optionsColumn.implicitHeight
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          interactive: contentHeight > height
          ScrollBar.vertical: ScrollBar { policy: optionsFlick.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }

          Column {
            id: optionsColumn
            width: optionsFlick.width
            spacing: root.sp(10)

            Text {
              width: parent.width
              wrapMode: Text.Wrap
              visible: !root.settingsReady || root.saveFailed
              text: root.tr(root.settingsReady ? "saveFailed" : "settingsUnavailable")
              color: root.foreground
              font.family: root.fontFamily
              font.pixelSize: root.px(Style.font.body)
            }
            PanelSectionHeader {
              text: root.tr("devices")
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: root.px(Style.font.caption)
            }
            Toggle {
              width: parent.width
              label: root.tr("showDevices")
              description: root.tr("showDevicesHint")
              checked: root.showDevices
              foreground: root.foreground
              accent: root.accent
              fontFamily: root.fontFamily
              titleSize: root.px(Style.font.subtitle)
              descriptionSize: root.px(Style.font.caption)
              onClicked: {
                root.setShowDevices(!root.showDevices)
                keyCatcher.forceActiveFocus()
              }
            }
            Toggle {
              width: parent.width
              label: root.tr("shareWindows")
              description: root.tr("shareWindowsHint")
              checked: root.shareWindows
              foreground: root.foreground
              accent: root.accent
              fontFamily: root.fontFamily
              titleSize: root.px(Style.font.subtitle)
              descriptionSize: root.px(Style.font.caption)
              onClicked: {
                root.setShareWindows(!root.shareWindows)
                keyCatcher.forceActiveFocus()
              }
            }

            Toggle {
              width: parent.width
              label: root.tr("allowControl")
              description: root.tr("allowControlHint")
              checked: root.allowControl
              foreground: root.foreground
              accent: root.accent
              fontFamily: root.fontFamily
              titleSize: root.px(Style.font.subtitle)
              descriptionSize: root.px(Style.font.caption)
              onClicked: {
                root.setAllowControl(!root.allowControl)
                keyCatcher.forceActiveFocus()
              }
            }

            PanelSeparator { width: parent.width; foreground: root.foreground }
            PanelSectionHeader {
              text: root.tr("display")
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: root.px(Style.font.caption)
            }
            OptionRow {
              label: shortcut.tr("current")
              Row {
                spacing: root.sp(8)
                Text {
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: shortcut.status !== "on" ? shortcut.tr("off")
                    : shortcut.conflicts.length ? shortcut.tr("blocked", {keys: shortcut.keysLabel, owner: shortcut.conflicts[0]})
                    : shortcut.keysLabel
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: root.px(Style.font.body)
                }
                Button {
                  text: shortcut.tr("change")
                  bordered: true
                  foreground: root.foreground
                  accent: root.accent
                  fontFamily: root.fontFamily
                  fontSize: root.px(Style.font.body)
                  onClicked: {
                    root.dismiss()
                    shortcut.open()
                  }
                }
              }
            }
            OptionRow {
              label: root.tr("keypad")
              Row {
                spacing: root.sp(8)
                Text {
                  anchors.verticalCenter: parent.verticalCenter
                  textFormat: Text.PlainText
                  text: !shortcut.verified ? root.tr("unknown") : shortcut.setStatus === "on"
                    ? shortcut.setBound + " / " + shortcut.setItems.length : shortcut.tr("off")
                  color: root.foreground
                  font.family: root.fontFamily
                  font.pixelSize: root.px(Style.font.body)
                }
                Button {
                  text: shortcut.tr("change")
                  bordered: true
                  foreground: root.foreground
                  accent: root.accent
                  fontFamily: root.fontFamily
                  fontSize: root.px(Style.font.body)
                  onClicked: {
                    root.dismiss()
                    shortcut.openSet()
                  }
                }
              }
            }
            OptionRow {
              label: root.tr("language")
              ButtonGroup {
                options: [{value: "de", label: "Deutsch"}, {value: "en", label: "English"}]
                value: root.lang
                focusable: false
                foreground: root.foreground
                accent: root.accent
                fontFamily: root.fontFamily
                fontSize: root.px(Style.font.body)
                onChanged: function(value) {
                  root.setLang(value)
                  keyCatcher.forceActiveFocus()
                }
              }
            }
            OptionRow {
              label: root.tr("textSize")
              Row {
                spacing: root.sp(6)
                Button {
                  text: root.tr("smallerSymbol")
                  tooltipText: root.tr("smaller")
                  enabled: root.zoom > -4
                  opacity: enabled ? 1 : 0.4
                  bordered: true
                  foreground: root.foreground
                  accent: root.accent
                  fontFamily: root.fontFamily
                  fontSize: root.px(Style.font.body)
                  onClicked: root.changeZoom(-1)
                }
                Button {
                  text: root.tr("reset")
                  bordered: true
                  foreground: root.foreground
                  accent: root.accent
                  fontFamily: root.fontFamily
                  fontSize: root.px(Style.font.body)
                  onClicked: root.changeZoom(0)
                }
                Button {
                  text: root.tr("largerSymbol")
                  tooltipText: root.tr("larger")
                  enabled: root.zoom < 8
                  opacity: enabled ? 1 : 0.4
                  bordered: true
                  foreground: root.foreground
                  accent: root.accent
                  fontFamily: root.fontFamily
                  fontSize: root.px(Style.font.body)
                  onClicked: root.changeZoom(1)
                }
              }
            }

            PanelSeparator { width: parent.width; foreground: root.foreground }
            PanelSectionHeader {
              text: root.tr("statistics")
              foreground: root.foreground
              fontFamily: root.fontFamily
              fontSize: root.px(Style.font.caption)
            }
            StatBlock {
              width: parent.width
              title: root.tr("thisDevice") + (root.linkLocal ? " · " + root.linkLocal.host : "")
              status: !linkProc.running ? root.tr("linkOff") : root.shareWindows ? "" : root.tr("sharingOff")
              good: linkProc.running
              lines: root.localLines()
            }
            Repeater {
              model: root.showDevices ? root.peers : []

              StatBlock {
                required property var modelData
                width: optionsColumn.width
                title: modelData.host
                status: root.peerStatus(modelData)
                good: modelData.status === "connected"
                lines: root.peerLines(modelData)
              }
            }
            Text {
              visible: root.showDevices && linkProc.running && !root.peers.some(function(p) { return p.status === "connected" })
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              text: root.linkLocal && !root.linkLocal.ip ? root.tr("noTailscale") : root.tr("noDevices")
              color: root.foreground
              opacity: 0.55
              font.family: root.fontFamily
              font.pixelSize: root.px(Style.font.caption)
            }
          }
        }
      }

      MouseArea {
        anchors.fill: parent
        visible: !!root.menu || !!root.launcher
        hoverEnabled: true
        acceptedButtons: Qt.AllButtons
        onClicked: {
          root.menu = null
          root.launcher = null
        }
      }

      BorderSurface {
        id: launcherCard
        visible: !!root.launcher
        readonly property real minX: card.contentLeftInset
        readonly property real maxX: card.width - card.contentRightInset
        readonly property real maxY: card.height - card.contentBottomInset
        width: Math.min(maxX - minX, root.sp(460))
        height: launcherColumn.implicitHeight + launcherCard.contentTopInset + launcherCard.contentBottomInset
        x: root.launcher ? Math.max(minX, Math.min(root.launcher.x, maxX - width)) : 0
        y: !root.launcher ? 0 : root.launcher.y + height <= maxY ? root.launcher.y
          : Math.max(card.contentTopInset, Math.min(root.launcher.y, maxY) - height)
        radius: Math.min(root.radius, root.sp(10))
        color: root.background
        borderSpec: root.borderSpec
        padding: root.sp(6)

        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

        Column {
          id: launcherColumn
          x: launcherCard.contentLeftInset
          y: launcherCard.contentTopInset
          width: launcherCard.width - launcherCard.contentLeftInset - launcherCard.contentRightInset

          Text {
            width: parent.width
            leftPadding: root.sp(12)
            rightPadding: root.sp(12)
            topPadding: root.sp(6)
            bottomPadding: root.sp(6)
            textFormat: Text.PlainText
            text: !root.launcher ? "" : (root.launcher.device
              ? root.tr("launchOnHost").replace("%1", root.launcher.label).replace("%2", (root.peerByIp[root.launcher.device] || {}).host || "")
              : root.tr("launchOn").replace("%1", root.launcher.label)).toUpperCase()
            color: root.foreground
            opacity: 0.55
            elide: Text.ElideRight
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
            font.bold: true
            font.letterSpacing: 1.2
          }

          Rectangle {
            width: parent.width
            height: root.px(Style.font.body) + root.sp(18)
            radius: Math.min(root.radius, root.sp(6))
            color: Util.alpha(root.foreground, 0.05)
            border.width: 1
            border.color: root.launcherQuery ? Util.alpha(root.accent, 0.75) : Util.alpha(root.foreground, 0.12)

            Text {
              id: launcherGlyph
              anchors.left: parent.left
              anchors.leftMargin: root.sp(12)
              anchors.verticalCenter: parent.verticalCenter
              text: "\uf002"
              color: root.launcherQuery ? root.accent : root.foreground
              opacity: root.launcherQuery ? 1 : 0.55
              font.family: root.fontFamily
              font.pixelSize: root.px(Style.font.body)
            }
            Text {
              id: launcherQueryText
              anchors.left: launcherGlyph.right
              anchors.leftMargin: root.sp(10)
              anchors.verticalCenter: parent.verticalCenter
              width: Math.min(implicitWidth, parent.width - x - root.sp(16))
              textFormat: Text.PlainText
              text: root.launcherQuery || root.tr("launchFilter")
              color: root.foreground
              opacity: root.launcherQuery ? 1 : 0.5
              elide: Text.ElideRight
              font.family: root.fontFamily
              font.pixelSize: root.px(Style.font.body)
            }
            Rectangle {
              anchors.left: root.launcherQuery ? launcherQueryText.right : launcherQueryText.left
              anchors.leftMargin: root.launcherQuery ? root.sp(2) : -root.sp(3)
              anchors.verticalCenter: parent.verticalCenter
              width: Math.max(2, root.sp(2))
              height: root.px(Style.font.body) + root.sp(2)
              color: root.accent
              visible: !!root.launcher
            }
          }

          Item { width: 1; height: root.sp(6) }

          Text {
            visible: root.launcherApps.length === 0
            width: parent.width
            leftPadding: root.sp(12)
            topPadding: root.sp(6)
            bottomPadding: root.sp(6)
            textFormat: Text.PlainText
            text: root.launcherLoading ? root.tr("appsLoading") : root.tr("noApps")
            color: root.foreground
            opacity: 0.6
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.body)
          }

          Repeater {
            model: root.launcherApps

            Rectangle {
              id: appRow
              required property var modelData
              required property int index
              readonly property bool picked: root.launcherIndex === index
              width: launcherColumn.width
              height: root.iconSize + root.sp(10)
              radius: Math.min(root.radius, root.sp(6))
              color: picked ? root.cursorFill : "transparent"

              Image {
                id: appIconImage
                anchors.left: parent.left
                anchors.leftMargin: root.sp(10)
                anchors.verticalCenter: parent.verticalCenter
                width: root.iconSize
                height: root.iconSize
                source: root.appIcon(appRow.modelData)
                sourceSize: Qt.size(root.iconSize * 2, root.iconSize * 2)
                fillMode: Image.PreserveAspectFit
                asynchronous: true
                smooth: true
                mipmap: true
              }
              Text {
                id: appName
                anchors.left: appIconImage.right
                anchors.leftMargin: root.sp(12)
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, parent.width - x - root.sp(12))
                textFormat: Text.PlainText
                text: appRow.modelData.name
                color: appRow.picked ? root.accent : root.foreground
                elide: Text.ElideRight
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.body)
              }
              Text {
                anchors.left: appName.right
                anchors.leftMargin: root.sp(10)
                anchors.right: parent.right
                anchors.rightMargin: root.sp(12)
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: appRow.modelData.generic || ""
                color: root.foreground
                opacity: 0.45
                elide: Text.ElideRight
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.caption)
              }
              MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                acceptedButtons: Qt.LeftButton
                onEntered: root.launcherIndex = appRow.index
                onClicked: function(event) {
                  root.launchApp(appRow.modelData, !!(event.modifiers & Qt.ShiftModifier) && !!root.launcher && !!root.launcher.device)
                }
              }
            }
          }

          Text {
            width: parent.width
            leftPadding: root.sp(12)
            rightPadding: root.sp(12)
            topPadding: root.sp(8)
            bottomPadding: root.sp(4)
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            text: root.tr("launchHint") + (root.launcher && root.launcher.device ? "  \u00b7  " + root.tr("launchShowHint") : "")
              + "  \u00b7  Esc"
            color: root.foreground
            opacity: 0.45
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
          }
        }
      }

      BorderSurface {
        id: menuCard
        visible: !!root.menu
        readonly property real minX: card.contentLeftInset
        readonly property real maxX: card.width - card.contentRightInset
        readonly property real maxY: card.height - card.contentBottomInset
        width: Math.min(maxX - minX, root.sp(420))
        height: menuColumn.implicitHeight + menuCard.contentTopInset + menuCard.contentBottomInset
        x: root.menu ? Math.max(minX, Math.min(root.menu.x, maxX - width)) : 0
        y: !root.menu ? 0 : root.menu.y + height <= maxY ? root.menu.y
          : Math.max(card.contentTopInset, Math.min(root.menu.y, maxY) - height)
        radius: Math.min(root.radius, root.sp(10))
        color: root.background
        borderSpec: root.borderSpec
        padding: root.sp(6)

        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }

        Column {
          id: menuColumn
          x: menuCard.contentLeftInset
          y: menuCard.contentTopInset
          width: menuCard.width - menuCard.contentLeftInset - menuCard.contentRightInset

          Text {
            width: parent.width
            leftPadding: root.sp(12)
            rightPadding: root.sp(12)
            topPadding: root.sp(6)
            bottomPadding: root.sp(8)
            textFormat: Text.PlainText
            text: !root.menu ? "" : (root.menu.win.app + (root.menu.device ? " \u00b7 " + ((root.peerByIp[root.menu.device] || {}).host || "") : "")).toUpperCase()
            color: root.foreground
            opacity: 0.55
            elide: Text.ElideRight
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
            font.bold: true
            font.letterSpacing: 1.2
          }

          Repeater {
            model: root.menu ? root.menu.items : []

            Rectangle {
              id: menuRow
              required property var modelData
              required property int index
              readonly property bool danger: modelData.action === "close"
              width: menuColumn.width
              height: root.px(Style.font.body) + root.sp(18)
              radius: Math.min(root.radius, root.sp(6))
              color: root.menuIndex === index ? root.cursorFill : "transparent"

              Rectangle {
                visible: menuRow.danger && menuRow.index > 0
                width: parent.width
                height: 1
                color: Util.alpha(root.foreground, 0.12)
              }
              Text {
                anchors.left: parent.left
                anchors.leftMargin: root.sp(12)
                anchors.right: parent.right
                anchors.rightMargin: root.sp(12)
                anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.PlainText
                text: root.menuLabel(menuRow.modelData)
                color: menuRow.danger ? Commons.Color.urgent : (root.menuIndex === menuRow.index ? root.accent : root.foreground)
                elide: Text.ElideRight
                font.family: root.fontFamily
                font.pixelSize: root.px(Style.font.body)
              }
              MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onEntered: root.menuIndex = menuRow.index
                onClicked: root.runMenu(menuRow.modelData)
              }
            }
          }
        }
      }
    }

    Item {
      id: dragOverlay
      anchors.fill: parent

      DragProxy {}
    }
  }

  component DragProxy: Item {
    x: root.dragPoint.x
    y: root.dragPoint.y
    width: 1
    height: 1
    Drag.active: root.dragAddress !== ""
    Drag.hotSpot: Qt.point(0, 0)

    Rectangle {
      visible: root.dragAddress !== ""
      x: root.sp(14)
      y: root.sp(14)
      width: Math.min(root.tileWidth * 0.8, dragLabel.implicitWidth + root.sp(28))
      height: dragLabel.implicitHeight + root.sp(16)
      radius: Math.min(root.radius, root.sp(8))
      color: root.background
      border.width: 1
      border.color: root.accent

      Text {
        id: dragLabel
        anchors.fill: parent
        anchors.leftMargin: root.sp(14)
        anchors.rightMargin: root.sp(14)
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        text: root.dragWin ? root.dragWin.app + "  " + root.dragWin.title : ""
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.body)
        elide: Text.ElideRight
      }
    }
  }

  component OptionRow: Item {
    id: optionRow
    property string label: ""
    default property alias control: holder.data
    width: parent ? parent.width : 0
    implicitHeight: Math.max(optionLabel.implicitHeight, holder.childrenRect.height)

    Text {
      id: optionLabel
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: optionRow.label
      color: root.foreground
      font.family: root.fontFamily
      font.pixelSize: root.px(Style.font.subtitle)
    }
    Item {
      id: holder
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      width: childrenRect.width
      height: childrenRect.height
    }
  }

  component StatBlock: Column {
    id: stat
    property string title: ""
    property string status: ""
    property bool good: false
    property var lines: []
    spacing: root.sp(4)

    Item {
      width: stat.width
      height: Math.max(statTitle.implicitHeight, statStatus.implicitHeight)

      Text {
        id: statTitle
        anchors.left: parent.left
        anchors.right: statStatus.left
        anchors.rightMargin: root.sp(10)
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: stat.title
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.body)
        font.bold: true
        elide: Text.ElideRight
      }
      Text {
        id: statStatus
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: stat.status.toUpperCase()
        color: stat.good ? root.accent : root.foreground
        opacity: stat.good ? 0.95 : 0.55
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.caption)
        font.bold: true
        font.letterSpacing: 1.2
      }
    }
    Repeater {
      model: stat.lines

      Item {
        required property var modelData
        width: stat.width
        height: statValue.implicitHeight

        Text {
          anchors.left: parent.left
          anchors.leftMargin: root.sp(10)
          anchors.right: statValue.left
          anchors.rightMargin: root.sp(8)
          textFormat: Text.PlainText
          text: modelData[0]
          color: root.foreground
          opacity: 0.55
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.caption)
          elide: Text.ElideRight
        }
        Text {
          id: statValue
          anchors.right: parent.right
          width: Math.min(implicitWidth, parent.width * 0.6)
          horizontalAlignment: Text.AlignRight
          textFormat: Text.PlainText
          text: modelData[1]
          color: root.foreground
          opacity: 0.85
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.caption)
          elide: Text.ElideRight
        }
      }
    }
    Item { width: 1; height: root.sp(6) }
  }

  component DeviceSection: Column {
    id: deviceView
    property var remote: null
    readonly property var peer: remote ? root.peerByIp[remote.ip] || null : null
    readonly property var view: remote ? remote.view : null
    readonly property bool control: !!peer && peer.control === true && !peer.stale
    readonly property bool collapsed: !!remote && root.collapsedDevices.indexOf(remote.host) >= 0
    spacing: root.gap
    opacity: peer && peer.stale ? 0.55 : 1

    Item {
      width: deviceView.width
      height: deviceName.implicitHeight + root.sp(18)

      Rectangle {
        width: parent.width
        height: 1
        color: Util.alpha(root.foreground, 0.12)
      }
      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: if (deviceView.remote) root.setDeviceCollapsed(deviceView.remote.host, !deviceView.collapsed)
      }
      Text {
        id: deviceChevron
        anchors.left: parent.left
        anchors.leftMargin: root.sp(4)
        anchors.verticalCenter: deviceName.verticalCenter
        width: root.px(Style.font.title)
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
        text: deviceView.collapsed ? "▸" : "▾"
        color: root.foreground
        opacity: 0.7
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.title)
      }
      Text {
        id: deviceGlyph
        anchors.left: deviceChevron.right
        anchors.leftMargin: root.sp(8)
        anchors.verticalCenter: deviceName.verticalCenter
        text: ""
        color: root.accent
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.title)
      }
      Text {
        id: deviceName
        anchors.left: deviceGlyph.right
        anchors.leftMargin: root.sp(12)
        anchors.right: deviceInfo.left
        anchors.rightMargin: root.sp(12)
        anchors.bottom: parent.bottom
        textFormat: Text.PlainText
        text: deviceView.remote ? deviceView.remote.host.toUpperCase() : ""
        color: root.foreground
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.heading)
        font.bold: true
        font.letterSpacing: 1.4
        elide: Text.ElideRight
      }
      Text {
        id: deviceInfo
        anchors.right: parent.right
        anchors.rightMargin: root.sp(4)
        anchors.verticalCenter: deviceName.verticalCenter
        textFormat: Text.PlainText
        readonly property string error: deviceView.remote ? root.remoteErrors[deviceView.remote.ip] || "" : ""
        text: error ? error : !deviceView.remote ? "" : ((root.filterText ? deviceView.view.matches : deviceView.view.total) + " " + root.tr("windows") + " · "
          + deviceView.view.active + " " + root.tr("monitors") + " · "
          + (deviceView.peer && deviceView.peer.stale ? root.tr("stale") : Windows.formatMs(deviceView.peer ? deviceView.peer.rtt : null))).toUpperCase()
        color: error ? Commons.Color.urgent : root.foreground
        opacity: error ? 1 : 0.55
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.caption)
        font.bold: true
        font.letterSpacing: 1.4
      }
    }

    Item {
      visible: !deviceView.collapsed
      width: deviceView.width
      height: Math.max(remoteFlow.implicitHeight, remoteActions.height)

      Flow {
        id: remoteFlow
        width: Math.max(0, parent.width - remoteActions.width - root.sp(16))
        spacing: root.sp(8)

        Repeater {
          model: deviceView.view ? deviceView.view.monitors : []

          MonitorChip {
            required property var modelData
            monitor: modelData
            maxWidth: remoteFlow.width
            selected: !!deviceView.view && deviceView.view.selected === modelData.name
            matches: deviceView.view && modelData.name in deviceView.view.counts ? deviceView.view.counts[modelData.name] : -1
            dropValid: root.dropRemoteMonitor === modelData && !!Windows.monitorDestination(root.dragWin, modelData)
            dropEnabled: deviceView.control && root.dragAddress !== "" && root.dragDevice === deviceView.remote.ip
              && !!Windows.monitorDestination(root.dragWin, modelData)
            onDropEntered: {
              root.dropTile = null
              root.dropMonitor = ""
              root.dropRemoteMonitor = modelData
            }
            onDropExited: if (root.dropRemoteMonitor === modelData) root.dropRemoteMonitor = null
            onPicked: root.selectRemoteMonitor(deviceView.remote.ip, modelData.name)
          }
        }
      }
      Row {
        id: remoteActions
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: root.sp(12)

        Button {
          text: root.tr(deviceView.view && deviceView.view.output && deviceView.view.output.disabled ? "enable" : "disable")
          enabled: deviceView.control && !!deviceView.view && !!deviceView.view.output
            && (deviceView.view.output.disabled || deviceView.view.active > 1)
          opacity: enabled ? 1 : 0.4
          bordered: true
          foreground: root.foreground
          fontSize: root.px(Style.font.body)
          onClicked: root.remoteToggleMonitor(deviceView.remote.ip, deviceView.view)
        }
        Text {
          anchors.verticalCenter: parent.verticalCenter
          width: Math.min(implicitWidth, deviceView.width * 0.4)
          textFormat: Text.PlainText
          wrapMode: Text.Wrap
          text: deviceView.view && deviceView.view.active <= 1 ? root.tr("lastMonitor") : ""
          color: root.foreground
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.caption)
        }
      }
    }

    Repeater {
      model: deviceView.view && !deviceView.collapsed ? deviceView.view.rows : []

      Column {
        id: remoteRow
        required property var modelData
        required property int index
        width: deviceView.width
        spacing: root.gap

        Text {
          visible: remoteRow.index === 4
          topPadding: root.sp(4)
          textFormat: Text.PlainText
          text: root.tr("other").toUpperCase()
          color: root.foreground
          opacity: 0.45
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.caption)
          font.bold: true
          font.letterSpacing: 1.4
        }

        Row {
          id: remoteTiles
          spacing: root.gap
          readonly property real tallest: {
            var h = 0
            for (var i = 0; i < children.length; i++) h = Math.max(h, children[i].implicitHeight || 0)
            return h
          }

          Repeater {
            model: remoteRow.modelData

            SlotTile {
              required property var modelData
              remote: true
              device: deviceView.remote ? deviceView.remote.ip : ""
              control: deviceView.control
              base: deviceView.view ? deviceView.view.base : 0
              monitorName: deviceView.view ? deviceView.view.selected : ""
              monitorUsable: !!deviceView.view && !!deviceView.view.output && !deviceView.view.output.disabled
              cell: modelData
              width: root.tileWidth
              height: remoteTiles.tallest
            }
          }
        }
      }
    }
  }

  component MonitorChip: Rectangle {
    id: monitorChip
    property var monitor: null
    property bool selected: false
    property bool dropValid: false
    property bool dropEnabled: false
    property real maxWidth: 0
    property int matches: -1
    signal picked(bool shift)
    signal dropEntered()
    signal dropExited()
    width: Math.min(maxWidth, chipRow.implicitWidth + root.sp(24))
    height: root.chipHeight + root.sp(8)
    radius: root.radius
    color: dropValid || selected ? root.cursorFill : root.tileFill
    border.color: dropValid || selected || matches > 0 ? root.accent : root.tileBorder
    border.width: dropValid ? root.sp(2) : 1
    opacity: matches === 0 && !selected ? 0.5 : 1

    DropArea {
      anchors.fill: parent
      enabled: monitorChip.dropEnabled
      onEntered: monitorChip.dropEntered()
      onExited: monitorChip.dropExited()
    }
    Row {
      id: chipRow
      anchors.centerIn: parent
      spacing: root.sp(8)

    Text {
      id: monitorName
      anchors.verticalCenter: parent.verticalCenter
      width: Math.min(implicitWidth, monitorChip.maxWidth - root.sp(24) - (matchBadge.visible ? matchBadge.width + chipRow.spacing : 0))
      textFormat: Text.PlainText
      elide: Text.ElideRight
      text: !monitorChip.monitor ? "" : ([monitorChip.monitor.make, monitorChip.monitor.model].filter(Boolean).join(" ")
        || monitorChip.monitor.description || monitorChip.monitor.name)
        + " \u00b7 " + monitorChip.monitor.name + " \u00b7 " + root.tr(monitorChip.monitor.disabled ? "disabled" : "enabled")
      font.family: root.fontFamily
      font.pixelSize: root.px(Style.font.body)
      color: root.foreground
    }
    Rectangle {
      id: matchBadge
      visible: monitorChip.matches > 0
      anchors.verticalCenter: parent.verticalCenter
      height: matchText.implicitHeight + root.sp(4)
      width: Math.max(height, matchText.implicitWidth + root.sp(12))
      radius: height / 2
      color: root.accent

      Text {
        id: matchText
        anchors.centerIn: parent
        textFormat: Text.PlainText
        text: String(monitorChip.matches)
        color: root.background
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.caption)
        font.bold: true
      }
    }
    }
    MouseArea {
      anchors.fill: parent
      cursorShape: Qt.PointingHandCursor
      onClicked: function(event) { monitorChip.picked(!!(event.modifiers & Qt.ShiftModifier)) }
    }
  }

  component SlotTile: Item {
    id: slotTile
    property var cell: null
    property bool remote: false
    property string device: ""
    property bool control: false
    property int base: root.base
    property string monitorName: ""
    property bool monitorUsable: true
    readonly property var group: cell ? cell.group : null
    readonly property bool current: !!group && group.current
    readonly property bool filled: !!group
    readonly property bool hasCursor: !remote && filled && group.windows.some(function(w) { return w.address === root.cursor })
    readonly property string workspaceKey: remote ? "" : Windows.slotWorkspace(cell, base)
    readonly property string givenName: workspaceKey ? (root.workspaceNames[workspaceKey] || "") : ""
    readonly property bool naming: !!root.naming && root.naming.key === workspaceKey && workspaceKey !== ""
    readonly property bool dropValid: root.dropTile === slotTile && root.dragDevice === device
      && Windows.moveAllowed(root.dragWin, Windows.cellTarget(cell, base))
    implicitHeight: content.implicitHeight + 2 * root.tilePad

    DropArea {
      anchors.fill: parent
      enabled: root.dragAddress !== "" && root.dragDevice === slotTile.device && (!slotTile.remote || slotTile.control)
      onEntered: {
        root.dropMonitor = ""
        root.dropRemoteMonitor = null
        root.dropTile = slotTile
      }
      onExited: if (root.dropTile === slotTile) root.dropTile = null
    }

    Item {
      anchors.fill: parent
      visible: slotTile.current || slotTile.hasCursor
      opacity: slotTile.current ? 0.55 : 0.3

      Rectangle {
        id: glowSource
        anchors.fill: parent
        radius: tile.radius
        color: "transparent"
        border.width: root.sp(3)
        border.color: root.accent
        visible: false
        layer.enabled: true
      }
      MultiEffect {
        source: glowSource
        anchors.fill: glowSource
        blurEnabled: true
        blur: 1.0
        blurMax: 32
      }
    }

    Rectangle {
      id: tile
      anchors.fill: parent
      radius: root.radius
      gradient: Gradient {
        GradientStop { position: 0; color: Util.alpha(root.foreground, slotTile.filled ? 0.075 : 0.025) }
        GradientStop { position: 1; color: Util.alpha(root.foreground, slotTile.filled ? 0.025 : 0.01) }
      }
      border.width: 1
      border.color: slotTile.current ? Util.alpha(root.accent, 0.9)
        : Util.alpha(root.foreground, slotTile.filled ? 0.14 : 0.06)
      Behavior on border.color { ColorAnimation { duration: 120 } }

      Rectangle {
        x: Math.max(tile.radius, root.sp(6))
        width: parent.width - 2 * x
        height: 1
        color: Util.alpha(slotTile.current ? root.accent : root.foreground, slotTile.filled ? 0.28 : 0.08)
      }
    }

    Rectangle {
      anchors.fill: parent
      visible: slotTile.dropValid
      radius: root.radius
      color: Util.alpha(root.accent, 0.14)
      border.width: Math.max(1, root.sp(2))
      border.color: root.accent
    }

    MouseArea {
      anchors.fill: parent
      enabled: (!slotTile.remote || slotTile.control) && !slotTile.filled && Windows.slotSelector(slotTile.cell ? slotTile.cell.slot : "") !== ""
      cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: slotTile.remote ? root.remoteFocusSlot(slotTile.device, slotTile.monitorName, slotTile.cell.slot)
        : root.focusSlot(slotTile.cell.slot)
    }

    Column {
      id: content
      x: root.tilePad
      y: root.tilePad
      width: parent.width - 2 * root.tilePad
      spacing: root.sp(8)

      Item {
        width: parent.width
        height: slotText.implicitHeight

        Text {
          id: slotText
          anchors.left: parent.left
          anchors.leftMargin: root.sp(4)
          textFormat: Text.PlainText
          text: slotTile.cell ? slotTile.cell.slot : ""
          color: slotTile.current ? root.accent : root.foreground
          opacity: slotTile.filled ? 0.95 : 0.16
          font.family: root.fontFamily
          font.pixelSize: root.slotSize
          font.bold: true
        }
        Text {
          anchors.left: slotText.right
          anchors.leftMargin: root.sp(12)
          anchors.right: plusButton.visible ? plusButton.left : countPill.left
          anchors.rightMargin: root.sp(8)
          anchors.verticalCenter: slotText.verticalCenter
          textFormat: Text.PlainText
          text: slotTile.naming ? root.naming.text + "▏"
            : slotTile.givenName ? slotTile.givenName.toUpperCase()
            : slotTile.filled ? (slotTile.group.label || (slotTile.current ? root.tr("currentLabel") : "")).toUpperCase()
            : root.tr("empty").toUpperCase()
          color: slotTile.current || slotTile.naming ? root.accent : root.foreground
          opacity: slotTile.naming ? 1 : slotTile.filled ? 0.65 : slotTile.givenName ? 0.45 : 0.2
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.caption)
          font.bold: true
          font.letterSpacing: 1.4
          elide: Text.ElideRight
        }
        MouseArea {
          anchors.fill: parent
          enabled: slotTile.filled && (!slotTile.remote || (slotTile.control && !!slotTile.group.selector))
          cursorShape: Qt.PointingHandCursor
          onClicked: slotTile.remote ? root.remoteWorkspace(slotTile.device, slotTile.group) : root.focusWorkspace(slotTile.group)
        }
        MouseArea {
          anchors.fill: parent
          enabled: slotTile.workspaceKey !== ""
          acceptedButtons: Qt.RightButton
          onClicked: root.startNaming(slotTile.workspaceKey)
        }
        Rectangle {
          id: countPill
          anchors.right: parent.right
          anchors.verticalCenter: slotText.verticalCenter
          visible: slotTile.filled
          width: Math.max(height, countText.implicitWidth + root.sp(12))
          height: countText.implicitHeight + root.sp(4)
          radius: height / 2
          color: Util.alpha(slotTile.current ? root.accent : root.foreground, 0.1)

          Text {
            id: countText
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: slotTile.filled ? String(slotTile.group.windows.length) : ""
            color: slotTile.current ? root.accent : root.foreground
            opacity: 0.8
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
            font.bold: true
          }
        }
        Rectangle {
          id: plusButton
          readonly property string monitor: slotTile.remote ? slotTile.monitorName : root.selectedMonitor
          anchors.right: countPill.visible ? countPill.left : parent.right
          anchors.rightMargin: countPill.visible ? root.sp(6) : 0
          anchors.verticalCenter: slotText.verticalCenter
          visible: (!slotTile.remote || slotTile.control) && monitor !== ""
            && Windows.launchTarget(slotTile.cell, slotTile.base) !== ""
            && (slotTile.remote ? slotTile.monitorUsable : !!root.selectedOutput && !root.selectedOutput.disabled)
          width: height
          height: countText.implicitHeight + root.sp(4)
          radius: height / 2
          color: plusMouse.containsMouse ? Util.alpha(root.accent, 0.2) : Util.alpha(root.foreground, 0.06)
          border.width: 1
          border.color: plusMouse.containsMouse ? root.accent : Util.alpha(root.foreground, 0.14)

          Text {
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: "+"
            color: plusMouse.containsMouse ? root.accent : root.foreground
            opacity: plusMouse.containsMouse ? 1 : 0.7
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.body)
            font.bold: true
          }
          MouseArea {
            id: plusMouse
            anchors.fill: parent
            anchors.margins: -root.sp(4)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.openLauncher(plusButton, 0, plusButton.height + root.sp(6), slotTile.device, slotTile.cell,
              slotTile.base, plusButton.monitor)
          }
        }
      }

      Repeater {
        model: slotTile.filled ? slotTile.group.windows : []

        WindowEntry {
          required property var modelData
          win: modelData
          remote: slotTile.remote
          device: slotTile.device
          control: slotTile.control
          width: content.width
        }
      }
    }
  }

  component WindowEntry: Rectangle {
    id: entry
    property var win: null
    property bool remote: false
    property string device: ""
    property bool control: false
    readonly property bool interactive: !remote || control
    readonly property bool hasCursor: !remote && !!win && win.address === root.cursor
    readonly property bool active: !!win && win.history === 0
    readonly property bool behind: !!win && win.stack !== "" && !win.front
    readonly property var shown: win ? Windows.visibleTabs(win.tabs, root.maxTabs, [win.activeTab, win.hit, win.mediaTab]) : ({tabs: [], more: 0})
    implicitHeight: body.implicitHeight + 2 * root.entryPad
    radius: Math.min(root.radius, root.sp(8))
    opacity: !!win && device === root.dragDevice && win.address === root.dragAddress ? 0.4 : 1
    color: hasCursor ? root.cursorFill : (mouse.containsMouse ? root.hoverFill : "transparent")
    border.width: hasCursor ? 1 : 0
    border.color: Util.alpha(root.accent, 0.7)
    Behavior on color { ColorAnimation { duration: 90 } }

    onHasCursorChanged: if (hasCursor) {
      root.cursorEntry = entry
      Qt.callLater(root.reveal, entry)
    }
    Component.onCompleted: if (hasCursor) root.cursorEntry = entry

    Rectangle {
      visible: !!entry.win && entry.win.stack !== ""
      x: -root.sp(8)
      y: entry.win && entry.win.stack !== "first" ? -root.sp(4) : root.entryPad
      width: Math.max(2, root.sp(2))
      height: parent.height - y + (entry.win && entry.win.stack !== "last" ? root.sp(4) : -root.entryPad)
      radius: width / 2
      color: Util.alpha(root.accent, 0.55)
    }

    Rectangle {
      visible: entry.hasCursor
      x: root.sp(2)
      anchors.verticalCenter: parent.verticalCenter
      width: Math.max(2, root.sp(3))
      height: parent.height - 2 * root.entryPad
      radius: width / 2
      color: root.accent
    }

    MouseArea {
      id: mouse
      anchors.fill: parent
      hoverEnabled: true
      acceptedButtons: Qt.LeftButton | Qt.MiddleButton | Qt.RightButton
      cursorShape: entry.interactive ? Qt.PointingHandCursor : Qt.ArrowCursor
      preventStealing: true
      property point pressPoint: Qt.point(0, 0)
      property bool dragged: false
      onPressed: function(event) {
        dragged = false
        pressPoint = Qt.point(event.x, event.y)
      }
      // Only real pointer movement moves the cursor; a pointer resting where
      // the overlay opens must not override the preselected window.
      onPositionChanged: function(event) {
        if (!entry.win || !root.pointerMoved(mouse, event.x, event.y)) return
        if (!entry.remote) root.cursor = entry.win.address
        if (!(event.buttons & Qt.LeftButton) || !entry.interactive) return
        var point = mapToItem(root.dragLayer, event.x, event.y)
        if (root.dragAddress) root.dragPoint = point
        else if (!dragged && Math.hypot(event.x - pressPoint.x, event.y - pressPoint.y) >= root.dragThreshold) {
          dragged = true
          root.beginDrag(entry.win, point, entry.device)
        }
      }
      onReleased: if (root.dragAddress) root.finishDrag()
      onCanceled: root.cancelDrag()
      onClicked: function(event) {
        if (!entry.win || dragged || !entry.interactive) return
        if (event.button === Qt.RightButton) {
          if (!entry.remote) root.cursor = entry.win.address
          root.openMenu(mouse, event.x, event.y, entry.remote ? entry.device : "", entry.win)
          return
        }
        if (entry.remote) {
          if (event.button === Qt.MiddleButton) root.remoteClose(entry.device, entry.win)
          else if (event.modifiers & Qt.ShiftModifier) root.remoteShow(entry.device, entry.win)
          else root.remoteFocus(entry.device, entry.win)
          return
        }
        if (event.button === Qt.MiddleButton) root.closeWindow(entry.win.address)
        else if (event.modifiers & Qt.ShiftModifier) root.bring(entry.win.address)
        else root.jump(entry.win.address)
      }
    }

    Column {
      id: body
      x: root.entryPad + root.sp(4)
      y: root.entryPad
      width: parent.width - 2 * root.entryPad - root.sp(4)
      spacing: root.sp(8)

      Item {
        width: parent.width
        height: root.lineHeight

        Item {
          id: iconBox
          anchors.verticalCenter: parent.verticalCenter
          width: root.iconSize
          height: root.iconSize

          Image {
            id: icon
            anchors.fill: parent
            source: entry.win ? entry.win.icon : ""
            sourceSize: Qt.size(root.iconSize * 2, root.iconSize * 2)
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            smooth: true
            mipmap: true
            visible: status === Image.Ready
            opacity: entry.behind && !entry.hasCursor ? 0.55 : 1
          }
          Text {
            anchors.centerIn: parent
            visible: icon.status !== Image.Ready
            text: "\uf2d0"
            color: root.foreground
            opacity: 0.5
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.title)
          }
        }

        Text {
          id: appText
          anchors.left: iconBox.right
          anchors.leftMargin: root.sp(12)
          anchors.verticalCenter: parent.verticalCenter
          width: Math.min(implicitWidth, (parent.width - iconBox.width - root.sp(36)) * 0.4)
          textFormat: Text.PlainText
          text: entry.win ? entry.win.app : ""
          color: entry.active ? root.accent : root.foreground
          opacity: entry.behind && !entry.hasCursor ? 0.6 : 1
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.subtitle)
          font.bold: true
          elide: Text.ElideRight
        }
        MediaGlyph {
          id: rowMedia
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          info: entry.win ? entry.win.media : null
          device: entry.remote ? entry.device : ""
          enabled: entry.interactive
          size: root.px(Style.font.body)
        }
        Text {
          anchors.left: appText.right
          anchors.leftMargin: root.sp(12)
          anchors.right: rowMedia.visible ? rowMedia.left : parent.right
          anchors.rightMargin: rowMedia.visible ? root.sp(8) : 0
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: entry.win ? entry.win.title : ""
          color: root.foreground
          opacity: entry.hasCursor ? 0.9 : entry.behind ? 0.4 : 0.6
          font.family: root.fontFamily
          font.pixelSize: root.px(Style.font.body)
          elide: Text.ElideRight
        }
      }

      Flow {
        width: parent.width
        visible: entry.shown.tabs.length > 0
        spacing: root.sp(6)

        Repeater {
          model: entry.shown.tabs

          TabChip {
            required property var modelData
            tab: modelData
            win: entry.win
            remote: entry.remote
            device: entry.device
            control: entry.control
          }
        }

        Rectangle {
          visible: entry.shown.more > 0
          width: moreText.implicitWidth + root.sp(16)
          height: root.chipHeight
          radius: Math.min(root.radius, root.sp(6))
          color: Util.alpha(root.foreground, 0.03)
          border.width: 1
          border.color: Util.alpha(root.foreground, 0.08)

          Text {
            id: moreText
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: "+" + entry.shown.more + " " + root.tr("more")
            color: root.foreground
            opacity: 0.55
            font.family: root.fontFamily
            font.pixelSize: root.px(Style.font.caption)
          }
        }
      }
    }
  }

  component TabChip: Rectangle {
    id: chip
    property var tab: null
    property var win: null
    property bool remote: false
    property string device: ""
    property bool control: false
    readonly property bool active: !!tab && tab.active
    readonly property bool hit: !!tab && !!win && win.hit === tab.index
    readonly property bool compact: !!tab && tab.pinned && !tab.media
    width: compact ? height : Math.min(root.chipMaxWidth, chipFavicon.width + chipTitle.implicitWidth + root.sp(24)
      + (chipMedia.visible ? chipMedia.width + root.sp(6) : 0))
    height: root.chipHeight
    radius: Math.min(root.radius, root.sp(6))
    color: active ? Util.alpha(root.accent, 0.16) : hit ? Util.alpha(root.accent, 0.1)
      : chipMouse.containsMouse ? root.hoverFill : Util.alpha(root.foreground, 0.045)
    border.width: 1
    border.color: active ? Util.alpha(root.accent, 0.85) : hit ? Util.alpha(root.accent, 0.55) : Util.alpha(root.foreground, 0.1)
    Behavior on color { ColorAnimation { duration: 90 } }

    Item {
      id: chipFavicon
      x: chip.compact ? (chip.width - width) / 2 : root.sp(8)
      anchors.verticalCenter: parent.verticalCenter
      width: root.faviconSize
      height: root.faviconSize

      Image {
        id: favicon
        anchors.fill: parent
        source: chip.tab && chip.tab.icon ? Util.fileUrl(chip.tab.icon) : ""
        sourceSize: Qt.size(root.faviconSize * 2, root.faviconSize * 2)
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        smooth: true
        mipmap: true
        visible: status === Image.Ready
      }
      Text {
        anchors.centerIn: parent
        visible: favicon.status !== Image.Ready
        text: "\uf0ac"
        color: chip.active ? root.accent : root.foreground
        opacity: 0.55
        font.family: root.fontFamily
        font.pixelSize: root.px(Style.font.caption)
      }
    }
    Text {
      id: chipTitle
      visible: !chip.compact
      anchors.left: chipFavicon.right
      anchors.leftMargin: root.sp(7)
      anchors.right: chipMedia.visible ? chipMedia.left : parent.right
      anchors.rightMargin: chipMedia.visible ? root.sp(6) : root.sp(9)
      anchors.verticalCenter: parent.verticalCenter
      textFormat: Text.PlainText
      text: chip.tab ? chip.tab.title : ""
      color: chip.active ? root.accent : root.foreground
      opacity: chip.active || chip.hit ? 1 : 0.72
      font.family: root.fontFamily
      font.pixelSize: root.px(Style.font.caption)
      font.bold: chip.active
      elide: Text.ElideRight
    }
    MouseArea {
      id: chipMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: !chip.remote || chip.control ? Qt.PointingHandCursor : Qt.ArrowCursor
      onPositionChanged: function(event) {
        if (!chip.remote && chip.win && root.pointerMoved(chipMouse, event.x, event.y)) root.cursor = chip.win.address
      }
      onClicked: {
        if (!chip.win || !chip.tab) return
        if (!chip.remote) root.jumpTab(chip.win.address, chip.tab.index)
        else if (chip.control) root.remoteTab(chip.device, chip.win, chip.tab.index)
      }
    }
    MediaGlyph {
      id: chipMedia
      anchors.right: parent.right
      anchors.rightMargin: root.sp(8)
      anchors.verticalCenter: parent.verticalCenter
      info: chip.tab ? chip.tab.media || null : null
      device: chip.remote ? chip.device : ""
      enabled: !chip.remote || chip.control
      size: root.px(Style.font.caption)
    }
  }

  component MediaGlyph: Text {
    id: glyph
    property var info: null
    property string device: ""
    property int size: 12
    visible: !!info
    textFormat: Text.PlainText
    text: "\uf028"
    color: info && info.playing ? root.accent : root.foreground
    opacity: !info ? 0 : info.playing ? 1 : (glyphMouse.containsMouse ? 0.7 : 0.4)
    font.family: root.fontFamily
    font.pixelSize: size

    MouseArea {
      id: glyphMouse
      anchors.fill: parent
      anchors.margins: -root.sp(4)
      hoverEnabled: true
      enabled: glyph.enabled && !!glyph.info && glyph.info.control
      cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
      onClicked: root.toggleMedia(glyph.device, glyph.info)
    }
  }
}
