# Security

## Supported versions

Only the latest release gets security fixes.

## Report a vulnerability

Do not open a public issue. Use [Report a vulnerability](https://github.com/romarchy/super-d/security/advisories/new).

## What Super-D runs

Omarchy plugins run unsandboxed inside the shell with your user permissions. Super-D needs no root. This page lists what it runs, opens, sends, and writes. The scripts also use basic shell tools such as `sh`, `bash`, `mkdir`, `stat`, `date`, `seq`, and `sleep`, and write some files through a `.tmp` file next to the target.

Paths below use the defaults. With `$XDG_STATE_HOME` or `$XDG_CACHE_HOME` set, the files go there.

### Always

- It runs inside the Omarchy shell and starts no second shell. `omarchy-shell` can start a short `qs ipc` client to reach it.
- While the overview is open, it runs `hyprctl -j clients` and `hyprctl -j monitors all` to list windows, and reads Omarchy's `~/.local/state/omarchy/monitors/workspaces` to map workspaces to monitors.
- It runs `plugin/browser-tabs.py` with the same refreshes. The script reads the newest `Sessions/Session_*` file of every Brave, Chromium, and Chrome profile under `~/.config` and, when it needs new icons, a temporary copy of the profile's `Favicons` database, which holds page URLs and is deleted right after. It writes favicon PNGs to `~/.cache/super-d/favicons/`, named after a hash of the page URL. It writes no tab titles or URLs to its own files.
- It runs `python3 -B plugin/apps.py` when the overview opens. The script reads the `.desktop` files under `$XDG_DATA_HOME/applications`, every `$XDG_DATA_DIRS/applications`, and `~/.nix-profile/share/applications`. It skips entries that are hidden, not applications, without `Exec`, or limited to other desktops by `OnlyShowIn` and `NotShowIn`, and ids in `$OMARCHY_PATH/default/omarchy/launcher.hides`, like the Omarchy launcher.
- It runs `plugin/window-action.sh` for jump, tab switch, bring here, move, close, full screen, workspace switches, and app starts. The script validates every window address, workspace selector, and name against a strict pattern before it builds a Hyprland Lua dispatcher call. It calls `hyprctl dispatch`, `hyprctl activewindow`, `hyprctl clients`, `hyprctl workspaces`, `hyprctl monitors`, `jq`, and, for app starts, `setsid -f uwsm-app -- gtk-launch ID.desktop` like the Omarchy launcher. Tab switches send `Ctrl+1`–`Ctrl+9` and `Ctrl+PageUp`/`Ctrl+PageDown` to the browser window.
- On a monitor button it runs `plugin/monitor-action.py`, which validates the connector, takes the lock `~/.local/state/super-d/monitors.lock`, and calls `hyprctl eval` with `hl.monitor`. Before it switches a monitor off, it saves that monitor's layout to `~/.local/state/super-d/monitors.json`, and it refuses to switch off the last active monitor.
- Every 2 seconds while the overview is open, and on each refresh, it runs `python3 -B plugin/media.py`. The script asks the session D-Bus through `busctl --user` for every `org.mpris.MediaPlayer2.*` player, its process id, play state, `CanPlay`/`CanPause`, media title, and artist, and reads `/proc/<pid>/stat` to find the parent processes. A click on a speaker runs `media.py toggle` with the player name, which checks the name against the current players and calls `PlayPause` on it; errors go to `actions.log`.
- It keeps `~/.local/state/super-d` and `~/.cache/super-d` readable for your user only. It writes its settings to `~/.local/state/super-d/view.json` and failed actions to `~/.local/state/super-d/actions.log`.
- It shows failures of remote actions with `notify-send` while the overview is closed, and appends monitor errors to `actions.log` with a short `python3 -c` call.
- The bar icon watches `view.json` for the language and opens the overview with `omarchy-shell shell toggle romarchy.super-d`.

### Keyboard shortcut and keypad keys

- It runs `hyprctl binds` on start, three seconds later, after every Hyprland config reload, and after each bind, unbind, or answer.
- After you accept, it calls `hyprctl eval` with `hl.bind` for the shortcut, with the fixed command `omarchy-shell shell toggle romarchy.super-d`, and for the 30 keypad keys with Omarchy's workspace dispatchers. Keys pass a strict check of modifier and key names first.
- While you choose a key in the dialog, it switches Hyprland to the submap `romarchy-shortcut`, which holds only the escape key below, so your other shortcuts pause. It switches back when you leave the chooser, when the dialog loses focus, after two idle minutes, or when the plugin unloads. `SUPER + CTRL + ALT + ESCAPE` ends the submap at any time.
- When a key changes, is turned off, or the plugin unloads, a short `python3` check calls `hl.unbind` for each key, but only while every bind on that key carries a description of Super-D.
- It writes your answers to `~/.local/state/romarchy/shortcuts/romarchy.super-d.json`.

### Other devices

Nothing in this section runs while "Show other devices" and "Share my windows" are both off.

- With either option on, it runs `plugin/link.py` with `python3 -B`, so no bytecode lands in the plugin folder. The link runs `tailscale status --json` every 5 seconds and, at most once a second, on an unknown incoming connection, and connects only to online Linux devices of your own Tailscale user, on TCP port 47070. Received favicons go to `~/.cache/super-d/peers/`. It records errors, rejected connections, window, workspace, monitor, media, and app start actions of other devices with their host name, stream starts, build results, and streamer output in `~/.local/state/super-d/link.log`, which is cut at the next start once it reaches 1 MB. It is no complete audit trail: requests to resize or end a stream are not logged.
- The link connects to Hyprland's `.socket.sock` and `.socket2.sock` under `$XDG_RUNTIME_DIR/hypr`, probing each instance folder there, and reads `~/.local/state/omarchy/monitors/workspaces`.
- With "Share my windows" on, the link listens on TCP port 47070 on this device's Tailscale IPv4 address only, never on the LAN. It answers only devices of your own Tailscale user, whatever their operating system, and closes every other connection without sending data. It checks the user when a connection opens and again every 5 seconds, and closes connections and streams of devices that no longer belong to you or when this device loses its Tailscale address. If Tailscale gives no valid answer, it closes all of them after 30 seconds. It sends them the host name, whether this device allows control, window addresses, classes, initial classes, titles, monitor ids, positions, sizes, floating and full screen state, focus order, window group members and which window is in view, the workspace list with window counts, every monitor with name, description, make, model, resolution, refresh rate, scale, position, transform, focus, active and special workspace, and on or off state, the `workspaces` map of the monitors, the saved sessions of your browsers with browser name, tab titles, URLs, pinned and selected state, also of tabs the overview does not show, favicons, the app list: id, name, generic name, keywords, and icon of up to 2000 visible desktop entries, where an icon can be a file path, and for each media player that plays or is paused its D-Bus name, play state, media title and artist, whether it can be controlled, and the addresses of its windows. Process ids stay on this device.
- While sharing with at least one connected device, the link runs the `media.py` collection every 2 seconds and sends a new snapshot when the result changes.
- While sharing, the link reads the browser session files and copies the `Favicons` databases whenever a session file changes, also while the overview is closed, and writes favicons to `~/.cache/super-d/favicons/`. It scans the desktop entries through `apps.py` whenever a connected device asks for the app list, which happens each time that device's overview opens, and on every app start.
- With "Allow control from other devices" on, it accepts focus, tab, move, close, full screen, workspace, monitor on and off, play and pause, app start, and Show here requests from those devices. It accepts only window addresses from its current window list, positive workspace numbers, and plain workspace and monitor names, then runs the request through `window-action.sh` or `monitor-action.py`, which check every argument again. An app start must name a desktop entry from its own current app list, and only a window of that app is moved or streamed: the new one, or the last used one when the app opens no new window. Play and pause must name a player from its current list that can be controlled, and runs through `media.py toggle`. Window, workspace, and monitor requests run one at a time with an 8 second limit for each script. App starts run beside them with a 25 second limit.
- To keep the native streamer ready, the link builds it with `make`, `pkg-config`, `wayland-scanner`, and the system C compiler into `~/.cache/super-d/native/<hash>/` when it starts, and deletes older builds there.

### Show here

- The sharing device creates a headless output `SD-1` to `SD-9` far outside the desktop with `hyprctl output create headless`, sets its size and scale with `hl.monitor`, moves the window there in full screen, gives focus back to the previous monitor, and starts `sd-stream send`. It records each stream in `~/.local/state/super-d/streams.json`. When the stream ends, the window closes, or the viewer disconnects, it moves the window and every window left on that output back and removes the output. If moving back fails, `link.log` says so. Every start of the link cleans up after a crash: it moves windows off every output named `SD-` plus a number and removes those outputs, also when the record is missing. Do not give an output of your own such a name.
- `sd-stream` talks to the compositor over the Wayland socket. The sender captures one window with `ext-image-copy-capture` into GPU buffers, encodes it with VA-API, NVENC, or libx264, and injects the viewer's input: the virtual pointer (`zwlr_virtual_pointer_v1`) is bound to the stream output, and the virtual keyboard (`zwp_virtual_keyboard_v1`, with the viewer's keymap) types into the focused window. While the viewer window has focus, the link focuses the streamed window, and it gives focus back when you leave. The sender opens the GPU render node and, on NVIDIA, loads `libcuda.so.1`.
- The viewer opens a window with app id `sd-stream`. It opens a random TCP and UDP port on its Tailscale address, waits up to 30 seconds for the sharing device's TCP connection, and accepts only that device's address with a one-time 128-bit token, which the two links exchange over their own connection. Both links pass the token to `sd-stream` as a command line argument, and the viewer also gets the window title that way, so other local processes can read them while the stream runs. The UDP port stays open for the whole stream. The viewing link runs `hyprctl -j monitors` to size the stream window. Video travels as H.264 in UDP datagrams with Reed-Solomon parity inside the Tailscale tunnel; datagrams from any other address are dropped.
- Only requests from the Tailscale address that opened a stream can resize or end it. Closing the window ends it as well.
- The viewing link opens further streams on its own for windows, such as dialogs, that open on a streamed window's screen, and "start and show here" starts an app and then streams its window.
- For troubleshooting, these variables in the environment of the Omarchy shell change the streamer: `SD_ENCODER=nvenc`, `vaapi`, or `software` on the sending device; `SD_SOFTWARE=1` to decode in software and `SD_NO_EGL=1` to draw through shared memory on the viewing device.

### Local control

The IPC target `super-d` of the Omarchy shell accepts commands from any process of your user that can reach the shell. Among them are commands that turn the device options on, switch monitors off, and send actions to your other devices; see [DEVELOPMENT.md](DEVELOPMENT.md).
