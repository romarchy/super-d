#!/bin/bash
# Hyprland actions for Super-D. With a Lua configuration,
# Hyprland 0.56 evaluates `hyprctl dispatch` arguments as Lua expressions,
# so every argument is validated before it goes into one.
set -euo pipefail

# Touching this file traces every action into actions.log next to it.
[[ -e ${XDG_STATE_HOME:-$HOME/.local/state}/super-d/trace ]] && set -x

usage() {
  echo "Usage: window-action.sh focus ADDRESS [SPECIAL] | tab ADDRESS INDEX COUNT [SPECIAL] | bring ADDRESS SELECTOR | move ADDRESS DESTINATION MONITOR | close ADDRESS | fullscreen ADDRESS set|unset|maximize | focus-fullscreen ADDRESS set|unset [SPECIAL] | focus-monitor NAME | launch APP DESTINATION MONITOR follow|silent CLASSES | output-create NAME | output-mode NAME WIDTH HEIGHT SCALE X Y | output-remove NAME | workspace SELECTOR | special NAME" >&2
  exit 2
}

# hyprctl answers "ok" on success and exits 0 on some Lua errors too.
dispatch() {
  local reply
  reply=$(hyprctl dispatch "$1" 2>&1) || true
  if [[ $reply != ok ]]; then
    echo "$(date '+%F %T') dispatch failed: $1: $reply" >&2
    return 1
  fi
}

address() { [[ ${1:-} =~ ^0x[0-9a-fA-F]+$ ]] || usage; printf '%s' "$1"; }
selector() { [[ ${1:-} =~ ^([0-9]+|name:[A-Za-z0-9_.-]+)$ ]] || usage; printf '%s' "$1"; }
destination() { [[ ${1:-} =~ ^([0-9]+|name:[A-Za-z0-9_.-]+|special:[A-Za-z0-9_.-]+)$ ]] || usage; printf '%s' "$1"; }
number() { [[ ${1:-} =~ ^[0-9]{1,4}$ ]] || usage; printf '%s' "$((10#$1))"; }
stream_output() { [[ ${1:-} =~ ^SD-[0-9]{1,2}$ ]] || usage; printf '%s' "$1"; }
pixels() { [[ ${1:-} =~ ^[0-9]{2,4}$ ]] || usage; printf '%s' "$((10#$1))"; }
coordinate() { [[ ${1:-} =~ ^[0-9]{1,6}$ ]] || usage; printf '%s' "$((10#$1))"; }
scale_value() { [[ ${1:-} =~ ^[0-4](\.[0-9]{1,4})?$ ]] || usage; printf '%s' "$1"; }

hyprctl_ok() {
  local reply
  reply=$("$@" 2>&1) || true
  if [[ $reply != ok ]]; then
    echo "$(date '+%F %T') $*: $reply" >&2
    return 1
  fi
}

special_name() { [[ ${1:-} =~ ^[A-Za-z0-9_.-]+$ ]] || usage; printf '%s' "$1"; }
app_id() { [[ ${1:-} =~ ^[A-Za-z0-9_.+-]{1,128}$ ]] || usage; printf '%s' "$1"; }
class_list() { [[ ${1:-} =~ ^[a-z0-9_.+@,*-]{0,400}$ ]] || usage; printf '%s' "${1:-}"; }

# The overlay hands keyboard focus back when it unmaps; act after that.
settle() { sleep 0.08; }

active() { hyprctl activewindow -j | jq -r '.address // empty'; }

# A focus across workspaces can take longer than 150 ms to show up in
# `activewindow`. Wait for it instead of dispatching again, and retry only
# while the window from before is still active: a late second focus would
# pull the view back after the user has moved on.
focus_window() {
  local target=$1 start now
  start=$(active)
  for attempt in 1 2; do
    dispatch "hl.dsp.focus({ window = \"address:$target\" })"
    for _ in $(seq 12); do
      sleep 0.05
      now=$(active)
      [[ $now == "$target" ]] && return 0
      [[ $now != "$start" ]] && { echo "$(date '+%F %T') focus moved to $now while jumping to $target" >&2; return 1; }
    done
  done
  echo "$(date '+%F %T') focus missed: wanted $target, active is ${now:-none}" >&2
  return 1
}

landed() {
  hyprctl clients -j | jq -e --arg address "$1" --arg where "${2#name:}" \
    'any(.[]; .address == $address and (.workspace.name == $where or .workspace.id == ($where | tonumber? // null)))' >/dev/null
}

workspace_on_monitor() {
  hyprctl workspaces -j | jq -e --arg where "${1#name:}" --arg monitor "$2" \
    'any(.[]; (.name == $where or .id == ($where | tonumber? // null)) and .monitor == $monitor)' >/dev/null
}

move_window() {
  hyprctl monitors -j | jq -e --arg monitor "$3" 'any(.[]; .name == $monitor and (.disabled | not))' >/dev/null || {
    echo "Target monitor is not active: $3" >&2
    return 1
  }
  dispatch "hl.dsp.window.move({ workspace = \"$2\", follow = false, window = \"address:$1\" })"
  if [[ $2 != special:* ]] && ! workspace_on_monitor "$2" "$3"; then
    dispatch "hl.dsp.workspace.move({ workspace = \"$2\", monitor = \"$3\" })"
  fi
  for _ in $(seq 20); do
    if landed "$1" "$2"; then
      if [[ $2 == special:* ]] || workspace_on_monitor "$2" "$3"; then
        return 0
      fi
    fi
    sleep 0.05
  done
  echo "$(date '+%F %T') move missed: $1 did not reach $2 on $3" >&2
  return 1
}

class_match='def hit($names): ascii_downcase as $c | any($names[]; if startswith("*-") then .[2:] as $part | $c | sub("^[^-]*-"; "") | sub("-(default|profile_[0-9]+)$"; "") | . == $part else . == $c end);'

launched() {
  hyprctl clients -j | jq -r --argjson before "$1" --arg classes "$2" --arg old "$3" "$class_match"'
    ($classes | split(",")) as $names
    | [.[] | select(.mapped and (.address as $a | $before | index($a) | not))] as $new
    | [$new[] | select(.class | hit($names))][0].address
      // (if $old == "yes" then ([.[] | select(.mapped and (.class | hit($names)))]
           | sort_by(.focusHistoryID))[0].address else null end)
      // empty'
}

launch_app() {
  local app=$1 where=$2 monitor=$3 mode=$4 classes=$5 before running start found="" limit=15 deadline
  hyprctl monitors -j | jq -e --arg monitor "$monitor" 'any(.[]; .name == $monitor and (.disabled | not))' >/dev/null || {
    echo "Target monitor is not active: $monitor" >&2
    return 1
  }
  before=$(hyprctl clients -j | jq -c '[.[].address]')
  start=$(active)
  running=$(hyprctl clients -j | jq -r --arg classes "$classes" \
    "$class_match"'($classes | split(",")) as $names | if any(.[]; .class | hit($names)) then "yes" else "no" end')
  if [[ $running == yes ]]; then limit=3; fi
  if [[ $mode == follow && $where != special:* ]]; then
    dispatch "hl.dsp.focus({ monitor = \"$monitor\" })"
    dispatch "hl.dsp.focus({ workspace = \"$where\" })"
  fi
  setsid -f uwsm-app -- gtk-launch "$app.desktop" </dev/null >/dev/null 2>&1
  deadline=$((EPOCHSECONDS + limit))
  while (( EPOCHSECONDS < deadline )); do
    sleep 0.1
    found=$(launched "$before" "$classes" no)
    [[ -n $found ]] && break
  done
  [[ -n $found ]] || found=$(launched "$before" "$classes" "$running")
  [[ -n $found ]] || { echo "no window appeared" >&2; return 1; }
  if ! landed "$found" "$where" || { [[ $where != special:* ]] && ! workspace_on_monitor "$where" "$monitor"; }; then
    move_window "$found" "$where" "$monitor"
  fi
  if [[ $mode == follow ]]; then
    focus_window "$found" || { sleep 0.3; focus_window "$found" || true; }
  elif [[ -n $start && $start != "$found" ]]; then
    for _ in $(seq 25); do
      [[ $(active) == "$found" ]] && { focus_window "$start" || true; break; }
      sleep 0.1
    done
  fi
  printf '%s\n' "$found"
}

shortcut() {
  dispatch "hl.dsp.send_shortcut({ mods = \"CTRL\", key = \"$2\", window = \"address:$1\" })"
}

show_special() {
  [[ -n ${1:-} ]] || return 0
  local name
  name=$(special_name "$1")
  dispatch "hl.dsp.workspace.toggle_special(\"$name\")"
  sleep 0.1
}

select_tab() {
  local target=$1 index=$2 count=$3 key=Next steps
  if (( index < 8 )); then
    shortcut "$target" $((index + 1))
    return
  fi
  if (( count - 1 - index < index - 7 )); then
    shortcut "$target" 9
    key=Prior steps=$((count - 1 - index))
  else
    shortcut "$target" 8
    steps=$((index - 7))
  fi
  for _ in $(seq "$steps"); do sleep 0.02; shortcut "$target" "$key"; done
}

case ${1:-} in
  focus)
    target=$(address "${2:-}")
    settle
    # A window on a special workspace only shows while that workspace is open.
    show_special "${3:-}"
    focus_window "$target"
    ;;
  tab)
    target=$(address "${2:-}")
    index=$(number "${3:-}")
    count=$(number "${4:-}")
    (( index < count )) || usage
    settle
    show_special "${5:-}"
    focus_window "$target" || true
    select_tab "$target" "$index" "$count"
    ;;
  bring)
    target=$(address "${2:-}")
    where=$(selector "${3:-}")
    settle
    dispatch "hl.dsp.window.move({ workspace = \"$where\", follow = false, window = \"address:$target\" })"
    focus_window "$target"
    ;;
  move)
    target=$(address "${2:-}")
    where=$(destination "${3:-}")
    monitor=$(special_name "${4:-}")
    move_window "$target" "$where" "$monitor"
    ;;
  close)
    target=$(address "${2:-}")
    dispatch "hl.dsp.window.close({ window = \"address:$target\" })"
    ;;
  fullscreen)
    target=$(address "${2:-}")
    case ${3:-} in
      set|unset) mode=fullscreen action=$3 ;;
      maximize) mode=maximized action=set ;;
      *) usage ;;
    esac
    dispatch "hl.dsp.window.fullscreen({ mode = \"$mode\", action = \"$action\", window = \"address:$target\" })"
    ;;
  focus-fullscreen)
    target=$(address "${2:-}")
    [[ ${3:-} == set || ${3:-} == unset ]] || usage
    settle
    show_special "${4:-}"
    focus_window "$target" || true
    dispatch "hl.dsp.window.fullscreen({ mode = \"fullscreen\", action = \"$3\", window = \"address:$target\" })"
    ;;
  focus-monitor)
    name=$(special_name "${2:-}")
    dispatch "hl.dsp.focus({ monitor = \"$name\" })"
    ;;
  launch)
    app=$(app_id "${2:-}")
    where=$(destination "${3:-}")
    monitor=$(special_name "${4:-}")
    [[ ${5:-} == follow || ${5:-} == silent ]] || usage
    classes=$(class_list "${6:-}")
    if [[ $5 == follow ]]; then settle; fi
    launch_app "$app" "$where" "$monitor" "$5" "$classes"
    ;;
  output-create)
    name=$(stream_output "${2:-}")
    hyprctl_ok hyprctl output create headless "$name"
    ;;
  output-mode)
    name=$(stream_output "${2:-}")
    width=$(pixels "${3:-}")
    height=$(pixels "${4:-}")
    scale=$(scale_value "${5:-}")
    x=$(coordinate "${6:-}")
    y=$(coordinate "${7:-}")
    hyprctl_ok hyprctl eval "hl.monitor({ output = \"$name\", mode = \"${width}x${height}@60\", position = \"${x}x${y}\", scale = $scale })"
    ;;
  output-remove)
    name=$(stream_output "${2:-}")
    hyprctl_ok hyprctl output remove "$name"
    ;;
  monitor-workspace)
    name=$(special_name "${2:-}")
    slot=$(number "${3:-}")
    (( slot >= 1 && slot <= 10 )) || usage
    settle
    dispatch "o.workspaces.focus($slot, \"$name\")"
    ;;
  workspace)
    where=$(selector "${2:-}")
    settle
    dispatch "hl.dsp.focus({ workspace = \"$where\" })"
    ;;
  special)
    name=$(special_name "${2:-}")
    settle
    dispatch "hl.dsp.workspace.toggle_special(\"$name\")"
    ;;
  *) usage ;;
esac
