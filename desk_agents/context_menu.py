"""Compact GTK menu for 2D companions. Populate submenus only on first open."""
from functools import partial

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango

from desk_agents.animations import AgentMood
from desk_agents.characters import CHARACTERS
from desk_agents.sizing import SIZE_PRESETS, size_label
from desk_agents.theme import THEME_META, UI_THEMES


def build_menu(app, character):
    state = app.state
    comp = app._get_comp(character)
    name = comp.spec.name
    sessions = app.sessions.active_sessions()

    def menu():
        widget = Gtk.Menu()
        widget.set_reserve_toggle_size(False)
        widget.get_style_context().add_class("desk-menu")
        return widget

    def item(parent, text, action=None, enabled=True):
        entry = Gtk.MenuItem(label=text)
        label = entry.get_child()
        label.set_max_width_chars(32)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        if not enabled:
            entry.set_tooltip_text("Finish the current run first" if text == "New Hermes session" else "Unpin position first")
        elif len(text) > 32:
            entry.set_tooltip_text(text)
        entry.set_sensitive(enabled)
        if action:
            entry.connect("activate", lambda *_: action())
        parent.append(entry)
        return entry

    def section(parent, text, populate):
        child = menu()

        def opened(widget):
            if not widget.get_children():
                populate(widget)
                for entry in widget.get_children():
                    entry.show_all()

        child.connect("show", opened)
        item(parent, text).set_submenu(child)

    def mark(flag, text):
        return ("✓  " if flag else "    ") + text

    def chat(new=False):
        app.set_active_speaker(character)
        if new:
            app._start_new_session()
        app.show_chat(True)

    def agents(parent):
        item(parent, "Agent dashboard", lambda: app.tools.show_board())
        item(parent, "New Hermes session", partial(chat, True),
             not app._starting_run and not app._active_run_id)
        if sessions:
            parent.append(Gtk.SeparatorMenuItem())
        def links(target, entries):
            for s in entries:
                project = f" / {s.project}" if s.project else ""
                item(target, f"{s.display_name} · {s.state}{project}", partial(app._jump_to_session, s))

        links(parent, sessions[:5])
        if len(sessions) > 5:
            section(parent, f"More agents · {len(sessions)-5}", lambda target: links(target, sessions[5:]))

    def movement(parent):
        if character == "clawd":
            for mode, text in (("walk", "Walk window edges"), ("sit", "Sit on window"),
                               ("off", "Normal movement")):
                item(parent, mark(state.window_mode == mode, text), partial(app.set_window_mode, mode),
                     not state.pinned or mode == "off")
            parent.append(Gtk.SeparatorMenuItem())
        item(parent, mark(state.roam_enabled, "Auto-roam"), app.toggle_roam, not state.pinned)
        item(parent, mark(state.avoid_content, "Avoid content"), app.set_avoid_content)
        item(parent, mark(state.gravity_enabled, "Gravity"), app.toggle_gravity)
        item(parent, f"Toss {name}", comp.toss, not state.pinned)

    def model(parent):
        item(parent, "Choose image…", comp.choose_picture)
        if character in state.pictures:
            item(parent, "Restore sprite", partial(comp.choose_picture, True))
        item(parent, "Pixel", partial(app.set_global_style, "pixel"))
        item(parent, "2D Chibi", partial(app.set_global_style, "2d"))

    def sizes(parent):
        for name, scale in SIZE_PRESETS.items():
            item(parent, mark(state.sprite_scale == scale, size_label(name)), partial(app.set_sprite_scale, scale))

    def opacity(parent):
        for value in (100, 92, 78, 58):
            item(parent, mark(round(state.sprite_opacity*100) == value, f"{value}%"),
                 partial(app.set_sprite_opacity, value/100))

    def refresh():
        app.reload_theme(force=True)
        comp.show_toast("Theme synced!", 2.0, style="thought")

    def appearance(parent):
        for key in UI_THEMES:
            item(parent, mark(state.ui_theme == key, THEME_META[key][0]), partial(app.set_ui_theme, key))
        section(parent, f"Size · {state.sprite_scale:.0%}", sizes)
        section(parent, "Image & model", model)
        section(parent, f"Opacity · {state.sprite_opacity:.0%}", opacity)
        item(parent, "Reload colors", refresh)

    def companions(parent):
        for key, spec in CHARACTERS.items():
            item(parent, mark(app._is_char_visible(key), spec.name), partial(app.toggle_character, key))
        if app._is_char_visible("reimu") and app._is_char_visible("cirno"):
            item(parent, "Reimu & Cirno banter", app.trigger_banter)

    def pose(mood):
        comp.engine.set_mood(mood, duration=0 if mood in (AgentMood.IDLE, AgentMood.SLEEPY) else 3.5)
        app._set_tick_rate(app._desired_tick_ms())

    def moods(parent):
        for mood in (AgentMood.IDLE, AgentMood.WORKING, AgentMood.HAPPY, AgentMood.ANNOYED, AgentMood.SLEEPY):
            item(parent, mood.value.title(), partial(pose, mood))

    def focus(parent):
        timer = app.tools.timer
        if timer.phase == "idle":
            for minutes, rest in ((15, 5), (25, 5), (50, 10)):
                item(parent, f"{minutes} min focus · {rest} min break", partial(app.tools.focus, str(minutes)))
        else:
            action = "resume" if timer.paused else "pause"
            item(parent, action.title(), partial(app.tools.focus, action))
            item(parent, "Stop timer", partial(app.tools.focus, "stop"))
        item(parent, "View dashboard", app.tools.show_board)

    def profiles(parent):
        for key in ("calm", "playful", "quiet"):
            item(parent, mark(state.personality == key, key.title()), partial(app.tools.personality, key))

    def sleep(parent):
        awake = comp.engine.mood != AgentMood.SLEEPY
        item(parent, "Sleep now" if awake else "Wake up", partial(app.tools.sleep, awake))
        parent.append(Gtk.SeparatorMenuItem())
        for minutes in (3, 10, 30, 0):
            text = f"After {minutes} min" if minutes else "Auto-sleep off"
            item(parent, mark(state.auto_sleep == minutes, text), partial(app.tools.auto_sleep, minutes))

    def tools(parent):
        item(parent, "Agent dashboard", app.tools.show_board)
        section(parent, app.tools.timer.label(), focus)
        if character == "clawd":
            section(parent, "Personality", profiles)
            section(parent, "Sleep", sleep)
            text = "Smart dodge" + (" · pinned" if state.pinned else "")
            item(parent, mark(state.smart_dodge, text), partial(app.tools.smart, not state.smart_dodge))
        parent.append(Gtk.SeparatorMenuItem())
        section(parent, "More & quit", more)
        item(parent, "Settings…", partial(app.tools.show_board, "settings"))
        item(parent, "Notifications", partial(app.tools.show_board, "alerts"))

    def more(parent):
        section(parent, "Companions", companions)
        section(parent, "Test mood", moods)
        item(parent, mark(state.alerts_enabled, "Agent alerts"), app.set_alerts_enabled)
        item(parent, mark(state.hide_on_fullscreen, "Hide in fullscreen"), app.set_hide_on_fullscreen)
        parent.append(Gtk.SeparatorMenuItem())
        item(parent, "Quit Desk Agents", app.quit)

    def hide(parent):
        for minutes in (5, 15, 30):
            item(parent, f"Hide for {minutes} min", partial(app.snooze, minutes))
        parent.append(Gtk.SeparatorMenuItem())
        item(parent, "Hide until Super+R", app.hide_all)

    root = menu()
    item(root, f"Chat with {name}", chat)
    section(root, f"Agents · {len(sessions)}", agents)
    root.append(Gtk.SeparatorMenuItem())
    item(root, "Unpin position" if state.pinned else "Pin position", app.set_pinned)
    section(root, "Movement", movement)
    section(root, "Appearance", appearance)
    section(root, "Tools", tools)
    root.append(Gtk.SeparatorMenuItem())
    section(root, "Hide & snooze", hide)
    return root
