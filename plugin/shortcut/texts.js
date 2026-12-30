var catalog = {
  en: {
    title: "Keyboard shortcut for {plugin}",
    offer: "{plugin} would like to use {keys} to {purpose}.",
    taken: "{keys} already belongs to “{owner}”. Choose another shortcut or go without one.",
    takenUnnamed: "{keys} is already in use. Choose another shortcut or go without one.",
    how: "{plugin} registers the shortcut with Hyprland while it runs. Your configuration files stay unchanged. You can change this later in the options of {plugin}.",
    use: "Use {keys}",
    choose: "Choose another",
    none: "No shortcut",
    chooseTitle: "Choose a shortcut for {plugin}",
    chooseHint: "Pick the modifiers, then press a key. Or press the whole combination at once. Your other shortcuts pause while you choose; Super + Ctrl + Alt + Esc brings them back at any time.",
    pressKey: "Press a key",
    needModifier: "Pick at least one modifier.",
    unsupported: "This key cannot be used.",
    free: "{keys} is free.",
    back: "Back",
    current: "Shortcut",
    off: "None",
    blocked: "{keys} is taken by “{owner}”",
    change: "Change",
    setTitle: "More keys for {plugin}",
    setTaken: "{count} of these keys are taken already and stay as they are: {list}",
    setTakenOne: "One of these keys is taken already and stays as it is: {list}",
    setHow: "{plugin} registers these keys with Hyprland while it runs. Your configuration files stay unchanged. You can change this later in the options.",
    setUse: "Set up",
    setNone: "No thanks",
    on: "On",
  },
  de: {
    title: "Tastenkürzel für {plugin}",
    offer: "{plugin} möchte {keys} belegen, um {purpose}.",
    taken: "{keys} gehört schon zu „{owner}“. Wähle ein anderes Kürzel oder verzichte darauf.",
    takenUnnamed: "{keys} ist schon belegt. Wähle ein anderes Kürzel oder verzichte darauf.",
    how: "{plugin} meldet das Kürzel bei Hyprland an, solange es läuft. Deine Konfigurationsdateien bleiben unverändert. Du kannst das später in den Optionen von {plugin} ändern.",
    use: "{keys} verwenden",
    choose: "Anderes wählen",
    none: "Kein Kürzel",
    chooseTitle: "Kürzel für {plugin} wählen",
    chooseHint: "Wähle die Zusatztasten und drück dann eine Taste. Oder drück die ganze Kombination auf einmal. Deine anderen Kürzel ruhen, solange du wählst. Super + Strg + Alt + Esc holt sie jederzeit zurück.",
    pressKey: "Taste drücken",
    needModifier: "Wähle mindestens eine Zusatztaste.",
    unsupported: "Diese Taste geht nicht.",
    free: "{keys} ist frei.",
    back: "Zurück",
    current: "Kürzel",
    off: "Keins",
    blocked: "{keys} gehört zu „{owner}“",
    change: "Ändern",
    setTitle: "Weitere Tasten für {plugin}",
    setTaken: "{count} dieser Tasten sind schon belegt und bleiben, wie sie sind: {list}",
    setTakenOne: "Eine dieser Tasten ist schon belegt und bleibt, wie sie ist: {list}",
    setHow: "{plugin} meldet diese Tasten bei Hyprland an, solange es läuft. Deine Konfigurationsdateien bleiben unverändert. Du kannst das später in den Optionen ändern.",
    setUse: "Einrichten",
    setNone: "Nein danke",
    on: "An",
  },
}

function text(lang, key, values) {
  var table = catalog[lang] || catalog.en
  var out = table[key] !== undefined ? table[key] : catalog.en[key]
  if (out === undefined) return key
  for (var name in values || {}) out = out.split("{" + name + "}").join(String(values[name]))
  return out
}

if (typeof module !== "undefined") module.exports = {catalog, text}
