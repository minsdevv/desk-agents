# Desk Agents

[![Build Desk Agents](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml/badge.svg)](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml)

A desktop companion for keeping an eye on AI usage while you work.

| Feature | Linux / Hyprland | Windows & macOS portable |
| --- | --- | --- |
| Draggable companion, quota dashboard, focus timer | Yes | Yes |
| Animated sprites, window walking, live CLI sessions, Hermes chat | Yes | No |
| Runtime | GTK 3 + layer shell | Qt 6 |

## Download or run

Open [Actions](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml), select a successful run and download the artifact for your platform. Extract all archives. Portable builds are unsigned. On Windows open `DeskAgents.exe` with its accompanying files in place. On macOS open `DeskAgents.app`. Click the companion to view the dashboard. Right-click to choose a PNG or JPEG, reset the image or quit.

For a portable source build use Python 3.12 in a virtual environment.

```sh
python -m pip install -r requirements-portable.txt
python portable.py
```

For the full Linux desktop, install Hyprland, GTK 3, gtk-layer-shell, Python 3.11+, PyGObject and Pycairo. On Arch Linux run the following from the project directory.

```sh
sudo pacman -S --needed gtk3 gtk-layer-shell python-gobject python-cairo python-numpy python-pillow gcc grim
cc -O2 src/desk_hook.c -o bin/desk-hook-fast
export PATH="$PWD/bin:$PATH"
desk-ctl toggle
```

Hermes chat needs a separately configured Hermes API server. The companion and quota dashboard work without it.

## Hyprland features

### Chat drawer (2D and pixel modes)

Click a companion or run `desk-ctl chat`. Use **Pin**, **Gravity** and **Alerts** to change settings for all companions. A highlighted button means the feature is on. Pin stops a throw immediately. You can still drag a pinned companion to reposition it.

**Copy reply** or **Ctrl+Shift+C** copies the latest response in the current drawer. Scroll up while a response streams to keep reading earlier messages. Scroll back to the bottom to follow new text. Long approval commands have their own scroll area. Review the full command before approving.

**Shift + left-click Clawd** opens the dashboard directly. A normal click opens chat with shortcuts to the dashboard and a 25-minute focus timer. The timer button also pauses and resumes the current interval.

### Right-click menu

Chat and Pin are on the first level. **Agents** opens a new Hermes chat or jumps to a terminal. **Movement** controls gravity and window walking. Unpin first to move. **Appearance** contains themes, scale and opacity. **Tools → Settings & quit** contains companions, moods, alerts, fullscreen behavior and Quit.

### Clawd tools

- **Agent dashboard** shows hook states and last activity. Select a row to focus the associated terminal. The list updates while open. Escape closes it.
- **Quota left** shows remaining percentages and local reset times. Codex uses the latest account report found in recent local session logs. Hover over Codex for its report time. AGY rows come from `agy usage` and belong to Antigravity, including the Claude/GPT group. A dash means unavailable or expired. Refresh runs on demand or every two minutes while the dashboard is open.
- **Pomodoro** starts one focus interval followed by one automatic break. The presets are 15/5, 25/5 and 50/10 minutes. Pause and resume from the menu or dashboard. The timer survives restarts. Desktop notifications follow Agent alerts.
- **Personality** offers Calm, Playful and Quiet. Quiet suppresses routine agent bubbles but preserves approvals and errors. Wake-up greetings vary with local time.
- **Sleep** curls Clawd up after 3, 10 or 30 minutes of companion inactivity. A pinned companion sleeps in place. Otherwise it moves to a bottom corner. Left-click to wake. Right-click still opens the menu.
- **Smart dodge** uses pointer proximity and focused editable field bounds where AT-SPI exposes screen coordinates. It never reads typed text. Unpin first to allow movement. Direct clicks and dragging take precedence.

**Hide & snooze** temporarily hides the drawer and companions for 5, 15 or 30 minutes. Super+R brings them back early. The deadline survives an app restart. Agent alerts remain enabled if configured, and a Hermes approval can reopen chat.

### Quick Commands (`desk-ctl`)

```bash
# Toggle overlay & chat drawer
desk-ctl toggle
desk-ctl dashboard [close]
desk-ctl quota  # JSON with [percent remaining, Unix reset time or null]
desk-ctl focus [15|25|50|pause|resume|stop|status]
desk-ctl personality <calm|playful|quiet>
desk-ctl sleep <now|wake|3|10|30|off>
desk-ctl smart <on|off>
desk-ctl snooze [minutes|off]                            # 1–1440 minutes, defaults to 15
desk-ctl chat [clawd|reimu|cirno|marisa|yinyang]
desk-ctl sessions                                        # View live tracked CLI agents
desk-ctl status | hide | quit

# UI theme, opacity & behavior
desk-ctl ui <frosted|claude-warm|clawd-hud|minimal-zen|matcha-paper>  # Switch UI style live
desk-ctl opacity <0.35..1.0|ghost|glass|soft|clear>
desk-ctl theme reload                                    # Sync live Matugen colors
desk-ctl window walk                                     # Climb window edges and rest on top
desk-ctl window sit                                      # Sit on the focused window
desk-ctl window off                                      # Resume normal movement
desk-ctl window                                          # Inspect current behavior
desk-ctl roam [screen|edge|off]
desk-ctl pin [on|off]                                    # Lock companion in place
desk-ctl avoid [on|off]                                  # Smart content avoidance
desk-ctl fullscreen [on|off]                             # Auto-hide on fullscreen
desk-ctl alerts [on|off]                                 # Approval & long-run alerts
desk-ctl physics [on|float]                              # Gravity with platforms or zero gravity
desk-ctl toss [char] [vx] [vy]                          # Unpin first

# Multi-CLI Hooks (Claude Code, Codex, Antigravity, OpenCode, Hermes)
desk-ctl hook status
desk-ctl hook install all
desk-ctl hook uninstall all

# Models & RoamBrain AI
desk-ctl model list | set <pixel|2d|3d> | add <id> | remove <id> | size <tiny|small|medium|large>
desk-ctl brain [status|scan|train]
desk-ctl llm [status|select]
```

### Window movement

Right-click Clawd and open **Window movement**. Walk follows the sides and upper edge of the focused window, with a seated break for about nine seconds. Sit stays near the top. If the desktop bar leaves too little clearance, Clawd shrinks and uses the inside edge. With no eligible window, normal desktop behavior resumes. Pin pauses movement. Dragging temporarily detaches Clawd for eight seconds. Selecting a regular roam mode exits window mode.

Hold the left button to stop motion immediately. A stationary hold of at least 400 ms does not open chat or poke Clawd. Pause before releasing to avoid throwing. With gravity enabled, releasing above an empty desktop still lets Clawd fall.

### Hyprland Keybinds (`~/.config/hypr/custom/keybinds.lua`)
* `SUPER + R`: Show / hide Desk Agents (`0.00% CPU` deep sleep when hidden).
* `SUPER + SHIFT + Space`: Toggle chat drawer.

### Tests
```bash
python3 -m unittest discover -s tests -v
```
