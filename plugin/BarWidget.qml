import QtQuick
import Quickshell
import Quickshell.Io
import qs.Ui
import "Strings.js" as Strings

BarWidget {
  id: root
  moduleName: "romarchy.super-d"

  readonly property string pluginId: "romarchy.super-d"
  readonly property var api: bar && bar.shell ? bar.shell : null
  property string lang: "en"

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  function toggle() {
    if (api && typeof api.toggle === "function" && api.toggle(pluginId, "{}") !== false) return
    Quickshell.execDetached(["omarchy-shell", "shell", "toggle", pluginId, "{}"])
  }

  FileView {
    path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/super-d/view.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: {
      try {
        var view = JSON.parse(text())
        if (view.lang === "en" || view.lang === "de") root.lang = view.lang
      } catch (e) {}
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰕰"
    tooltipText: Strings.text(root.lang, "barTip")
    onPressed: function(pressedButton) {
      if (pressedButton === Qt.LeftButton) root.toggle()
    }
  }
}
