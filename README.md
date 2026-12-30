# Super-D

Every open window on one screen, laid out like your numeric keypad. Press `SUPER + D`, find a window, press `Enter`.

![The Super-D overview with thirteen windows on seven workspaces](preview.webp)

Super-D is an overlay for the Omarchy shell. Your workspaces sit in a fixed grid: 7 8 9 on top, then 4 5 6, 1 2 3, and 0 (workspace 10) and S (scratchpad) at the bottom, so a workspace is always in the same spot. Workspaces beyond these get extra rows below. Each tile lists its windows with icon, application name, and title, and browser windows list their tabs. It follows the colors, font, and border of your Omarchy theme.

## Quick start

Requires Omarchy with Hyprland 0.56 and a Lua configuration.

```bash
omarchy plugin add https://github.com/romarchy/super-d.git --enable
```

On its first start Super-D asks two questions:

1. May it use `SUPER + D` to open the overview? Take it, choose another combination, or go without one. If the key is already taken, the dialog says so and shows the other binding's description when it has one.
2. May it set up the keypad keys? `SUPER + Num 1`–`9` and `Num 0` switch to workspaces 1–10, `SUPER + SHIFT + Num` moves the active window there, `SUPER + SHIFT + ALT + Num` moves it without following. These mirror Omarchy's `SUPER + 1`–`0` and work with NumLock on or off. Keys that are already taken stay as they are.

Super-D registers the keys with Hyprland while it runs and does not touch your configuration files. You can change both answers later in the options.

Then press `SUPER + D`, type a few letters of a window title, and press `Enter`. A click on the Super-D icon in the bar does the same.

## What you can do

- **Find and jump:** type to filter by application, title, workspace name, browser tab, or the song and artist that plays. Initials and short forms work too: `vsc` finds Visual Studio Code, `ghst` finds Ghostty. The cursor lands on the best hit, and among equal hits on the window you used last. `Enter` jumps to the window, also across workspaces and monitors. The cursor starts on the window you used before the current one when that window is on this monitor, so `SUPER + D`, `Enter` switches back like Alt+Tab.
- **Bring and move:** `Shift+Enter` brings a window to your workspace. Drag it onto another tile or a monitor name, or press `Alt+0`–`Alt+9` to send it to that workspace. When that workspace sits on another monitor than the one you picked, the whole workspace moves there.
- **Close:** `Delete` or a middle click closes a window, and the overview stays open.
- **Window groups:** windows that Hyprland stacks as a group stay together under a line on the left. The window you see on screen comes first, the hidden ones are dimmed. `Enter` on a hidden window brings it to the front of its group, and moving any window of a group moves the whole group.
- **Browser tabs:** Brave, Chromium, and Chrome windows show up to twelve tabs. Click a tab to jump straight to it.
- **Media:** a speaker marks windows and browser tabs that play music or video, bright while they play and faded while they are paused. Click the speaker or press `Ctrl+Space` to play or pause without leaving the overview. The speaker in the search bar, or `Ctrl+M`, shows only windows with media; press `Ctrl+M` again to step to the next one.
- **Start apps:** the `+` on a tile, or `Ctrl+N`, opens your app list. Super-D places the app on that workspace only when the window class matches the desktop entry. A web app needs an app-specific match. If it opens with only a generic browser class, Super-D leaves it in place.
- **Name workspaces:** right-click a tile header or press `F2` and type a name. Names stay on this device.
- **Monitors:** every monitor has its own grid. Click a monitor name to see its workspaces, or switch a monitor off and on again. Super-D remembers each layout by monitor description and connector. The last active monitor stays on even while streaming.
- **Other devices:** see and control the windows of your other Omarchy machines, and show a window of another machine live on this one. This is off until you turn it on, see [Other devices](#other-devices).

## Keys and mouse

| Input | Action |
|-------|--------|
| Typing, `Backspace`, `Ctrl+U` | Edit the filter |
| Arrow keys, `Tab`, `Shift+Tab` | Move between windows; empty tiles are skipped |
| Keypad `0`–`9` (NumLock on) | Select a window on that workspace; press again to cycle |
| `Enter`, click | Jump to the window |
| `Shift+Enter`, Shift+click | Bring the window here |
| `Alt+0`–`Alt+9`, `Alt+S` | Move the window to that workspace or the scratchpad |
| Drag onto a tile or a monitor name | Move the window there |
| Click a monitor name | Show that monitor's workspaces |
| Shift+click a monitor name | Move the window to that monitor's active workspace |
| `Delete`, middle click | Close the window |
| Click the speaker, `Ctrl+Space` | Play or pause that window's or tab's media |
| Speaker in the search bar, `Ctrl+M` | Show only windows with media; `Ctrl+M` again steps to the next one |
| Right click, `Menu`, `Shift+F10` | Window menu: jump, bring here, full screen, move to a monitor, close |
| `+` on a tile, `Ctrl+N` | App list for that workspace |
| `Ctrl+Enter` | Start the first app that matches the filter; `Enter` does the same when no window matches |
| `Shift+Enter`, Shift+click in another machine's app list | Start the app there and show it here |
| Click a tile header or an empty numbered slot | Switch to that workspace |
| Right click a tile header, `F2` | Name the workspace; an empty name removes it |
| `Ctrl +`, `Ctrl −`, `Ctrl 0` | Larger, smaller, default size |
| Drag the search bar, double click it | Move the overview, center it again |
| Drag an edge or corner, double click it | Resize the overview, return to the automatic size |
| `Ctrl ,`, the gear | Options |
| Click a machine's name | Collapse or expand it |
| `Esc` | Close a menu or the options, clear the filter, leave the media view, then close the overview |
| Click outside the overview | Close it |

## Other devices

Super-D can show the windows of your other Omarchy machines below your own, live, and let you act on them. It needs Tailscale on every machine, logged in with the same Tailscale user, and Super-D installed on each. The machines find each other through Tailscale; they need no address or password. A Tailscale access policy must allow TCP and UDP between them.

All three options are off after a fresh install. Turn them on in the options (`Ctrl ,`) on each machine:

| Option | What it does |
|--------|--------------|
| Show other devices | Shows the machines that share their windows |
| Share my windows | Lets your other machines see this one. Super-D listens on TCP port 47070, on the Tailscale address only |
| Allow control from other devices | Lets your other machines focus, move, and close windows here, play and pause media, switch workspaces and monitors, start apps, and stream windows |

To see machine B on machine A, turn on "Show other devices" on A and "Share my windows" on B. To act on B from A, also turn on "Allow control from other devices" on B.

**Show here:** Shift+click a window of another machine to see it live in a window on this one. You can type, click, and scroll in it, and the remote window follows when you resize it. While the other machine checks focus, keys and subsequent clicks wait in order. Super-D releases a key it already sent immediately. If focus changes or the check fails, Super-D discards all waiting input. Leave and refocus the viewer to resume typing. Avoid typing while someone else uses the sharing machine. Focus can change between the check and delivery. Closing the viewer returns the window and restores its full-screen or maximized mode. On a machine without a monitor, windows return when the last stream ends. This needs build tools on both machines, see [Requirements](#requirements).

## Privacy

- With the device options off, Super-D talks to no other machine and opens no port.
- With "Share my windows" on, your other machines of the same Tailscale user receive this machine's host name, window titles, classes, addresses, positions, sizes, full screen state, focus order, and window groups, workspaces, monitor names, models, resolution, and layout, titles, URLs, and favicons of the tabs in your browsers' saved sessions, also of tabs the overview does not show, the title, artist, and play state of media that plays or is paused, your app list, and whether this machine allows control. A monitor's description from Hyprland often contains its serial number.
- The names you give workspaces, the interface size, and your other settings stay on this machine.
- [SECURITY.md](SECURITY.md) lists what Super-D runs, opens, sends, and writes.

## Requirements

- Omarchy with the Quickshell-based shell and Hyprland 0.56 with a Lua configuration.
- `python3` 3.11 or newer, `jq`, `libxkbcommon`, and `bash`. Omarchy ships them.
- For other devices: Tailscale on every machine, same Tailscale user.
- For Show here, on both machines: `base-devel`, `wayland`, `wayland-protocols`, `ffmpeg`, `libva`, `libdrm`, and `mesa`. An AMD or Intel machine that shares a window encodes with VA-API. An NVIDIA machine encodes with NVENC and falls back to software encoding when NVENC is unavailable. An NVIDIA machine that views a stream also needs `libva-nvidia-driver`, or it decodes in software.

## Settings

Open the options with `Ctrl ,` or the gear in the search bar. There you change the language (English or German, English by default), the interface size, the device options, the shortcut, and the keypad keys. While Options is open, `Esc` and `Ctrl ,` close it. Options absorbs the other overview keys. The options also show the state of every connected machine and stream.

## Update and uninstall

```bash
omarchy plugin update romarchy.super-d
omarchy plugin remove romarchy.super-d
```

Removing the plugin also removes the keys it registered. If one stays, `hyprctl reload` clears it. It leaves its settings and caches behind; delete them if you do not plan to come back:

```bash
rm -rf ~/.local/state/super-d ~/.cache/super-d ~/.local/state/romarchy/shortcuts/romarchy.super-d.json
```

## Troubleshooting

- **A machine does not appear:** check that it runs Super-D with "Share my windows" on, and that both machines show up in `tailscale status` under the same user. The options show the state of each machine. `~/.local/state/super-d/link.log` records the device link's activity: errors, rejected connections, actions other machines ran here, and stream starts.
- **An action on another machine fails:** the reason appears next to its name, or as a notification when the overview is closed.
- **A local action does nothing:** failed actions go to `~/.local/state/super-d/actions.log`. Create an empty file `trace` in that folder to trace the window action script.
- **"The stream program could not be built on this device":** the build failed, mostly because build tools for Show here are missing. `link.log` holds the compiler output.
- **Settings are unavailable:** Super-D leaves unreadable settings and monitor layouts untouched. An unreadable stream record blocks new streams from that machine. Check the files under `~/.local/state/super-d/`. Once access returns and no streams are active, the next stream request retries recovery.
- **A key does nothing:** open the options and check the shortcut. The options say when another binding took the key.
- **No tabs for a browser:** Super-D reads tabs only from Brave, Chromium, and Google Chrome in their default `~/.config` folders.
- **No speaker on a player:** Super-D sees players that report to the desktop over MPRIS, the standard media interface on Linux. mpv needs the `mpv-mpris` package.

## Known limitations

- Tabs come only from Brave, Chromium, and Google Chrome in their default `~/.config` folders.
- Brave, Chromium, and Chrome report one media at a time across all their windows and tabs, the one that started last, so when two play at once only that one shows the speaker. The browser causes this, and Super-D cannot see the others. Super-D finds that tab by the media title; when no tab title contains it, the speaker sits on the browser window.
- Each machine can share at most nine windows at a time, including dialogs that open inside a stream, at up to 60 frames per second.
- While a window is streamed, its machine keeps it on an invisible extra screen, and Omarchy assigns that screen its own block of workspaces once.

## Contributing

Bug reports and pull requests are welcome in [GitHub Issues](https://github.com/romarchy/super-d/issues). [DEVELOPMENT.md](DEVELOPMENT.md) explains how to build and test a checkout. Report security problems privately, see [SECURITY.md](SECURITY.md).

## License

MIT, see [LICENSE](LICENSE).
