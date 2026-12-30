# Development

## Install from a checkout

```bash
make install     # runs make check, then copies a snapshot and enables the plugin
make uninstall   # disables the plugin and keeps its files
```

`make install` copies `plugin/` into a content-named `build-<hash>/` folder under `~/.config/omarchy/plugins/romarchy.super-d/`, with `LICENSE` and a manifest that points there, creates an empty `~/.local/state/super-d/view.json` when none exists, rescans the plugins, and enables Super-D. It backs up `shell.json` and the previous snapshot under `~/.local/state/super-d/backups/`. It refuses a target that is a git clone, so remove an install from `omarchy plugin add` first with `omarchy plugin remove romarchy.super-d`.

`make check` needs `node`, `python3`, the `omarchy` command, `qmlformat` from Qt 6, a C toolchain, `pkg-config`, `wayland-scanner`, and the development files of Wayland, wayland-protocols, FFmpeg, libva, libdrm, GBM, EGL, and GLESv2, because it builds the streamer.

## Checks

```bash
make check   # Node and Python tests, shell syntax, streamer build, input and FEC tests, QML syntax, manifest validation
make live    # opens the installed overlay in the running shell and compares it with hyprctl clients
make lint    # qmllint, informational only
```

`make live` also checks the device link, so it needs "Show other devices" or "Share my windows" on. `qmllint` cannot resolve the shell's `qs.Commons` and `qs.Ui` imports and reports the same warnings for Omarchy's own overlays, so it is not part of `make check`.

These tests act on the running desktop and need care:

- `tests/actions.py` opens a throwaway Ghostty window, parks it on another workspace, and checks jump, bring here, moves to an empty slot and with `Alt` + digit, the way into and out of the scratchpad, restoring a minimized window, and close through the overlay. It switches workspaces for a moment and returns focus afterwards.
- `tests/monitor-move.py` and `tests/monitor-transfer.py` need two active monitors and move a temporary window between them.

## Files

| Path | Purpose |
|------|---------|
| `manifest.json` | Omarchy plugin manifest |
| `plugin/Overlay.qml` | Overlay window, layout, keyboard and mouse handling, IPC target `super-d` |
| `plugin/BarWidget.qml` | Bar icon that opens and closes the overview |
| `plugin/Windows.js` | Grouping, sorting, filtering, grid navigation, keypad binds; no Quickshell dependency |
| `plugin/Strings.js` | English and German interface texts |
| `plugin/shortcut/` | Shortcut dialog and Hyprland key registration, shared with other romarchy plugins |
| `plugin/window-action.sh` | Validated Hyprland calls for focus, tabs, bring, move, close, full screen, workspaces, app starts, and stream outputs |
| `plugin/monitor-action.py` | Monitor on and off with saved layouts |
| `plugin/browser-tabs.py` | Open tabs from the session files of Chromium-based browsers |
| `plugin/apps.py` | Visible desktop entries for the app list |
| `plugin/media.py` | MPRIS players with process ids and play state through `busctl`, and play/pause |
| `plugin/link.py` | Device link over Tailscale; Python standard library only |
| `plugin/native/` | Streamer `sd-stream` in C; Reed-Solomon code from the vendored `nanors` (MIT) |
| `install.py` | Snapshot install for development |
| `tests/` | Node, Python, and C tests; `test_link.py` runs two linked daemons on loopback with fake Hyprland and Tailscale |

## IPC

The overlay registers the IPC target `super-d`:

```bash
omarchy-shell super-d status                     # state as JSON
omarchy-shell super-d filter ghostty
omarchy-shell super-d move down                  # up, down, left, right, next, prev
omarchy-shell super-d activate jump              # or bring, close
omarchy-shell super-d select 0x55d0
omarchy-shell super-d slot 7                     # select a window on keypad slot 7
omarchy-shell super-d slots                      # the grid as JSON, * marks filled slots
omarchy-shell super-d moveTo 0x55d0 3           # keypad slot of the selected monitor
omarchy-shell super-d monitor DP-1               # show that monitor's grid
omarchy-shell super-d moveToMonitor DP-1
omarchy-shell super-d toggleMonitor              # switch the selected monitor off or on
omarchy-shell super-d contextMenu "" 0x55d0      # device IP, or "" for this device
omarchy-shell super-d menuPick 2
omarchy-shell super-d launcherOpen "" 8
omarchy-shell super-d launcherFilter calc
omarchy-shell super-d launcherPick 0 false       # true also shows a remote app here
omarchy-shell super-d launchSearch 0
omarchy-shell super-d rename 3                   # start naming a slot
omarchy-shell super-d nameKey Mail               # set the whole name
omarchy-shell super-d nameDone true              # save; false cancels
omarchy-shell super-d zoom 1
omarchy-shell super-d options true               # while the overview is open
omarchy-shell super-d devices true true          # show other devices, share own windows
omarchy-shell super-d control true
omarchy-shell super-d collapse laptop true
omarchy-shell super-d act "$DEVICE_IP" '{"op":"close","address":"0x55d0"}'
omarchy-shell super-d show "$DEVICE_IP" 0x55d0     # Show here
omarchy-shell super-d remoteMonitor "$DEVICE_IP" DP-1
omarchy-shell super-d playPause "" 0x55d0          # while the overview is open: play or pause a window's media
omarchy-shell super-d mediaFilter true              # show only windows and tabs with media
omarchy-shell super-d nextMedia                     # Ctrl+M: media view, then the next media window
omarchy-shell super-d shortcut                   # shortcut and keypad state as JSON
omarchy-shell super-d shortcutUse "SUPER + D"
omarchy-shell super-d shortcutNone
omarchy-shell super-d shortcutChoose             # open the dialog
omarchy-shell super-d keypadUse
omarchy-shell super-d keypadNone
omarchy-shell super-d keypadChoose
```

## Logs

- `~/.local/state/super-d/actions.log` collects failed actions. Create `~/.local/state/super-d/trace` to log every step of `window-action.sh`.
- `~/.local/state/super-d/link.log` records the device link's activity: errors, rejected connections, actions other devices ran here, stream starts, build results, and streamer output.

## Device link protocol

`link.py` runs while the shell runs and "Show other devices" or "Share my windows" is on. It reads Hyprland state through the request socket. After a window event it waits 30 ms for the rest of the burst, takes a snapshot, and sends it only when it changed; it also takes one every 20 seconds. A device that shows others connects to every online Linux device of the same Tailscale user and receives the snapshots of those that share as newline-delimited JSON; devices that do not share refuse, so two devices that both show and share hold one connection in each direction. A ping every 2 seconds measures latency and declares a connection dead after 7 seconds. A device that comes up wakes the others, which connect back at once. Favicons travel once per icon. Group changes count as window events, and each window carries its group members and whether it is in view. Media players travel with their window addresses instead of process ids; the link polls them every 2 seconds. The overlay receives the merged state only while it is open. Actions travel on the same connection: the overlay hands them to the local link, which forwards them, waits for the result, and reports failures.

The sender uses one queue for up to 128 input events. It emits a local `keys` event with a batch ID for pending keys and modifiers. Pointer movement, buttons and scrolling wait behind earlier keys. Consecutive queued motions keep the latest position. When the queue fills, the sender pauses reading until space opens. A release for a delivered key goes straight to Wayland, even during another check. After a successful focus action the link checks the active address for each batch. It writes the ID as four little-endian bytes and a one-byte verdict to the sender’s standard input. Only a matching reply with verdict 1 within two seconds releases that batch. The sender drops the queue on focus loss, refusal or timeout.

Teardown and restart recovery share the same return path. The link saves active streams and pending returns together in `streams.json`. Only windows on the stream workspace inherit its destination. Moving the streamed window to a physical display updates the saved destination immediately. The link reuses unchanged records and retries failed writes once. Teardown continues even if both writes fail. A missing mode means normal. It checks the workspace, monitor for ordinary workspaces, and mode against a fresh compositor snapshot before clearing a return. Closed windows leave the record too. When only stream outputs remain, the last teardown waits for `FALLBACK` and retries all pending returns. With no active streams, the next request retries failed recovery under the action lock.

Capture retries start at 20 ms and double through 320 ms. A sixth consecutive failure ends the stream.
