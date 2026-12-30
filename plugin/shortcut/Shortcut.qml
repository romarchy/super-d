import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland
import qs.Commons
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
  readonly property string keysLabel: Logic.label(Logic.parse(keys))
  readonly property var defaultCombo: Logic.parse(defaultKeys)
  readonly property string stateDir: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/romarchy/shortcuts"
  readonly property string stateFile: stateDir + "/" + pluginId + ".json"
  property var binds: []
  property bool refreshAgain: false
  property int bindAttempts: 0
  property var boundKeys: []
  property var pendingKeys: []
  readonly property var setItems: set && Array.isArray(set.binds) ? set.binds.map(function(b) {
    return {combo: Logic.parse(b.keys), description: b.label + " · " + pluginId, dispatcher: b.lua}
  }).filter(function(b) { return !!b.combo && !!b.dispatcher }) : []
  readonly property var owned: [description].concat(setItems.map(function(b) { return b.description }))
  readonly property bool needsAnswer: status === "undecided" || (setItems.length > 0 && setStatus === "undecided")

  function tr(key, values) { return Texts.text(lang, key, values) }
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
      set: setItems.length ? {status: setStatus, bound: setBound, total: setItems.length, conflicts: setConflicts} : null,
      dialog: dialogOpen ? page : ""})
  }

  function focusedScreen() {
    var name = Hyprland.focusedMonitor ? String(Hyprland.focusedMonitor.name || "") : ""
    for (var i = 0; i < Quickshell.screens.length; i++) if (Quickshell.screens[i].name === name) return Quickshell.screens[i]
    return Quickshell.screens.length ? Quickshell.screens[0] : null
  }

  function open() {
    dialogScreen = focusedScreen()
    setPage(status !== "undecided" && setItems.length && setStatus === "undecided" ? "set" : "offer")
    draft = {mods: defaultCombo ? defaultCombo.mods : ["SUPER"], key: ""}
    draftError = ""
    refresh()
    dialogOpen = true
  }

  function accept(text) {
    var c = Logic.parse(text)
    if (!c || ownersOf(c).length > 0) return false
    status = "on"
    keys = Logic.format(c)
    bindAttempts = 0
    save()
    next()
    refresh()
    return true
  }

  function decline() {
    status = "off"
    keys = ""
    save()
    next()
    refresh()
  }

  function next() {
    if (dialogOpen && setItems.length && setStatus === "undecided") {
      setPage("set")
      return
    }
    setPage("offer")
    dialogOpen = false
  }

  function openSet() {
    open()
    setPage("set")
  }

  function setAccept() {
    setStatus = "on"
    bindAttempts = 0
    save()
    setPage("offer")
    dialogOpen = false
    refresh()
  }

  function setDecline() {
    setStatus = "off"
    save()
    setPage("offer")
    dialogOpen = false
    refresh()
  }

  function save() {
    saveProc.command = ["sh", "-c", "mkdir -p \"$1\" && printf '%s\\n' \"$2\" > \"$1/$3.json\"", "sh", stateDir,
      JSON.stringify({version: 1, status: status, keys: keys, set: setStatus}), pluginId]
    saveProc.running = true
  }

  function refresh() {
    if (!loaded || !pluginId) return
    if (bindsProc.running) refreshAgain = true
    else bindsProc.running = true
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
    boundKeys = desired.filter(function(d) { return p.bound.indexOf(d.description) >= 0 }).map(function(d) { return Logic.format(d.combo) })
    if (!p.bind.length) bindAttempts = 0
    for (var text of p.unbind) Quickshell.execDetached(Logic.guardedUnbind(Logic.parse(text), owned))
    if (p.unbind.length) repairTimer.restart()
    if (p.bind.length && bindAttempts < 2 && !applyProc.running) {
      bindAttempts++
      pendingKeys = p.bind.map(function(d) { return Logic.format(d.combo) })
      applyProc.command = ["hyprctl", "eval", p.bind.map(function(d) { return Logic.bindLua(d.combo, d.dispatcher, d.description) }).join("\n")]
      applyProc.running = true
    }
  }

  function setPage(name) {
    page = name
    if (name === "choose" && !capturing) {
      capturing = true
      Quickshell.execDetached(["hyprctl", "eval", Logic.captureLua()])
    } else if (name !== "choose" && capturing) {
      capturing = false
      Quickshell.execDetached(["hyprctl", "eval", Logic.releaseLua()])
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

  function draftReady() { return draftError === "" && Logic.valid(draft) && ownersOf(draft).length === 0 }

  function draftMessage() {
    if (draftError) return draftError
    if (!draft.mods.length) return tr("needModifier")
    if (!draft.key) return ""
    var owners = ownersOf(draft)
    if (owners.length) return owners[0] ? tr("taken", {keys: Logic.label(draft), owner: owners[0]}) : tr("takenUnnamed", {keys: Logic.label(draft)})
    return tr("free", {keys: Logic.label(draft)})
  }

  Component.onDestruction: {
    if (capturing) Quickshell.execDetached(["hyprctl", "eval", Logic.releaseLua()])
    applyProc.running = false
    for (var text of boundKeys.concat(pendingKeys.filter(function(k) { return boundKeys.indexOf(k) < 0 }))) Quickshell.execDetached(Logic.guardedUnbind(Logic.parse(text), owned))
  }

  Timer { id: idleTimer; interval: 120000; onTriggered: root.setPage("offer") }

  FileView {
    path: root.pluginId ? root.stateFile : ""
    printErrors: false
    onLoaded: {
      var value = null
      try { value = JSON.parse(text()) } catch (e) {}
      var clean = Logic.cleanState(value)
      root.status = clean.status
      root.keys = clean.keys
      root.setStatus = clean.set
      root.loaded = true
      root.refresh()
    }
    onLoadFailed: {
      root.loaded = true
      root.refresh()
    }
  }

  Process { id: saveProc }

  Process {
    id: bindsProc
    command: ["hyprctl", "binds"]
    stdout: StdioCollector {
      onStreamFinished: {
        root.binds = Logic.parsePlain(text)
        root.apply()
      }
    }
    onExited: if (root.refreshAgain) {
      root.refreshAgain = false
      root.refresh()
    }
  }

  Process {
    id: applyProc
    onExited: root.refresh()
  }

  Timer { id: repairTimer; interval: 3000; onTriggered: root.refresh() }
  Timer { interval: 3000; running: root.loaded; onTriggered: root.refresh() }
  Timer { id: reloadTimer; interval: 300; onTriggered: root.refresh() }
  Timer {
    interval: 1500
    running: root.loaded && root.ask && root.needsAnswer && !root.dialogOpen
    onTriggered: if (root.ask && root.needsAnswer) root.open()
  }

  Connections {
    target: Hyprland
    function onRawEvent(event) {
      if (event && String(event.name) === "configreloaded") reloadTimer.restart()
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

    Rectangle { anchors.fill: parent; color: Util.alpha(Color.background, 0.7) }
    MouseArea { anchors.fill: parent; onPressed: catcher.forceActiveFocus() }

    BorderSurface {
      id: card
      anchors.centerIn: parent
      width: Math.min(parent.width - Style.space(32), Style.space(460))
      height: content.implicitHeight + card.contentTopInset + card.contentBottomInset
      color: Color.background
      borderSpec: Border.flat(Color.accent, Style.normalBorderWidth)
      padding: Style.space(18)
      radius: Style.cornerRadius

      Item {
        id: catcher
        anchors.fill: parent
        focus: true
        Keys.onPressed: function(event) {
          event.accepted = true
          if (root.page === "choose") {
            root.chooseKey(event)
          } else if (root.page === "set") {
            if (event.key === Qt.Key_Escape) root.setDecline()
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) root.setAccept()
          } else if (event.key === Qt.Key_Escape) {
            root.decline()
          } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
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
        readonly property bool defaultFree: !!root.defaultCombo && owners.length === 0

        Text {
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.page === "choose" ? root.tr("chooseTitle", {plugin: root.pluginName})
            : root.page === "set" ? (root.setText("title") || root.tr("setTitle", {plugin: root.pluginName}))
            : root.tr("title", {plugin: root.pluginName})
          color: Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.title
          font.bold: true
        }

        Text {
          visible: root.page === "offer"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: !root.defaultCombo ? ""
            : content.defaultFree ? root.tr("offer", {plugin: root.pluginName, keys: Logic.label(root.defaultCombo), purpose: root.purposeText()})
            : content.owners[0] ? root.tr("taken", {keys: Logic.label(root.defaultCombo), owner: content.owners[0]})
            : root.tr("takenUnnamed", {keys: Logic.label(root.defaultCombo)})
          color: Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Text {
          visible: root.page === "offer"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr("how", {plugin: root.pluginName})
          color: Color.foreground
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
          color: Color.foreground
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
              color: Color.foreground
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
          color: Color.accent
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          visible: root.page === "set"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr("setHow", {plugin: root.pluginName})
          color: Color.foreground
          opacity: 0.6
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Text {
          visible: root.page === "choose"
          width: parent.width
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: root.tr("chooseHint")
          color: Color.foreground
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
          color: Util.alpha(Color.foreground, 0.05)
          border.width: Style.normalBorderWidth
          border.color: Util.alpha(Color.accent, 0.8)
          Text {
            anchors.centerIn: parent
            textFormat: Text.PlainText
            text: root.draft.key ? Logic.label(root.draft) : (Logic.label({mods: root.draft.mods, key: ""}) + (root.draft.mods.length ? " + " : "") + root.tr("pressKey"))
            color: Color.foreground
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
          color: root.draftReady() ? Color.accent : Color.foreground
          font.family: Style.font.family
          font.pixelSize: Style.font.caption
        }

        Flow {
          width: parent.width
          spacing: Style.space(8)

          Button {
            visible: root.page === "offer" && content.defaultFree
            text: root.tr("use", {keys: Logic.label(root.defaultCombo)})
            selected: true
            bordered: true
            onClicked: root.accept(root.defaultKeys)
          }
          Button {
            visible: root.page === "offer"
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
            visible: root.page === "set"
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
