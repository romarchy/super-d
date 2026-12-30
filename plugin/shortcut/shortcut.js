var VERSION = "1.3.8"
var SUBMAP = "romarchy-shortcut"
var LUA = "romarchy_shortcut = romarchy_shortcut or {live = {}, leader = {}, binds = {}} local s = romarchy_shortcut "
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

var CODES = {10: "1", 11: "2", 12: "3", 13: "4", 14: "5", 15: "6", 16: "7", 17: "8", 18: "9", 19: "0",
  79: "KP_7", 80: "KP_8", 81: "KP_9", 83: "KP_4", 84: "KP_5", 85: "KP_6", 87: "KP_1", 88: "KP_2",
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

function keyTable() {
  var table = {}
  for (var i = 65; i <= 90; i++) table[String.fromCharCode(i)] = String.fromCharCode(i)
  for (var f = 1; f <= 24; f++) table["F" + f] = "F" + f
  for (var name of NAMED) table[name] = name
  for (var code in CODES) if (hyprKey(CODES[code]) !== CODES[code]) table[CODES[code]] = Number(code)
  return table
}

function readCommand(me) {
  var script = `import ctypes, json, subprocess, sys
table, claim = json.loads(sys.argv[1]), sys.argv[2]

def hypr(*args):
    out = subprocess.run(["hyprctl", *args, "-j"], capture_output=True, timeout=10).stdout
    return json.loads(out.decode("utf-8", "replace"), strict=False)

def option(name):
    found = hypr("getoption", "input:" + name)
    value = next((found[k] for k in ("str", "bool", "int") if k in found), "")
    return "" if value == "[[EMPTY]]" else value

class Rules(ctypes.Structure):
    _fields_ = [(n, ctypes.c_char_p) for n in ("rules", "model", "layout", "variant", "options")]

codes = {}

def keysym(name):
    return lib.xkb_keysym_from_name(name.encode(), 1)

def read_layout(x):
    p, i = ctypes.c_void_p, ctypes.c_uint32
    for name, result, args in (("xkb_context_new", p, [i]), ("xkb_keymap_new_from_names", p, [p, p, i]),
                               ("xkb_keymap_new_from_string", p, [p, ctypes.c_char_p, i, i]), ("xkb_state_new", p, [p]),
                               ("xkb_state_update_mask", i, [p, i, i, i, i, i, i]), ("xkb_state_key_get_one_sym", i, [p, i]),
                               ("xkb_keysym_from_name", i, [ctypes.c_char_p, i])):
        f = getattr(x, name)
        f.restype, f.argtypes = result, args
    source, group = {n: option("kb_" + n) for n, _ in Rules._fields_}, 0
    path = option("kb_file")
    if option("resolve_binds_by_sym") in (True, 1):
        boards = hypr("devices")["keyboards"]
        main = next((b for b in boards if b.get("main")), None)
        if main:
            source, group, path = main, main.get("active_layout_index") or 0, ""
    context = x.xkb_context_new(0)
    if path:
        with open(path, "rb") as f:
            keymap = x.xkb_keymap_new_from_string(context, f.read(), 1, 0)
    else:
        rules = Rules(*(str(source.get(n) or "").encode() for n, _ in Rules._fields_))
        keymap = x.xkb_keymap_new_from_names(context, ctypes.byref(rules), 0)
    keymap = keymap or x.xkb_keymap_new_from_names(context, ctypes.byref(Rules()), 0)
    state = x.xkb_state_new(keymap)
    x.xkb_state_update_mask(state, 0, 0, 0, 0, 0, group)
    for code in range(8, 256):
        sym = x.xkb_state_key_get_one_sym(state, code)
        if sym:
            codes.setdefault(sym, set()).add(code)

if subprocess.run(["hyprctl", "eval", claim], capture_output=True, timeout=10).stdout.strip() != b"ok":
    sys.exit(1)
binds = hypr("binds")
if not isinstance(binds, list):
    sys.exit(1)
lib = ctypes.CDLL("libxkbcommon.so.0")
read_layout(lib)

def places(key):
    return {key} if isinstance(key, int) else codes.get(keysym(key), set())

known = {name: places(key) for name, key in table.items()}
out = []
for b in binds:
    code = b.get("keycode") or 0
    own = next((n for n, k in table.items() if k == code), "") if code else str(b.get("key") or "").upper()
    at = places(code or str(b.get("key") or ""))
    names = [n for n in table if n == own or known[n] & at]
    out.append({"modmask": b.get("modmask"), "submap": b.get("submap") or "", "key": own, "names": names,
                "universal": str(b.get("submap_universal")).lower() == "true", "description": b.get("description") or ""})
print(json.dumps(out))
`
  return ["sh", "-c", "exec python3 -I -c \"$@\"", "sh", script, JSON.stringify(keyTable()), claimLua(me)]
}

function parseBinds(text) {
  try {
    var list = JSON.parse(text)
    return Array.isArray(list) ? list : null
  } catch (e) {
    return null
  }
}

function mask(c) {
  var sum = 0
  for (var m of c.mods) sum += MASK[m]
  return sum
}

function matches(bind, c) {
  return Number(bind.modmask) === mask(c)
    && (String(bind.key || "").toUpperCase() === c.key || (bind.names || []).indexOf(c.key) >= 0)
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
  return !b.submap || b.universal === true
}

function others(binds, c, owned) {
  var own = [].concat(owned)
  return binds.filter(function(b) { return global(b) && matches(b, c) && own.indexOf(b.description) < 0 })
}

function mine(binds, c, description) {
  return binds.filter(function(b) { return !b.submap && matches(b, c) && b.description === description })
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
    if (b.submap || owned.indexOf(b.description) < 0) continue
    var at = fromBind(b)
    if (!at) continue
    var text = format(at)
    var id = b.description + "\n" + text
    if (wanted[id] || seen[id]) continue
    seen[id] = true
    result.unbind.push({combo: at, description: b.description})
  }
  for (var own of unique) {
    var count = mine(binds, own.combo, own.description).length
    if (count > 1 || (count && others(binds, own.combo, owned).length))
      result.unbind.push({combo: own.combo, description: own.description})
  }
  for (var item of unique) {
    var foreign = others(binds, item.combo, owned)
    if (!foreign.length && result.unbind.some(function(u) { return format(u.combo) === format(item.combo) })) continue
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
  var slot = "s.binds[" + quote(description + "\n" + format(c)) + "]"
  return slot + " = " + slot + " or {} table.insert(" + slot
    + ", hl.bind(" + quote(hyprCombo(c)) + ", " + dispatcher + ", {description = " + quote(description) + "}))"
}

function unbindLua(c) {
  return valid(c) ? "hl.unbind(" + quote(hyprCombo(c)) + ")" : ""
}

function leads(me) {
  return "(s.leader[" + quote(me.plugin) + "] or 0) <= " + me.token
}

function claimLua(me) {
  var leader = "s.leader[" + quote(me.plugin) + "]"
  return LUA + "if " + leads(me) + " then if s.holder and s.holder == " + leader + " and s.holder ~= " + me.token
    + " and hl.get_current_submap() == " + quote(SUBMAP) + " then hl.dispatch(hl.dsp.submap(\"reset\")) end " + leader + " = " + me.token + " end"
}

function leaderLua(me, body) {
  return LUA + "if not (" + leads(me) + ") then error(\"superseded\") end " + body
}

function removeLua(c, description) {
  var slot = "s.binds[" + quote(description + "\n" + format(c)) + "]"
  return "do local kept = {} for _, b in ipairs(" + slot + " or {}) do if not pcall(function() b:remove() end) then table.insert(kept, b) end end "
    + slot + " = #kept > 0 and kept or nil end"
}

function guardedUnbind(items, owned, me) {
  var list = items.filter(function(i) { return valid(i.combo) }).map(function(i) {
    var code = /^code:(\d+)$/.exec(hyprKey(i.combo.key))
    return {mask: mask(i.combo), key: code ? "" : i.combo.key, code: code ? Number(code[1]) : 0, description: i.description,
      remove: removeLua(i.combo, i.description), unbind: leaderLua(me, unbindLua(i.combo))}
  })
  if (!list.length) return []
  var script = `import json, subprocess, sys
items, owned, remove = json.loads(sys.argv[1]), json.loads(sys.argv[2]), sys.argv[3]

def binds():
    out = subprocess.run(["hyprctl", "binds", "-j"], capture_output=True, timeout=10).stdout
    return json.loads(out.decode("utf-8", "replace"), strict=False)

def on_key(i, b):
    if b["modmask"] != i["mask"] or (b.get("keycode") or 0) != i["code"]:
        return False
    return bool(i["code"]) or str(b.get("key") or "").upper() == i["key"]

def left(found):
    return [i for i in items if any(on_key(i, b) and not b.get("submap") and b.get("description") == i["description"] for b in found)]

def run(lua):
    if b"superseded" in subprocess.run(["hyprctl", "eval", lua], capture_output=True, timeout=10).stdout:
        sys.exit(0)

mine = left(binds())
if mine:
    run(remove)
for i in mine:
    found = binds()
    if i in left(found) and all(b.get("description") in owned and not b.get("submap") for b in found if on_key(i, b)):
        run(i["unbind"])
sys.exit(1 if mine and left(binds()) else 0)
`
  return ["python3", "-I", "-c", script, JSON.stringify(list), JSON.stringify([].concat(owned)),
    leaderLua(me, list.map(function(i) { return i.remove }).join("\n"))]
}

function onceLua(me, body) {
  return LUA + "if s.live[" + me.token + "] then s.live[" + me.token + "] = nil " + body + " end"
}

function captureLua(me) {
  return onceLua(me, "if " + leads(me) + " then s.holder = " + me.token + " hl.define_submap(" + quote(SUBMAP)
    + ", function() hl.bind(" + quote(ESCAPE_HATCH) + ", hl.dsp.submap(\"reset\")) end) hl.dispatch(hl.dsp.submap("
    + quote(SUBMAP) + ")) end")
}

function heldLua(me) {
  return "(s.holder == nil or s.holder == " + me.token + ") and hl.get_current_submap() == " + quote(SUBMAP)
}

function releaseLua(me) {
  return LUA + "s.live[" + me.token + "] = nil if " + heldLua(me) + " then hl.dispatch(hl.dsp.submap(\"reset\")) end"
}

function checkLua(me) {
  return LUA + "if " + heldLua(me) + " then error(\"capture held\") end"
}

function applyLua(items, me) {
  return onceLua(me, "if " + leads(me) + " then s.leader[" + quote(me.plugin) + "] = " + me.token + "\n"
    + items.map(function(i) { return bindLua(i.combo, i.dispatcher, i.description) }).join("\n") + "\nend")
}

function liveCommand(me, lua, then) {
  return ["sh", "-c", "[ \"$(timeout 10 hyprctl eval \"$1\")\" = ok ] && timeout 10 hyprctl eval \"$2\" > /dev/null; "
    + "[ -z \"$3\" ] || timeout 10 hyprctl eval \"$3\"", "sh", LUA + "s.live[" + me.token + "] = true", lua, then || ""]
}

function bindCommand(items, me) {
  return liveCommand(me, applyLua(items, me))
}

function submapCommand(capture, me) {
  if (capture) return liveCommand(me, captureLua(me), checkLua(me))
  return ["sh", "-c", "timeout 10 hyprctl eval \"$1\" > /dev/null; timeout 10 hyprctl eval \"$2\"", "sh", releaseLua(me), checkLua(me)]
}

function submapResult(text) {
  var out = String(text || "").trim()
  return out === "ok" ? "free" : out.indexOf("capture held") >= 0 ? "held" : "unknown"
}

function closeCommand(items, owned, me) {
  var script = "open=1; keys=1; [ $# -gt 2 ] || keys=; close=$1; check=$2; shift 2; n=0\n"
    + "while [ $n -lt 120 ]; do\n"
    + "  [ -z \"$open\" ] || { [ \"$(timeout 10 hyprctl eval \"$close\")\" = ok ] && [ \"$(timeout 10 hyprctl eval \"$check\")\" = ok ] && open=; }\n"
    + "  [ -z \"$keys\" ] || { \"$@\" 2> /dev/null && keys=; }\n"
    + "  [ -n \"$open$keys\" ] || exit 0\n"
    + "  n=$((n + 1)); sleep 2\n"
    + "done\nexit 1"
  return ["sh", "-c", script, "sh", releaseLua(me), checkLua(me)].concat(guardedUnbind(items, owned, me))
}

function saveCommand(dir, name, text) {
  return ["sh", "-c", "mkdir -p \"$1\" && printf '%s\\n' \"$3\" > \"$1/$2.$$\" && mv -fT \"$1/$2.$$\" \"$1/$2\" || { rm -f \"$1/$2.$$\"; exit 1; }",
    "sh", dir, name, text]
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
    hyprCombo, hyprKey, readCommand, parseBinds, global, others, mine, plan, quote, execLua, bindLua, unbindLua, guardedUnbind, captureLua, bindCommand, submapCommand, submapResult, closeCommand, saveCommand, cleanState,
    SUBMAP, ESCAPE_HATCH}
