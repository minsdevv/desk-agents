"""Configuration and persistent UI state for Desk Agents Agent."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from desk_agents.theme import UI_THEMES
from desk_agents.sizing import normalize_scale, focus_scale

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GLB_PATH = PROJECT_ROOT / "assets" / "reimu.glb"
STATE_DIR = Path.home() / ".config" / "desk-agents"
STATE_FILE = STATE_DIR / "state.json"
HERMES_ENV_FILE = Path.home() / ".hermes" / ".env"


@dataclass
class HermesConfig:
    base_url: str
    api_key: str


def _default_positions() -> Dict[str, Dict[str, int]]:
    return {
        "reimu": {"margin_right": 28, "margin_bottom": 18},
        "cirno": {"margin_right": 255, "margin_bottom": 18},
        "clawd": {"margin_right": 140, "margin_bottom": 18},
        "marisa": {"margin_right": 370, "margin_bottom": 18},
        "yinyang": {"margin_right": 28, "margin_bottom": 18},
    }


def _default_char_styles() -> Dict[str, str]:
    # "2d" = full chibi anime illustration, "pixel" = tiny Claude-style retro pixel buddy
    return {
        "reimu": "2d",
        "cirno": "2d",
        "clawd": "pixel",
        "marisa": "pixel",
        "yinyang": "pixel",
    }


@dataclass
class OverlayState:
    mode: str = "2d"  # "2d" (chibi), "pixel" (Claude-style tiny pixel buddies), or "3d" (OpenGL .glb)
    ui_theme: str = "frosted"  # See UI_THEMES
    margin_right: int = 28
    margin_bottom: int = 28
    mascot_width: int = 230
    mascot_height: int = 250
    sprite_scale: float = 1.0  # 0.45 .. 3.0
    sprite_opacity: float = 0.92  # 0.35 .. 1.0 (translucent companion opacity)
    visible: bool = True
    snooze_until: int = 0
    personality: str = "calm"
    smart_dodge: bool = True
    auto_sleep: int = 3
    pictures: dict = field(default_factory=dict)
    pomodoro: dict = field(default_factory=dict)
    enabled_characters: List[str] = field(default_factory=lambda: ["clawd"])
    char_styles: Dict[str, str] = field(default_factory=_default_char_styles)
    active_speaker: str = "clawd"
    positions: Dict[str, Dict[str, int]] = field(default_factory=_default_positions)
    window_mode: str = "off"  # Clawd only: walk, sit, off
    roam_enabled: bool = True
    roam_area: str = "screen"  # "screen" (full X+Y desktop roaming) or "edge" (full-width bottom edge)
    pinned: bool = False  # lock companion in place (disables autonomous roaming & auto-dodge)
    avoid_content: bool = True  # auto-dodge active window text/code interior
    hide_on_fullscreen: bool = True  # auto-hide when active workspace has fullscreen window
    update_checks: bool = False
    checked_release: int = 0
    quota_warning: int = 10
    power_saver: bool = False
    compact_focus: bool = False
    remember_workspaces: bool = False
    workspace_profiles: dict = field(default_factory=dict)
    alerts_enabled: bool = True  # approval / long-run completion alerts
    gravity_enabled: bool = True  # 2D desktop physics (gravity, throw/bounce & window-top platforms)
    session_id: Optional[str] = None
    glb_path: str = str(DEFAULT_GLB_PATH)

    def display_scale(self, scale=None):
        timer = self.pomodoro if isinstance(self.pomodoro, dict) else {}
        return focus_scale(self.sprite_scale if scale is None else scale, self.compact_focus,
                           timer.get("phase"), timer.get("paused"))


def _parse_dotenv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def load_hermes_config() -> HermesConfig:
    env_file = _parse_dotenv(HERMES_ENV_FILE)
    host = os.environ.get("API_SERVER_HOST") or env_file.get("API_SERVER_HOST") or "127.0.0.1"
    port = os.environ.get("API_SERVER_PORT") or env_file.get("API_SERVER_PORT") or "8642"
    key = os.environ.get("API_SERVER_KEY") or env_file.get("API_SERVER_KEY") or ""
    return HermesConfig(base_url=f"http://{host}:{port}", api_key=key)


def load_overlay_state() -> OverlayState:
    state = OverlayState()
    if STATE_FILE.is_file():
        try:
            raw = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            for k in (
                "personality", "smart_dodge", "auto_sleep", "pomodoro", "pictures",
                "mode", "ui_theme", "margin_right", "margin_bottom", "mascot_width", "mascot_height",
                "sprite_scale", "sprite_opacity", "visible", "snooze_until", "enabled_characters", "char_styles",
                "active_speaker", "positions", "window_mode", "roam_enabled", "roam_area", "pinned", "avoid_content",
                "hide_on_fullscreen", "alerts_enabled", "quota_warning", "update_checks", "checked_release", "power_saver", "compact_focus", "remember_workspaces", "workspace_profiles", "gravity_enabled", "session_id", "glb_path",
            ):
                if k in raw:
                    setattr(state, k, raw[k])
        except Exception:
            pass
    if not isinstance(state.pictures, dict):
        state.pictures = {}
    # Ensure all character position & style entries exist
    defaults = _default_positions()
    if not isinstance(state.positions, dict):
        state.positions = defaults
    for cid, pos in defaults.items():
        state.positions.setdefault(cid, dict(pos))
    style_defaults = _default_char_styles()
    if not isinstance(state.char_styles, dict):
        state.char_styles = style_defaults
    for cid, st in style_defaults.items():
        state.char_styles.setdefault(cid, st)
    if not state.enabled_characters:
        state.enabled_characters = ["reimu", "cirno"]
    if state.active_speaker not in defaults:
        state.active_speaker = "reimu"
    if state.ui_theme not in UI_THEMES:
        state.ui_theme = "frosted"
    try:
        state.sprite_scale = normalize_scale(state.sprite_scale)
    except (ValueError, TypeError, OverflowError):
        state.sprite_scale = 1.0
    state.sprite_opacity = max(0.35, min(1.0, float(state.sprite_opacity if state.sprite_opacity is not None else 0.92)))
    if not isinstance(state.snooze_until, int) or state.snooze_until < 0:
        state.snooze_until = 0
    if state.personality not in ("calm", "playful", "quiet"):
        state.personality = "calm"
    if state.auto_sleep not in (0, 3, 10, 30):
        state.auto_sleep = 3
    state.smart_dodge = bool(state.smart_dodge)
    state.pinned = bool(state.pinned)
    state.avoid_content = bool(state.avoid_content)
    state.hide_on_fullscreen = bool(state.hide_on_fullscreen)
    if type(state.quota_warning) is not int or not 0 <= state.quota_warning <= 50:
        state.quota_warning = 10
    state.update_checks = state.update_checks is True
    if type(state.checked_release) is not int:
        state.checked_release = 0
    state.power_saver = bool(state.power_saver)
    if not isinstance(state.workspace_profiles, dict):
        state.workspace_profiles = {}
    state.remember_workspaces = state.remember_workspaces is True
    state.alerts_enabled = bool(state.alerts_enabled)
    if state.window_mode not in ("walk", "sit", "off"):
        state.window_mode = "off"
    if state.roam_area not in ("screen", "edge"):
        state.roam_area = "screen"
    env_glb = os.environ.get("DESK_AGENT_GLB_PATH")
    if env_glb:
        state.glb_path = env_glb
    if not Path(state.glb_path).is_file():
        state.glb_path = str(DEFAULT_GLB_PATH)
    return state


def save_overlay_state(state: OverlayState) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # A reader must always see a complete document, even during shutdown.
    data = json.dumps(asdict(state), indent=2, ensure_ascii=False)
    with tempfile.NamedTemporaryFile(dir=STATE_DIR, mode="w", encoding="utf-8", delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.close()
            os.replace(tmp.name, STATE_FILE)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def get_ipc_socket_path() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/reimu-agent-{os.getuid()}"
    return Path(runtime) / "desk-agents.sock"
