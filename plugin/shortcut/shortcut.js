var VERSION = "1.3.3"
var SUBMAP = "romarchy-shortcut"
var ESCAPE_HATCH = "SUPER + CTRL + ALT + ESCAPE"

var MODIFIERS = ["SUPER", "CTRL", "ALT", "SHIFT"]
var MASK = {SHIFT: 1, CTRL: 4, ALT: 8, SUPER: 64}
var NAMED = ["SPACE", "RETURN", "TAB", "BACKSPACE", "PERIOD", "COMMA", "MINUS", "EQUAL", "SLASH", "BACKSLASH",
  "SEMICOLON", "APOSTROPHE", "GRAVE", "BRACKETLEFT", "BRACKETRIGHT", "LEFT", "RIGHT", "UP", "DOWN", "HOME",
  "END", "INSERT", "DELETE", "PRIOR", "NEXT"]
var SYMBOLS = {SPACE: "Space", RETURN: "Enter", TAB: "Tab", BACKSPACE: "Backspace", PERIOD: ".", COMMA: ",",
  MINUS: "-", EQUAL: "=", SLASH: "/", BACKSLASH: "\\", SEMICOLON: ";", APOSTROPHE: "'", GRAVE: "`",
  BRACKETLEFT: "[", BRACKETRIGHT: "]", LEFT: "Left", RIGHT: "Right", UP: "Up", DOWN: "Down", HOME: "Home",
  END: "End", INSERT: "Insert", DELETE: "Delete", PRIOR: "Page Up", NEXT: "Page Down"}

var CODES = {10: "1", 11: "2", 12: "3", 13: "4", 14: "5", 15: "6", 16: "7", 17: "8", 18: "9", 19: "0", 20: "MINUS",
  21: "EQUAL", 79: "KP_7", 80: "KP_8", 81: "KP_9", 83: "KP_4", 84: "KP_5", 85: "KP_6", 87: "KP_1", 88: "KP_2",
  89: "KP_3", 90: "KP_0"}

var QT_MODIFIERS = [[0x10000000, "SUPER"], [0x04000000, "CTRL"], [0x08000000, "ALT"], [0x02000000, "SHIFT"]]
var QT_MODIFIER_KEYS = [0x01000020, 0x01000021, 0x01000022, 0x01000023, 0x01000053, 0x01000054, 0x01000055]
var QT_KEYS = {0x20: "SPACE", 0x01000004: "RETURN", 0x01000005: "RETURN", 0x01000001: "TAB", 0x01000003: "BACKSPACE",
  0x2e: "PERIOD", 0x2c: "COMMA", 0x2d: "MINUS", 0x3d: "EQUAL", 0x2f: "SLASH", 0x5c: "BACKSLASH", 0x3b: "SEMICOLON",
  0x27: "APOSTROPHE", 0x60: "GRAVE", 0x5b: "BRACKETLEFT", 0x5d: "BRACKETRIGHT", 0x01000012: "LEFT",
  0x01000013: "UP", 0x01000014: "RIGHT", 0x01000015: "DOWN", 0x01000010: "HOME", 0x01000011: "END",
  0x01000006: "INSERT", 0x01000007: "DELETE", 0x01000016: "PRIOR", 0x01000017: "NEXT"}

function validKey(key) {
  return /^[A-Z0-9]$/.test(key) || /^KP_[0-9]$/.test(key) || /^F([1-9]|1[0-9]|2[0-4])$/.test(key)
    || NAMED.indexOf(key) >= 0
}

function combo(mods, key) {
  var list = []
  for (var m of MODIFIERS) if (mods.indexOf(m) >= 0) list.push(m)
  return {mods: list, key: String(key || "").toUpperCase()}
}

function valid(c) {
  return !!c && Array.isArray(c.mods) && c.mods.length > 0 && validKey(c.key)
    && c.mods.every(function(m) { return MODIFIERS.indexOf(m) >= 0 })
}

function parse(text) {
  var parts = String(text || "").toUpperCase().split("+").map(function(p) { return p.trim() })
  if (parts.length < 2 || parts.some(function(p) { return !p })) return null
  var key = parts.pop()
  if (parts.some(function(p) { return MODIFIERS.indexOf(p) < 0 })) return null
  if (new Set(parts).size !== parts.length) return null
  var c = combo(parts, key)
  return valid(c) ? c : null
}

function format(c) {
  return valid(c) ? c.mods.concat([c.key]).join(" + ") : ""
}

function label(c) {
  if (!c || !Array.isArray(c.mods)) return ""
  var parts = c.mods.map(function(m) { return m.charAt(0) + m.slice(1).toLowerCase() })
  if (c.key) parts.push(SYMBOLS[c.key] || c.key.replace(/^KP_/, "Num "))
  return parts.join(" + ")
}

function hyprKey(key) {
  if (!/^(KP_)?[0-9]$/.test(key)) return key
  for (var code in CODES) if (CODES[code] === key) return "code:" + code
  return key
}

function hyprCombo(c) {
  return valid(c) ? c.mods.concat([hyprKey(c.key)]).join(" + ") : ""
}

function plainKey(text) {
  var last = String(text || "").split("+").pop().trim()
  var code = /^code:(\d+)$/.exec(last)
  if (code) return CODES[Number(code[1])] || last
  return last.toUpperCase()
}

function parsePlain(text) {
  var binds = []
  for (var block of String(text || "").split(/\n\s*\n/)) {
    var fields = {}
    for (var line of block.split("\n")) {
      var m = /^\t(\w+): ?(.*)$/.exec(line)
      if (m) fields[m[1]] = m[2]
    }
    if (fields.modmask === undefined) continue
    binds.push({modmask: Number(fields.modmask), submap: fields.submap || "", key: plainKey(fields.key),
      description: fields.description || ""})
  }
  return binds
}

function mask(c) {
  var sum = 0
  for (var m of c.mods) sum += MASK[m]
  return sum
}

function matches(bind, c) {
  return Number(bind.modmask) === mask(c) && String(bind.key || "").toUpperCase() === c.key
}

function fromBind(bind) {
  var mods = []
  for (var m of MODIFIERS) if (Number(bind.modmask) & MASK[m]) mods.push(m)
  var c = combo(mods, bind.key)
  return Number(bind.modmask) === mask(c) && valid(c) ? c : null
}

function fromQt(key, modifiers, scanCode) {
  var mods = []
  for (var pair of QT_MODIFIERS) if (modifiers & pair[0]) mods.push(pair[1])
  if (QT_MODIFIER_KEYS.indexOf(key) >= 0) return {mods: combo(mods, "").mods, key: ""}
  var name = ""
  var code = Number(scanCode) - 8
  var byCode = CODES[Number(scanCode)] || ""
  if (/^KP_/.test(byCode)) name = byCode
  else if (code >= 2 && code <= 11) name = String((code - 1) % 10)
  else if ((key >= 0x41 && key <= 0x5a) || (key >= 0x30 && key <= 0x39)) name = String.fromCharCode(key)
  else if (key >= 0x01000030 && key <= 0x01000047) name = "F" + (key - 0x01000030 + 1)
  else name = QT_KEYS[key] || ""
  return name ? combo(mods, name) : null
}

function global(b) {
  return !b.submap || b.submap === "" || b.submap_universal === true || b.submap_universal === "true"
}

function others(binds, c, owned) {
  var own = [].concat(owned)
  return binds.filter(function(b) { return global(b) && matches(b, c) && own.indexOf(b.description) < 0 })
}

function mine(binds, c, description) {
  return binds.filter(function(b) { return global(b) && matches(b, c) && b.description === description })
}

function plan(binds, desired, owned) {
  var result = {bind: [], unbind: [], conflicts: [], bound: []}
  var wanted = {}
  var holder = {}
  var unique = []
  for (var d of desired) {
    var place = format(d.combo)
    if (holder[place] !== undefined) {
      result.conflicts.push({keys: place, owners: [holder[place]], description: d.description})
      continue
    }
    holder[place] = d.description
    wanted[d.description + "\n" + place] = true
    unique.push(d)
  }
  var seen = {}
  for (var b of binds) {
    if (!global(b) || owned.indexOf(b.description) < 0) continue
    var at = fromBind(b)
    if (!at) continue
    var text = format(at)
    if (wanted[b.description + "\n" + text] || seen[text]) continue
    seen[text] = true
    if (others(binds, at, owned).length === 0) result.unbind.push(text)
  }
  for (var item of unique) {
    if (result.unbind.indexOf(format(item.combo)) >= 0) continue
    var foreign = others(binds, item.combo, owned)
    if (foreign.length)
      result.conflicts.push({keys: format(item.combo), owners: foreign.map(function(f) { return f.description || "" }), description: item.description})
    else if (mine(binds, item.combo, item.description).length) result.bound.push(item.description)
    else result.bind.push(item)
  }
  return result
}

function quote(text) {
  return "\"" + String(text).replace(/\\/g, "\\\\").replace(/"/g, "\\\"").replace(/\n/g, "\\n")
    .replace(/\r/g, "\\r").replace(/\0/g, "") + "\""
}

function execLua(command) {
  return "hl.dsp.exec_cmd(" + quote(command) + ")"
}

function bindLua(c, dispatcher, description) {
  if (!valid(c) || !dispatcher) return ""
  return "hl.bind(" + quote(hyprCombo(c)) + ", " + dispatcher + ", {description = " + quote(description) + "})"
}

function unbindLua(c) {
  return valid(c) ? "hl.unbind(" + quote(hyprCombo(c)) + ")" : ""
}

function guardedUnbind(c, owned) {
  if (!valid(c)) return []
  var script = "import json,re,subprocess,sys\n"
    + "m,k,owned,lua,codes=sys.argv[1],sys.argv[2],json.loads(sys.argv[3]),sys.argv[4],json.loads(sys.argv[5])\n"
    + "def key(t):\n"
    + "    last=t.split('+')[-1].strip()\n"
    + "    c=re.fullmatch(r'code:(\\d+)',last)\n"
    + "    return codes.get(c.group(1),last) if c else last.upper()\n"
    + "hits=[]\n"
    + "for block in re.split(r'\\n\\s*\\n',subprocess.run(['hyprctl','binds'],capture_output=True,text=True).stdout):\n"
    + "    f=dict(re.findall(r'^\\t(\\w+): ?(.*)$',block,re.M))\n"
    + "    if f.get('modmask')==m and not f.get('submap') and key(f.get('key',''))==k: hits.append(f.get('description',''))\n"
    + "if hits and all(h in owned for h in hits): subprocess.run(['hyprctl','eval',lua])\n"
  return ["python3", "-c", script, String(mask(c)), c.key, JSON.stringify([].concat(owned)), unbindLua(c), JSON.stringify(CODES)]
}

function captureLua() {
  return "hl.define_submap(" + quote(SUBMAP) + ", function() hl.bind(" + quote(ESCAPE_HATCH)
    + ", hl.dsp.submap(\"reset\")) end) hl.dispatch(hl.dsp.submap(" + quote(SUBMAP) + "))"
}

function releaseLua() {
  return "if hl.get_current_submap() == " + quote(SUBMAP) + " then hl.dispatch(hl.dsp.submap(\"reset\")) end"
}

function cleanState(value) {
  var status = value && (value.status === "on" || value.status === "off") ? value.status : "undecided"
  var c = value ? parse(value.keys) : null
  if (status === "on" && !c) status = "undecided"
  var set = value && (value.set === "on" || value.set === "off") ? value.set : "undecided"
  return {status: status, keys: c ? format(c) : "", set: set}
}

if (typeof module !== "undefined")
  module.exports = {VERSION, MODIFIERS, validKey, combo, valid, parse, format, label, mask, matches, fromBind, fromQt,
    hyprCombo, parsePlain, global, others, mine, plan, quote, execLua, bindLua, unbindLua, guardedUnbind, captureLua, releaseLua, cleanState,
    SUBMAP, ESCAPE_HATCH}
