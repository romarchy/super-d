import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "shortcut.js" as Logic
import "texts.js" as Texts

Item {
  id: root

  property string pluginId: ""
  property string pluginName: ""
  property var purpose: ({})
  property string defaultKeys: ""
  property string command: ""
  property string lang: "en"
  property bool ask: true
  property var set: null

  property string status: "undecided"
  property string keys: ""
  property var conflicts: []
  property bool bound: false
  property bool loaded: false
  property bool dialogOpen: false
  property string page: "offer"
  property var draft: ({mods: [], key: ""})
  property string draftError: ""
  property var dialogScreen: null
  property bool capturing: false
  property string setStatus: "undecided"
  property var setConflicts: []
  property int setBound: 0

  readonly property string version: Logic.VERSION
  readonly property string description: pluginName + " · " + pluginId
  readonly property string keysLabel: health === "unknown" ? tr("unsure", {keys: plainLabel})
    : health === "failed" && !bound ? tr("notActive", {keys: plainLabel}) : plainLabel
  readonly property string plainLabel: Logic.label(Logic.parse(keys))
  readonly property var defaultCombo: Logic.parse(defaultKeys)
  readonly property string stateDir: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/romarchy/shortcuts"
  readonly property string stateFile: stateDir + "/" + pluginId + ".json"
  property var binds: []
  property int bindAttempts: 0
  property int unbindAttempts: 0
  property int readAttempts: 0
  property int submapAttempts: 0
  readonly property double token: Date.now() * 1000 + Math.floor(Math.random() * 1000)
  readonly property var me: ({plugin: pluginId, token: token})
  property string job: ""
  property bool jobCapture: false
  property string held: "free"
  property bool readDue: false
  property bool verified: false
  property bool known: false
  property bool pauseFailed: false
  readonly property bool waiting: page === "choose" && held !== "held"
  property bool saving: false
  property bool saveFailed: false
  property bool saveAgain: false
  property bool answered: false
  property string told: ""
  property var removing: []
  property var unbindItems: []
  property var bindItems: []
  property var failed: []
  property var leftover: []
  property var boundItems: []
  property var pendingItems: []
  readonly property string health: status === "undecided" ? "undecided"
    : !verified ? (known ? "pending" : "unknown")
    : ofMain(leftover) || leftover.some(function(i) { return Logic.format(i.combo) === keys }) ? "failed" : ofMain(removing) ? "pending"
    : status === "off" ? "off" : conflicts.length ? "taken" : bound ? "active" : ofMain(failed) ? "failed" : "pending"
  readonly property string problem: {
    var out = []
    if (pauseFailed) out.push(tr("notPaused"))
    if (saveFailed) out.push(tr("notSaved"))
    if (!known && readAttempts >= 3) out.push(tr("notRead"))
    if (failed.length) out.push(tr("notBound", {keys: keyList(failed)}))
    if (leftover.length) out.push(tr("notRemoved", {keys: keyList(leftover)}))
    return out.join(" ")
  }
  readonly property var setItems: set && Array.isArray(set.binds) ? set.binds.map(function(b) {
    return {combo: Logic.parse(b.keys), description: b.label + " · " + pluginId, dispatcher: b.lua}
  }).filter(function(b) { return !!b.combo && !!b.dispatcher }) : []
  readonly property var owned: [description].concat(setItems.map(function(b) { return b.description }))
  readonly property bool needsAnswer: status === "undecided" || (setItems.length > 0 && setStatus === "undecided")

  function tr(key, values) { return Texts.text(lang, key, values) }
  function keyList(items) { return items.slice(0, 4).map(function(i) { return Logic.label(i.combo) }).join(", ") + (items.length > 4 ? ", …" : "") }
  function ofMain(items) { return items.some(function(i) { return i.description === description }) }
  function purposeText() { return purpose[lang] || purpose.en || "" }
  function ownersOf(c) { return c ? Logic.others(binds, c, owned).map(function(b) { return b.description || "" }) : [] }
  function setText(key) { return set && set[key] ? (set[key][lang] || set[key].en || "") : "" }
  function setPreview() {
    var out = []
    for (var item of setItems) {
      var owners = ownersOf(item.combo)
      if (owners.length) out.push(Logic.label(item.combo) + (owners[0] ? " (" + owners[0] + ")" : ""))
    }
    return out
  }

  function statusJson() {
    return JSON.stringify({version: version, status: status, keys: keys, bound: bound, conflicts: conflicts,
      health: health, saved: !saving && !saveFailed, failed: failed.map(function(i) { return Logic.format(i.combo) }),
      leftover: leftover.map(function(i) { return Logic.format(i.combo) }),
      set: setItems.length ? {status: setStatus, bound: setBound, total: setItems.length, conflicts: setConflicts} : null,
      dialog: dialogOpen ? page : ""})
  }

  function focusedScreen() {
    var name = Hyprland.focusedMonitor ? String(Hyprland.focusedMonitor.name || "") : ""
    for (var i = 0; i < Quickshell.screens.length; i++) if (Quickshell.screens[i].name === name) return Quickshell.screens[i]
    return Quickshell.screens.length ? Quickshell.screens[0] : null
  }

  function open() {
    if (!known) retry()
    pauseFailed = false
    dialogScreen = focusedScreen()
    setPage(status !== "undecided" && setItems.length && setStatus === "undecided" ? "set" : "offer")
    draft = {mods: defaultCombo ? defaultCombo.mods : ["SUPER"], key: ""}
    draftError = ""
    refresh()
    dialogOpen = true
  }

  function accept(text) {
    var c = Logic.parse(text)
    if (!known || !c || ownersOf(c).length > 0) return false
    status = "on"
    keys = Logic.format(c)
    retry()
    save()
    next()
    refresh()
    return true
  }

  function decline() {
    status = "off"
    keys = ""
    retry()
    save()
    next()
    refresh()
  }

  function retry() {
    bindAttempts = 0
    unbindAttempts = 0
    readAttempts = 0
    failed = []
    leftover = []
    verified = false
  }

  function closeDialog() {
    pauseFailed = false
    if (dialogOpen) {
      answered = true
      told = ""
    }
    setPage("offer")
    dialogOpen = false
    settle()
  }

  function dismiss() {
    dialogOpen = false
    settle()
  }

  function settle() {
    if (dialogOpen && page === "notice" && !problem) dialogOpen = false
    if (!answered || dialogOpen) return
    if (problem && problem !== told) {
      told = problem
      dialogScreen = focusedScreen()
      setPage("notice")
      dialogOpen = true
    } else if (!saving && job === "" && !readDue && !repairTimer.running) {
      answered = false
    }
  }

  function next() {
    if (dialogOpen && setItems.length && setStatus === "undecided") {
      setPage("set")
      return
    }
    closeDialog()
  }

  function openSet() {
    open()
    setPage("set")
  }

  function setAccept() {
    if (!known) return
    setStatus = "on"
    retry()
    save()
    closeDialog()
    refresh()
  }

  function setDecline() {
    setStatus = "off"
    retry()
    save()
    closeDialog()
    refresh()
  }

  function saveCommand() {
    return Logic.saveCommand(stateDir, pluginId + ".json", JSON.stringify({version: 1, status: status, keys: keys, set: setStatus}))
  }

  function save() {
    saving = true
    if (saveProc.running) {
      saveAgain = true
      return
    }
    saveAgain = false
    saveFailed = false
    saveProc.command = saveCommand()
    saveProc.running = true
  }

  function refresh() {
    if (!loaded || !pluginId) return
    unbindItems = []
    bindItems = []
    readDue = true
    pump()
  }

  function submapDue() {
    if (submapTimer.running) return false
    return capturing ? held !== "held" && submapAttempts < 3 : held !== "free"
  }

  function pump() {
    if (job !== "") return
    if (submapDue()) {
      submapAttempts++
      jobCapture = capturing
      held = "unknown"
      run("submap", Logic.submapCommand(capturing, me))
    } else if (unbindItems.length) {
      unbindAttempts++
      run("unbind", Logic.guardedUnbind(unbindItems, owned, me))
      unbindItems = []
    } else if (bindItems.length) {
      bindAttempts++
      pendingItems = bindItems
      run("bind", Logic.bindCommand(bindItems, me))
      bindItems = []
    } else if (readDue) {
      readDue = false
      run("read", Logic.readCommand(me))
    } else {
      settle()
    }
  }

  function run(name, command) {
    job = name
    hyprProc.command = command
    hyprProc.running = true
  }

  function finished(name, code, text) {
    job = ""
    if (name === "submap") {
      held = Logic.submapResult(text)
      if (jobCapture === capturing && submapDue()) {
        submapTimer.interval = Math.min(30000, 250 * Math.pow(2, Math.min(submapAttempts, 7)))
        submapTimer.restart()
      } else if (capturing && held !== "held" && !submapDue()) {
        setPage("offer")
        pauseFailed = true
      }
    } else if (name === "bind") {
      readDue = true
    } else if (name === "unbind") {
      if (unbindAttempts < 2) readDue = true
      else repairTimer.restart()
    } else if (readDue) {
      pump()
      return
    } else {
      var list = code === 0 ? Logic.parseBinds(text) : null
      known = !!list
      if (list) {
        readAttempts = 0
        binds = list
        apply()
      } else {
        verified = false
        bound = false
        setBound = 0
        if (++readAttempts < 3) repairTimer.restart()
      }
    }
    pump()
  }

  function apply() {
    var target = Logic.parse(keys)
    var desired = []
    if (status === "on" && target) desired.push({combo: target, description: description, dispatcher: Logic.execLua(command)})
    if (setStatus === "on") desired = desired.concat(setItems)
    var p = Logic.plan(binds, desired, owned)
    conflicts = p.conflicts.filter(function(c) { return c.description === description })
      .reduce(function(all, c) { return all.concat(c.owners) }, [])
    setConflicts = p.conflicts.filter(function(c) { return c.description !== description })
    bound = p.bound.indexOf(description) >= 0
    setBound = p.bound.filter(function(d) { return d !== description }).length
    boundItems = desired.filter(function(d) { return p.bound.indexOf(d.description) >= 0 }).concat(p.unbind)
    pendingItems = []
    removing = p.unbind
    unbindItems = unbindAttempts < 3 ? p.unbind : []
    leftover = unbindAttempts < 3 ? [] : p.unbind
    bindItems = bindAttempts < 2 ? p.bind : []
    failed = bindAttempts < 2 ? [] : p.bind
    if (!p.unbind.length) unbindAttempts = 0
    if (!p.bind.length) bindAttempts = 0
    verified = true
  }

  function setPage(name) {
    page = name
    if (capturing !== (name === "choose")) {
      capturing = name === "choose"
      if (capturing) pauseFailed = false
      submapAttempts = 0
      submapTimer.stop()
      pump()
    }
    if (name === "choose") idleTimer.restart()
    else idleTimer.stop()
  }

  function chooseKey(event) {
    idleTimer.restart()
    if (event.key === Qt.Key_Escape && !(event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))) {
      setPage("offer")
      return
    }
    if (waiting) return
    var plain = !(event.modifiers & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier))
    if (plain && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
      if (draftReady()) accept(Logic.format(draft))
      return
    }
    var c = Logic.fromQt(event.key, event.modifiers, event.nativeScanCode)
    if (!c) {
      draftError = tr("unsupported")
      draft = Logic.combo(draft.mods, "")
      return
    }
    if (!c.key) return
    draftError = ""
    draft = Logic.combo(c.mods.length ? c.mods : draft.mods, c.key)
  }

  function toggleMod(name) {
    var mods = draft.mods.slice()
    var at = mods.indexOf(name)
    if (at >= 0) mods.splice(at, 1)
    else mods.push(name)
    draft = Logic.combo(mods, draft.key)
  }

  function draftReady() { return known && !waiting && draftError === "" && Logic.valid(draft) && ownersOf(draft).length === 0 }

  function draftMessage() {
    if (waiting) return ""
    if (draftError) return draftError
    if (!draft.mods.length) return tr("needModifier")
    if (!draft.key) return ""
    var owners = ownersOf(draft)
    if (owners.length) return owners[0] ? tr("taken", {keys: Logic.label(draft), owner: owners[0]}) : tr("takenUnnamed", {keys: Logic.label(draft)})
    return tr("free", {keys: Logic.label(draft)})
  }

  Component.onDestruction: {
    if (saving) {
      saveProc.running = false
      Quickshell.execDetached(saveCommand())
    }
    var items = boundItems.concat(pendingItems)
    if (job !== "" || held !== "free" || items.length) {
      hyprProc.running = false
      Quickshell.execDetached(Logic.closeCommand(items, owned, me))
    }
  }

  Timer { id: idleTimer; interval: 120000; onTriggered: root.setPage("offer") }

  FileView {
    path: root.pluginId ? root.stateFile : ""
    printErrors: false
    watchChanges: true
    onFileChanged: reload()
    onLoaded: {
      if (root.saving) return
      var value = null
      try { value = JSON.parse(text()) } catch (e) {}
      var clean = Logic.cleanState(value)
      if (root.loaded && root.status === clean.status && root.keys === clean.keys && root.setStatus === clean.set) return
      root.status = clean.status
      root.keys = clean.keys
      root.setStatus = clean.set
      if (root.dialogOpen && !root.needsAnswer) root.closeDialog()
      root.loaded = true
      root.refresh()
    }
    onLoadFailed: {
      root.loaded = true
      root.refresh()
    }
  }

  onProblemChanged: settle()

  Process {
    id: saveProc
    onExited: function(code) {
      if (root.saveAgain) {
        root.save()
        return
      }
      root.saveFailed = code !== 0
      root.saving = false
      root.settle()
    }
  }

  Process {
    id: hyprProc
    stdout: StdioCollector { id: hyprOut }
    onExited: function(code) { root.finished(root.job, code, hyprOut.text) }
  }

  Timer { id: submapTimer; onTriggered: root.pump() }
  Timer { id: repairTimer; interval: 3000; onTriggered: root.refresh() }
  Timer { interval: 3000; running: root.loaded; onTriggered: root.refresh() }
  Timer { id: reloadTimer; interval: 300; onTriggered: root.refresh() }
  Timer {
    interval: 1500
    running: root.known && root.ask && root.needsAnswer && !root.dialogOpen
    onTriggered: if (root.ask && root.needsAnswer) root.open()
  }

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (event && String(event.name) === "configreloaded") {
        root.retry()
        if (root.job === "read") root.readDue = true
        root.bound = false
        root.setBound = 0
        if (root.capturing) {
          root.held = "unknown"
          root.submapAttempts = 0
        }
        reloadTimer.restart()
      } else if (event && String(event.name) === "submap") {
        if (root.capturing && root.held === "held" && String(event.data) !== Logic.SUBMAP) root.setPage("offer")
      } else if (event && String(event.name) === "activelayout") {
        reloadTimer.restart()
      }
    }
  }

  PanelWindow {
    id: dialog
    visible: root.dialogOpen && !!root.dialogScreen
    screen: root.dialogScreen
    anchors { top: true; bottom: true; left: true; right: true }
    color: "transparent"
    WlrLayershell.namespace: "romarchy-shortcut"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
    exclusionMode: ExclusionMode.Ignore

    Rectangle { anchors.fill: parent; color: Util.alpha(Commons.Color.background, 0.7) }
    MouseArea { anchors.fill: parent; onPressed: catcher.forceActiveFocus() }

    BorderSurface {
      id: card
      anchors.centerIn: parent
      width: Math.min(parent.width - Style.space(32), Style.space(460))
      height: content.implicitHeight + card.contentTopInset + card.contentBottomInset
      color: Commons.Color.background
      borderSpec: Border.flat(Commons.Color.accent, Style.normalBorderWidth)
      padding: Style.space(18)
      radius: Style.cornerRadius

      Item {
        id: catcher
        anchors.fill: parent
        focus: true
        Keys.onPressed: function(event) {
          event.accepted = true
          if (event.isAutoRepeat) return
          if (root.page === "notice") {
            if (event.key === Qt.Key_Escape || event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.dismiss()
          } else if (root.page === "choose") {
            root.chooseKey(event)
          } else if (root.page === "set") {
            if (event.key === Qt.Key_Escape) root.setDecline()
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.setAccept()
          } else if (event.key === Qt.Key_Escape) {
            root.decline()
          } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
            if (!root.known) return
            if (root.defaultCombo && root.ownersOf(root.defaultCombo).length === 0) root.accept(root.defaultKeys)
            else root.setPage("choose")
          }
        }
        Component.onCompleted: forceActiveFocus()
        readonly property bool windowActive: Window.active
        onWindowActiveChanged: if (!windowActive && root.page === "choose") root.setPage("offer")
      }

      Column {
        id: content
        x: card.contentLeftInset
        y: card.contentTopInset
        width: card.width - card.contentLeftInset - card.contentRightInset
        spacing: Style.space(12)

        readonly property var owners: root.ownersOf(root.defaultCombo)
        readonly property bool defaultFree: root.known && !!root.defaultCombo && owners.length === 0

        Text {
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.page === "choose" ? root.tr("chooseTitle", {plugin: root.pluginName})
            : root.page === "notice" ? root.pluginName
            : root.page === "set" ? (root.setText("title") || root.tr("setTitle", {plugin: root.pluginName}))
            : root.tr("title", {plugin: root.pluginName})
          color: Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.title
          font.bold: true
        }

        Text {
          visible: root.problem !== "" && root.page !== "choose"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.problem
          color: Commons.Color.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Text {
          visible: root.page === "offer"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: !root.known ? (root.problem ? "" : root.tr("reading")) : !root.defaultCombo ? ""
            : content.defaultFree ? root.tr("offer", {plugin: root.pluginName, keys: Logic.label(root.defaultCombo), purpose: root.purposeText()})
            : content.owners[0] ? root.tr("taken", {keys: Logic.label(root.defaultCombo), owner: content.owners[0]})
            : root.tr("takenUnnamed", {keys: Logic.label(root.defaultCombo)})
          color: Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Text {
          visible: root.page === "offer"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr("how", {plugin: root.pluginName})
          color: Commons.Color.foreground
          opacity: 0.6
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          visible: root.page === "set"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.setText("text")
          color: Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Column {
          visible: root.page === "set"
          width: parent.width
          spacing: Style.space(4)
          Repeater {
            model: root.set && root.set.summary ? (root.set.summary[root.lang] || root.set.summary.en || []) : []
            Text {
              required property var modelData
              width: parent.width
              wrapMode: Text.Wrap
              textFormat: Text.PlainText
              text: modelData
              color: Commons.Color.foreground
              font.family: Style.font.family
              font.pixelSize: Style.font.body
            }
          }
        }

        Text {
          readonly property var taken: root.page === "set" ? root.setPreview() : []
          visible: taken.length > 0
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr(taken.length === 1 ? "setTakenOne" : "setTaken", {count: taken.length, list: taken.slice(0, 4).join(", ") + (taken.length > 4 ? ", …" : "")})
          color: Commons.Color.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          visible: root.page === "set"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr("setHow", {plugin: root.pluginName})
          color: Commons.Color.foreground
          opacity: 0.6
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          visible: root.page === "choose"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr(root.waiting ? "pausing" : "chooseHint")
          color: Commons.Color.foreground
          opacity: 0.6
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Row {
          visible: root.page === "choose"
          spacing: Style.space(6)
          Repeater {
            model: Logic.MODIFIERS
            Button {
              required property string modelData
              text: modelData.charAt(0) + modelData.slice(1).toLowerCase()
              selected: root.draft.mods.indexOf(modelData) >= 0
              bordered: true
              onClicked: {
                root.toggleMod(modelData)
                catcher.forceActiveFocus()
              }
            }
          }
        }

        Rectangle {
          visible: root.page === "choose"
          width: parent.width
          height: Style.space(44)
          radius: Style.cornerRadius
          color: Util.alpha(Commons.Color.foreground, 0.05)
          border.width: Style.normalBorderWidth
          border.color: Util.alpha(Commons.Color.accent, 0.8)
          Text {
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: root.waiting ? root.tr("wait") : root.draft.key ? Logic.label(root.draft) : (Logic.label({mods: root.draft.mods, key: ""}) + (root.draft.mods.length ? " + " : "") + root.tr("pressKey"))
            color: Commons.Color.foreground
            opacity: root.draft.key ? 1 : 0.5
            font.family: Style.font.family
            font.pixelSize: Style.font.title
          }
        }

        Text {
          visible: root.page === "choose" && text !== ""
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.draftMessage()
          color: root.draftReady() ? Commons.Color.accent : Commons.Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Flow {
          width: parent.width
          spacing: Style.space(8)

          Button {
            visible: root.page === "notice"
            text: root.tr("close")
            selected: true
            bordered: true
            onClicked: root.dismiss()
          }
          Button {
            visible: root.page === "offer" && content.defaultFree
            text: root.tr("use", {keys: Logic.label(root.defaultCombo)})
            selected: true
            bordered: true
            onClicked: root.accept(root.defaultKeys)
          }
          Button {
            visible: root.page === "offer" && root.known
            text: root.tr("choose")
            bordered: true
            onClicked: {
              root.setPage("choose")
              catcher.forceActiveFocus()
            }
          }
          Button {
            visible: root.page === "offer"
            text: root.tr("none")
            bordered: true
            onClicked: root.decline()
          }
          Button {
            visible: root.page === "set" && root.known
            text: root.tr("setUse")
            selected: true
            bordered: true
            onClicked: root.setAccept()
          }
          Button {
            visible: root.page === "set"
            text: root.tr("setNone")
            bordered: true
            onClicked: root.setDecline()
          }
          Button {
            visible: root.page === "choose"
            text: root.tr("use", {keys: Logic.label(root.draft)})
            enabled: root.draftReady()
            opacity: enabled ? 1 : 0.4
            selected: true
            bordered: true
            onClicked: root.accept(Logic.format(root.draft))
          }
          Button {
            visible: root.page === "choose"
            text: root.tr("back")
            bordered: true
            onClicked: {
              root.setPage("offer")
              catcher.forceActiveFocus()
            }
          }
        }
      }
    }
  }
}
