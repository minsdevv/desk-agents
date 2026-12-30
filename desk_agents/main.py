"""Entry point for Desk Agents Agent (2D Chibi, Claude-style Pixel Buddy, or 3D GLB)."""

from __future__ import annotations

import argparse
import logging
import signal

from desk_agents.characters import CHARACTERS
from desk_agents.config import load_overlay_state


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hakurei Desk Agents — Multi-Agent Desktop Companions (Hermes-backed)")
    parser.add_argument(
        "--mode",
        choices=("2d", "pixel", "3d"),
        default=None,
        help="Visual model type: '2d' chibi, 'pixel' Claude-style tiny buddy, or '3d' OpenGL .glb (default: saved state)",
    )
    parser.add_argument(
        "--only",
        choices=tuple(CHARACTERS.keys()),
        default=None,
        help="In 2D/pixel mode, show only one companion on startup",
    )
    parser.add_argument("--glb", default=None, help="In 3D mode, override path to custom .glb model")
    parser.add_argument("--open-chat", action="store_true", help="Open the chat bubble on startup")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    state = load_overlay_state()
    mode = args.mode or state.mode or "2d"

    if mode == "3d":
        from desk_agents.ui_overlay import ReimuDesktopApp

        app = ReimuDesktopApp(glb_override=args.glb, start_open=args.open_chat)
    else:
        from desk_agents.ui_2d import ReimuCirno2DApp

        app = ReimuCirno2DApp(only_char=args.only, start_open=args.open_chat, force_style=args.mode)

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
