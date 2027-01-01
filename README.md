# Desk Agents

[![Build Desk Agents](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml/badge.svg)](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml)

A desktop companion for keeping an eye on AI usage while you work.

| Feature | Linux / Hyprland | Windows & macOS portable |
| --- | --- | --- |
| Draggable companion, quota dashboard, focus timer | Yes | Yes |
| Animated companion | Pixel and 2D sprites | Matcha Sprout |
| Window walking, live CLI sessions, Hermes chat | Yes | No |
| Runtime | GTK 3 + layer shell | Qt 6 |

## Download or run

Download a package from [Releases](https://github.com/minsdevv/desk-agents/releases/latest) or get a development build from [Actions](https://github.com/minsdevv/desk-agents/actions/workflows/build.yml). Extract all archives. Portable builds are unsigned. On Windows open `DeskAgents.exe` with its accompanying files in place. On macOS open `DeskAgents.app`. Click the companion to view the dashboard. Right-click to choose a PNG or JPEG, reset the image or quit.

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

## Quick Actions

Hold the right mouse button for 400 ms to open the wheel. Release and choose Board, Quota, Alerts, Settings or the current timer action. Click the centre to close. A short right click opens the full menu.

New portable installations start with Matcha Sprout. Its eyes follow the pointer. The leaves sway, the companion reacts to dragging and a pair of glasses marks a focus interval. Choose **Settings → Sprout** to restore it. A custom picture stays static.

## Updates

Open **Settings** and select the version button to check GitHub Releases. The optional daily check is off by default. It requests the public latest release metadata from GitHub without credentials. If an update is available, **Get** opens its download page. Quit the current app and replace its extracted files to install. No code is downloaded or executed by the checker.

## Dashboard

On Hyprland, Shift-click Clawd or choose **Tools → Agent dashboard**. On Windows and macOS, click the companion. The dashboard has four tabs.

| Tab | Controls |
| --- | --- |
| Overview | Remaining percentages, local reset times and Pomodoro presets. Hyprland also lists live agent sessions. |
| Quota | Bars show remaining capacity. Countdown labels show time to reset. Small charts show the last 16 reports in this session, ordered by sample. |
| Alerts | View up to 50 recent notifications, check unread counts or clear the list. The history is kept in memory and disappears on exit. |
| Settings | Adjust size, opacity, alerts and the low quota threshold. Set the threshold to zero to disable low warnings. |

The default warning threshold is 10%. A low report triggers once until usage recovers above the threshold. Sources update independently during refresh. Unchanged Codex session files reuse cached report data.

Choose a 15, 25 or 50 minute focus interval. Pause, resume and stop are available on all three platforms. Timer state survives restarts. Enable **Shrink during focus sessions** to temporarily reduce the companion size while the timer runs. Pausing or taking a break restores the configured size.

On Hyprland, **Tools → Settings** opens settings directly. **Power saver** reduces animation and pointer sampling frequency. **Remember size and position per workspace** keeps up to 64 workspace layouts, keyed by monitor coordinates and workspace ID. Both options are off by default.

## Quota and alerts

The dashboard displays **remaining** quota. A dash means that there is no current report. Refresh reads the available sources. With alerts enabled, the companion also checks every five minutes in the background while visible. The open dashboard checks every two minutes. An alert requires a measured increase from below 100% to 100% during the same app session. Expired data, the first reading and a missing report never trigger a refill. A reset can go undetected if the next report already shows usage.

| Source | Setup |
| --- | --- |
| Codex | Reads recent local JSONL account limits in `$CODEX_HOME/sessions` or `~/.codex/sessions`. |
| Antigravity | Install and sign in to `agy`. The app runs `agy usage`. The AGY Claude/GPT row is separate from Claude Code. |
| Claude Code | Run `python3 scripts/claude_quota.py --install`, then reopen Claude Code. On Windows use `python`. The portable archive includes the script next to the app. |
| OpenRouter | Optionally supply `DESK_AGENTS_OPENROUTER_KEY` in the app environment. Only this integration sends the supplied key to [OpenRouter](https://openrouter.ai/docs/api-reference/limits) to check a capped key's remaining budget. |
| OpenCode, Gemini CLI, Hermes | External report support only. Configure your provider integration to write the files described below. |

The installer copies the [Claude status line](https://code.claude.com/docs/en/statusline) helper to `~/.config/desk-agents/`, backs up existing settings in that directory and preserves any existing status line. If you already have a status line, feed the same JSON to the helper from your existing script and discard the helper's stdout. Only percentages and reset timestamps are cached. Data depends on the CLI exposing rate limits. To remove the integration, remove its `statusLine` entry from Claude settings.

For other tools, write `opencode.json`, `gemini.json` or `hermes.json` in `~/.config/desk-agents/quota/` with either or both windows. Replace the sample timestamps with real future Unix reset times from your provider. Never store access tokens in these reports.

```json
{
  "five_hour": {"used_percentage": 15, "resets_at": 1800000000},
  "seven_day": {"used_percentage": 30, "resets_at": 1800200000}
}
```

## Companion size

Right-click the companion and open **Appearance → Size** on Hyprland or **Size** on Windows and macOS. Choose a preset between 60% and 300%. The selection is saved automatically. On Hyprland the setting applies to all 2D and pixel companions. Clawd shrinks to fit narrow window ledges. The optional 3D renderer has separate dimensions.

For a custom size on Hyprland, use `desk-ctl model size 175%` or `desk-ctl model size 1.75`. The accepted range is 45% to 300%. Use `desk-ctl model size medium` to return to 100%.

## Hyprland features

Right-click a companion and select **Appearance → Image & model → Choose image**. The local image path is saved per character. Keep the file in place. **Restore sprite** returns to the animated character. Custom images are static.

Alerts appear under the companion's speech bubble. Toggle them in the chat drawer or with `desk-ctl alerts off`. Hiding the companion hides its alerts too.

### Chat drawer (2D and pixel modes)

Click a companion or run `desk-ctl chat`. Use **Pin**, **Gravity** and **Alerts** to change settings for all companions. A highlighted button means the feature is on. Pin stops a throw immediately. You can still drag a pinned companion to reposition it.

**Copy reply** or **Ctrl+Shift+C** copies the latest response in the current drawer. Scroll up while a response streams to keep reading earlier messages. Scroll back to the bottom to follow new text. Long approval commands have their own scroll area. Review the full command before approving.

**Shift + left-click Clawd** opens the dashboard directly. A normal click opens chat with shortcuts to the dashboard and a 25-minute focus timer. The timer button also pauses and resumes the current interval.

### Right-click menu

Chat and Pin are on the first level. **Agents** opens a new Hermes chat or jumps to a terminal. **Movement** controls gravity and window walking. Unpin first to move. **Appearance** contains themes, scale and opacity. **Tools → More & quit** contains companions, moods, alerts, fullscreen behavior and Quit.

### Clawd tools

- **Agent dashboard** shows hook states and last activity. Select a row to focus the associated terminal. The list updates while open. Escape closes it.
- **Quota left** shows remaining percentages and local reset times. Codex uses the latest account report found in recent local session logs. Hover over Codex for its report time. AGY rows come from `agy usage` and belong to Antigravity, including the Claude/GPT group. A dash means unavailable or expired. Refresh runs on demand or every two minutes while the dashboard is open.
- **Pomodoro** starts one focus interval followed by one automatic break. The presets are 15/5, 25/5 and 50/10 minutes. Pause and resume from the menu or dashboard. The timer survives restarts. Timer reminders follow Agent alerts.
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
desk-ctl model list | set <pixel|2d|3d> | add <id> | remove <id> | size <tiny|small|medium|large|xl|xxl|huge|giant>
desk-ctl brain [status|scan|train]
desk-ctl llm [status|select]
```

### Window movement

Right-click Clawd and open **Window movement**. Walk follows the sides and upper edge of the focused window, with a seated break for about nine seconds. Sit stays near the top. If the desktop bar leaves too little clearance, Clawd shrinks and uses the inside edge. With no eligible window, normal desktop behavior resumes. Pin pauses movement. Dragging temporarily detaches Clawd for eight seconds. Selecting a regular roam mode exits window mode.

Hold the left button to stop motion immediately. A stationary hold of at least 400 ms does not open chat or poke Clawd. Drag normally to reposition. Hold Ctrl when starting a drag to throw on release. Opening the context menu pauses movement while eyes and expressions stay active. With gravity enabled, releasing above an empty desktop still lets Clawd fall.

### Suggested Hyprland keybinds
* `SUPER + R`: Run `desk-ctl toggle`.
* `SUPER + SHIFT + Space`: Run `desk-ctl chat`.

### Tests
```bash
python3 -m unittest discover -s tests -v
```

Set `DESK_TEST_HERMES=1` to include the optional live gateway check when Hermes is configured.
